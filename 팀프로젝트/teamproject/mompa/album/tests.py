"""album 자동 테스트 (12/22)

돌리기 (mompa 폴더):
    python manage.py test album                      ← 전부 (몇 초)
    python manage.py test album.tests.NewsAiSafetyTests   ← 한 묶음만

묶음
  1) NewsAiSafetyTests  신문 AI 보안: 아이 이름은 ○○ · 사진 · 알레르기 · 식단 · 가족 이름은 안 보냄 · AI 가 안 되면 기본 문장 초안
  2) TrashTests         휴지통: 사진 상세 → 휴지통 → 날짜별에서 숨김 → 되살리기 → 다시 보임
  3) FamilySideTests    친가 · 외가: 관계 → side 자동 표 · 승인 대기 화면 안내
  4) UrlRuleTests       주소 규칙: 링크에 자동 증가 번호 없음(UUID) · 없는 날짜 · 잘못된 달 · 없는 사진 404 · 가족은 안 보낸 신문 404
  5) PagesOpenTests     앨범 화면 13개가 열리는지 (200)
  6) PurgeTrashTests    휴지통 자동 삭제 명령: 기본은 보기만 · 보관 30일

- 외부 AI 는 절대 부르지 않음: 이 파일 전체에서 news_draft.ai_draft 를 가짜로 바꿔 둠 (키가 있는 PC 에서도 돈이 안 나감)
- 지금은 예시 데이터 · 세션 기준 (날짜 · 사진 수는 views.EXAMPLE_… 에서 읽음)
- ✍ 모델 연결 후
    · 회원 · 아이 · 가족 그룹을 setUp 에서 만들고 self.client.force_login(member)
    · 휴지통: 세션 대신 Photo.deleted_at 으로 확인  예) self.assertIsNotNone(Photo.objects.get(public_id=pid).deleted_at)
    · 가족별 공개 범위 (DB 가 있어야 진짜 확인 가능 · 지금은 예시만):
        def test_paternal_member_cannot_see_maternal_photo(self):
            photo = Photo.objects.create(child=child, uploader=mom, visibility='maternal', review_status='pass', ...)
            self.client.force_login(grandpa_paternal)          # FamilyMember(side='paternal', status='ok')
            res = self.client.get(reverse('album:photo', args=[photo.public_id]))
            self.assertEqual(res.status_code, 404)             # 볼 수 없는 사진은 404 (있는지도 모르게)
        같은 방식으로: 외가 가족 → 'maternal' 은 200 · 'private' 은 부모 말고 모두 404 · 휴지통 사진은 모두 404
"""
import json
from io import StringIO
import re
import uuid
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from . import news_draft, views


# ── 외부 AI 막기 (이 파일 전체) ─────────────────────
_ai_patch = mock.patch.object(news_draft, 'ai_draft', return_value=None)


def setUpModule():
    _ai_patch.start()


def tearDownModule():
    _ai_patch.stop()


PHOTO_LINK = re.compile(r'/album/photo/([0-9a-f-]{36})/')


def photo_day():
    """예시 데이터에서 오늘 이전 · 사진 있는 날 하나"""
    today = date.today()
    for (y, m), days in sorted(views.EXAMPLE_PHOTOS.items()):
        for d, n in sorted(days.items()):
            if n >= 2 and date(y, m, d) <= today:
                return date(y, m, d)
    raise AssertionError('예시 사진이 있는 날이 없음')


# ── 1) 신문 AI 보안 ─────────────────────────────────
class NewsAiSafetyTests(TestCase):
    ALLOWED = {'첫 순간', '첫 순간 메모', '하루 메모', '사진 속 장면', '수면', '수유 횟수', '사진 장수'}

    def test_build_facts_hides_name_and_drops_private(self):
        records = {
            'first': '서아 첫 뒤집기', 'first_memo': '서아가 혼자 뒤집었어요', 'memo': '서아랑 산책',
            'scenes': ['거실'], 'sleep': '13시간', 'feed': 7, 'photo_count': 3,
            # 아래는 실수로 넘어와도 보내면 안 되는 것
            'allergy': '땅콩 Class 3', 'meals': '쌀미음', 'family_names': '박○○ 외할머니', 'photo_file': b'\xff\xd8',
        }
        facts = news_draft.build_facts(records, '서아')
        self.assertLessEqual(set(facts), self.ALLOWED)                 # 정해 둔 칸만
        text = json.dumps(facts, ensure_ascii=False)
        self.assertNotIn('서아', text)                                  # 아이 실제 이름 안 보냄
        self.assertIn(news_draft.NAME_MARK, text)
        for word in ('땅콩', '쌀미음', '외할머니'):
            self.assertNotIn(word, text)

    def test_name_restored_after(self):
        draft = news_draft.clean({'headline': '○○의 첫 뒤집기', 'body': ['○○가 웃었다.'], 'caption': '○○'}, '서아')
        self.assertEqual(draft['headline'], '서아의 첫 뒤집기')
        self.assertNotIn('○○', json.dumps(draft, ensure_ascii=False))

    def test_no_ai_gives_template(self):
        draft, source = news_draft.make_draft({'first': '첫 뒤집기', 'feed': 7}, '서아')
        self.assertEqual(source, 'template')
        self.assertLessEqual(len(draft['headline']), news_draft.HEADLINE_MAX)

    def test_draft_button_sends_only_text_facts(self):
        sent = []

        def spy(facts):                     # AI 에 실제로 넘어가는 내용을 붙잡음 (밖으로는 안 나감)
            sent.append(facts)
            return None

        latest = self.client.get(reverse('album:news_latest'))
        url = latest['Location']
        with mock.patch.object(news_draft, 'ai_draft', side_effect=spy):
            res = self.client.post(url, {'go': 'draft'})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(len(sent), 1)
        self.assertLessEqual(set(sent[0]), self.ALLOWED)
        self.assertNotIn(views.EXAMPLE_CHILD_NAME, json.dumps(sent[0], ensure_ascii=False))
        page = self.client.get(res['Location'])
        self.assertContains(page, '기본 문장 초안')                     # AI 가 안 되면 화면은 문장 틀로


# ── 2) 휴지통 ───────────────────────────────────────
class TrashTests(TestCase):
    def test_trash_hide_restore(self):
        day = photo_day()
        day_url = reverse('album:day', args=[day.isoformat()])
        ids = PHOTO_LINK.findall(self.client.get(day_url).content.decode())
        self.assertTrue(ids)
        pid = ids[-1]
        # 사진 상세 → 휴지통으로
        res = self.client.post(reverse('album:photo', args=[pid]), {'trash': pid})
        self.assertRedirects(res, reverse('album:trash'))
        self.assertNotIn(pid, self.client.get(day_url).content.decode())     # 날짜별에서 숨김
        self.assertIn(pid, self.client.get(reverse('album:trash')).content.decode())
        # 되살리기
        self.client.post(reverse('album:trash'), {'action': 'restore', 'photo': pid})
        self.assertIn(pid, self.client.get(day_url).content.decode())

    def test_trash_only_accepts_trashed_ids(self):
        # 휴지통에 없는 번호로 '바로 지우기' 를 보내도 아무것도 안 지움
        before = self.client.get(reverse('album:trash')).content.decode()
        self.client.post(reverse('album:trash'), {'action': 'delete', 'photo': str(uuid.uuid4())})
        after = self.client.get(reverse('album:trash')).content.decode()
        self.assertEqual(len(PHOTO_LINK.findall(before)), len(PHOTO_LINK.findall(after)))


# ── 3) 친가 · 외가 ──────────────────────────────────
class FamilySideTests(TestCase):
    def test_relation_side(self):
        self.assertEqual(views.RELATION_SIDE['외할머니'], 'maternal')
        self.assertEqual(views.RELATION_SIDE['고모'], 'paternal')
        self.assertEqual(views.RELATION_SIDE.get('이웃', 'other'), 'other')       # 표에 없으면 '그 외'
        self.assertEqual(set(views.RELATION_SIDE.values()), {'paternal', 'maternal'})

    def test_wait_page_shows_side(self):
        self.assertContains(self.client.get(reverse('album:wait')), '외가')


# ── 4) 주소 규칙 ───────────────────────────────────
class UrlRuleTests(TestCase):
    PAGES = ['home', 'calendar', 'scenes', 'firsts', 'trash', 'family']

    def test_no_auto_increment_ids_in_links(self):
        # /album/photo/3/ 처럼 숫자 번호만 있는 주소가 있으면 안 됨 (UUID public_id 만)
        bad = re.compile(r'href="/album/(?:photo|news|member|family|group)/\d+/')
        for name in self.PAGES + ['day']:
            url = reverse('album:day', args=[photo_day().isoformat()]) if name == 'day' else reverse(f'album:{name}')
            with self.subTest(page=name):
                self.assertIsNone(bad.search(self.client.get(url).content.decode()))

    def test_404s(self):
        future = (date.today() + timedelta(days=30)).isoformat()
        for url in (reverse('album:day', args=['2026-13-01']),           # 없는 날짜
                    reverse('album:day', args=[future]),                 # 아직 안 온 날
                    reverse('album:news_month', args=['abc']),           # 잘못된 달
                    reverse('album:photo', args=[uuid.uuid4()]),         # 없는 사진
                    reverse('album:news', args=[uuid.uuid4()])):         # 없는 신문
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_family_cannot_open_unsent_news(self):
        unsent = [d for d, n in views.EXAMPLE_NEWS.items() if not n.get('sent_at')]
        if not unsent:
            self.skipTest('예시에 안 보낸 신문이 없음')
        url = reverse('album:news', args=[views.news_id(unsent[0])])
        self.assertEqual(self.client.get(url).status_code, 200)                    # 부모는 봄
        self.assertEqual(self.client.get(url + '?as=family').status_code, 404)     # 가족은 보낸 신문만


# ── 5) 화면 열림 ───────────────────────────────────
class PagesOpenTests(TestCase):
    def test_pages_200(self):
        urls = [reverse(f'album:{n}') for n in
                ('home', 'upload', 'review', 'calendar', 'scenes', 'firsts', 'trash', 'family', 'join', 'wait')]
        urls += [reverse('album:day', args=[photo_day().isoformat()]),
                 reverse('album:news_month', args=[date.today().strftime('%Y-%m')])]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        res = self.client.get(reverse('album:news_latest'), follow=True)          # 최근 신문으로 이동
        self.assertEqual(res.status_code, 200)


# ── 6) 휴지통 자동 삭제 명령 (12/22 · 보관 30일) ─────
class PurgeTrashTests(TestCase):
    def test_dry_run_by_default(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('purge_trash', stdout=out)                   # --yes 없으면 보기만
        self.assertIn('실제로 지우려면 --yes', out.getvalue())     # 12/24 모델 연결 → 세 표 모두 찾음
        self.assertNotIn('아직 모델 없음', out.getvalue())
        self.assertEqual(views.TRASH_KEEP_DAYS, 30)               # 화면 안내 '30일 보관' 과 같은 값

    def test_purge_trash(self):
        # 12/24 모델 연결 뒤: 31일 지난 휴지통 사진만 지워지는지 (3일 된 것 · 휴지통 아닌 것은 남음)
        import tempfile
        from datetime import date, timedelta
        from django.core.management import call_command
        from django.test import override_settings
        from django.utils import timezone
        from album.models import Photo
        from child.models import Child
        from member.models import Member
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            m = Member.objects.create(email='t@example.com', password='x', nickname='t', signup_type='mother')
            c = Child.objects.create(member=m, name='예시', birth_date=date(2025, 5, 1), gender='unknown')
            now = timezone.now()
            old = Photo.objects.create(child=c, uploader=m, image='photo/old.jpg', deleted_at=now - timedelta(days=31))
            new = Photo.objects.create(child=c, uploader=m, image='photo/new.jpg', deleted_at=now - timedelta(days=3))
            keep = Photo.objects.create(child=c, uploader=m, image='photo/keep.jpg')
            call_command('purge_trash', stdout=StringIO())                  # 보기만 → 그대로
            self.assertTrue(Photo.objects.filter(pk=old.pk).exists())
            call_command('purge_trash', '--yes', stdout=StringIO())         # 지우기 → 오래된 것만
            self.assertFalse(Photo.objects.filter(pk=old.pk).exists())
            self.assertTrue(Photo.objects.filter(pk__in=[new.pk, keep.pk]).count() == 2)
