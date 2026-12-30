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
- 12/29 DB 연결: 로그인 + 그린 사진(DbPhotos) 기준 · 가족 · 공개 범위 · 휴지통 · 신문 권한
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
import os
import re
import uuid
from datetime import date, timedelta
from unittest import mock

from unittest import skipUnless
from django.test import TestCase, override_settings
from django.urls import reverse

from . import news_draft, views


# ── 외부 AI 막기 (이 파일 전체) ─────────────────────
_ai_patch = mock.patch.object(news_draft, 'ai_draft', return_value=None)


def setUpModule():
    _ai_patch.start()


def tearDownModule():
    _ai_patch.stop()


PHOTO_LINK = re.compile(r'/album/photo/([0-9a-f-]{36})/')




# ── 1) 신문 AI 보안 ─────────────────────────────────
class NewsAiSafetyTests(TestCase):
    ALLOWED = {'첫 순간', '첫 순간 메모', '하루 메모', '사진 속 장면', '수면', '수유 횟수', '사진 장수',
               '사진 속 모습'}   # 12/24 우리 서버 사진 분석 결과 (글자만 · 사진 파일 아님)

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
        """신문 'AI 초안 만들기' → 외부 AI 로 가는 건 글자 기록뿐 (12/29 DB 신문 · 사진 · 아이 이름 · 가족 이름 없음)"""
        import shutil
        import tempfile
        from datetime import datetime, time
        from django.core.files.base import ContentFile
        from django.utils import timezone
        from album.models import DayMemo, FirstMoment, Newspaper, Photo
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        sent = []

        def spy(facts):                     # AI 에 실제로 넘어가는 내용을 붙잡음 (밖으로는 안 나감)
            sent.append(facts)
            return None

        me, child = login_member(self.client)
        day = timezone.localdate()
        with override_settings(MEDIA_ROOT=media, ALBUM_JOBS_SYNC=True), \
                mock.patch('album.photo_jobs.can_inspect', return_value=False):
            ph = Photo(child=child, uploader=me, review_status='pass',
                       taken_at=timezone.make_aware(datetime.combine(day, time(9))))
            ph.image.save('a.jpg', ContentFile(jpeg_bytes()), save=False)
            ph.save()
            FirstMoment.objects.create(child=child, name='첫 뒤집기', day=day, created_by=me)
            DayMemo.objects.create(child=child, day=day, text='할머니랑 산책')
            self.client.post(reverse('album:news_make'), {'day': day.isoformat()})
            url = reverse('album:news', args=[Newspaper.objects.get().public_id])
            with mock.patch.object(news_draft, 'ai_draft', side_effect=spy):
                res = self.client.post(url, {'go': 'draft'})
            self.assertEqual(res.status_code, 302)
            self.assertEqual(len(sent), 1)
            self.assertLessEqual(set(sent[0]), self.ALLOWED)
            text = json.dumps(list(sent[0].values()), ensure_ascii=False)              # 값만 (키 '하루 메모' 에 아이 이름 '하루' 가 겹침)
            self.assertNotIn(child.name, text)
            self.assertNotIn(me.nickname, text)
            self.assertIn('첫 뒤집기', text)
            page = self.client.get(res['Location'])
            self.assertContains(page, '기본 문장 초안')                     # AI 가 안 되면 화면은 문장 틀로


# ── 2) 휴지통 ───────────────────────────────────────


class DbPhotos:
    """로그인한 부모 + 지난 날 사진 n장 (그린 사진 · 임시 MEDIA_ROOT) — DB 연결 ② 테스트 공통 (12/29)"""
    DAY = date(2026, 12, 7)
    COUNT = 3

    def setUp(self):
        import shutil
        import tempfile
        from datetime import datetime, time
        from django.core.files.base import ContentFile
        from django.utils import timezone
        from album.models import Photo, PhotoGroup
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        over = override_settings(MEDIA_ROOT=self.media, ALBUM_JOBS_SYNC=True)
        over.enable()
        self.addCleanup(over.disable)
        for name in ('album.photo_jobs.can_inspect', 'album.photo_jobs.can_group'):
            patch = mock.patch(name, return_value=False)                            # AI 없이 (빠르게 · CLIP 안 받음)
            patch.start()
            self.addCleanup(patch.stop)
        self.me, self.child = login_member(self.client)
        self.group = PhotoGroup.objects.create(child=self.child, group_date=self.DAY)
        self.photos = []
        for i in range(self.COUNT):
            ph = Photo(child=self.child, uploader=self.me, review_status='pass', photo_group=self.group,
                       taken_at=timezone.make_aware(datetime.combine(self.DAY, time(9 + i, 0))))
            ph.image.save(f'{ph.public_id}.jpg', ContentFile(jpeg_bytes((i * 40, 90, 120))), save=False)
            ph.thumbnail.save(f'{ph.public_id}.jpg', ContentFile(jpeg_bytes((i * 40, 90, 120), (160, 120))), save=False)
            ph.save()
            self.photos.append(ph)
        self.group.best_photo = self.photos[0]
        self.group.save()

    def day_url(self):
        return reverse('album:day', args=[self.DAY.isoformat()])


class TrashTests(DbPhotos, TestCase):
    def test_trash_hide_restore(self):
        from album.models import Photo
        ids = PHOTO_LINK.findall(self.client.get(self.day_url()).content.decode())
        self.assertTrue(ids)
        pid = ids[-1]
        # 사진 상세 → 휴지통으로 (DB deleted_at · 휴지통 화면은 ③ 에서 DB 로)
        res = self.client.post(reverse('album:photo', args=[pid]), {'trash': pid})
        self.assertRedirects(res, reverse('album:trash'), fetch_redirect_response=False)
        self.assertNotIn(pid, self.client.get(self.day_url()).content.decode())     # 날짜별에서 숨김
        self.assertEqual(self.client.get(reverse('album:photo', args=[pid])).status_code, 404)
        Photo.objects.filter(public_id=pid).update(deleted_at=None)                  # 되살리기 (③ 휴지통 화면)
        self.assertIn(pid, self.client.get(self.day_url()).content.decode())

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



# ── 4) 주소 규칙 ───────────────────────────────────
class UrlRuleTests(DbPhotos, TestCase):
    PAGES = ['home', 'calendar', 'scenes', 'firsts', 'trash', 'family']

    def test_no_auto_increment_ids_in_links(self):
        # /album/photo/3/ 처럼 숫자 번호만 있는 주소가 있으면 안 됨 (UUID public_id 만)
        bad = re.compile(r'(?:href|src)="/album/(?:photo|news|member|family|group)/\d+/')
        for name in self.PAGES + ['day', 'photo']:
            url = (self.day_url() if name == 'day' else reverse('album:photo', args=[self.photos[0].public_id])
                   if name == 'photo' else reverse(f'album:{name}'))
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


# ── 5) 화면 열림 ───────────────────────────────────
class PagesOpenTests(TestCase):
    def test_pages_200(self):
        urls = [reverse('album:join')]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        login_member(self.client)                                                   # DB 연결 화면 (12/29 · 로그인 필요)
        for n in ('upload', 'home', 'calendar', 'review', 'scenes', 'firsts', 'trash', 'family'):
            with self.subTest(page=n):
                self.assertEqual(self.client.get(reverse(f'album:{n}')).status_code, 200)

    def test_db_pages_need_login(self):
        for n in ('home', 'calendar', 'upload', 'review', 'scenes', 'firsts', 'trash', 'family', 'wait'):
            with self.subTest(page=n):
                self.assertEqual(self.client.get(reverse(f'album:{n}')).status_code, 302)


# ── DB 연결 ① 사진 담기 (12/29) ─────────────────────
def login_member(client, email='mom@example.com', child_name='하루'):
    """회원 + 아이 1명 만들고 이 브라우저(client)를 로그인 상태로"""
    from child.models import Child
    from member.models import Member
    me = Member.objects.create(email=email, password='!', nickname=email.split('@')[0], signup_type='mother')
    child = Child.objects.create(member=me, name=child_name, birth_date=date(2026, 9, 16), gender='female')
    session = client.session
    session['session_id'] = str(me.member_id)
    session.save()
    return me, child


def jpeg_bytes(color=(200, 120, 90), size=(640, 480), when=None, gps=False):
    """그린 사진 (실제 사진 아님) · when 이면 EXIF 찍은 시간 · gps 면 GPS 칸"""
    from io import BytesIO
    from PIL import Image
    im = Image.new('RGB', size, color)
    ex = Image.Exif()
    if when:
        ex[306] = when.strftime('%Y:%m:%d %H:%M:%S')
    if gps:
        from PIL.TiffImagePlugin import IFDRational
        ex[0x8825] = {1: 'N', 2: (IFDRational(37), IFDRational(30), IFDRational(0))}
    out = BytesIO()
    im.save(out, 'JPEG', exif=ex)
    return out.getvalue()


def upfile(data, name='a.jpg', kind='image/jpeg'):
    from django.core.files.uploadedfile import SimpleUploadedFile
    return SimpleUploadedFile(name, data, content_type=kind)


@override_settings(ALBUM_JOBS_SYNC=True)
class UploadDbTests(TestCase):
    """A02 실제 올리기 · 사진 파일 주소 · 가족 권한 (그린 사진 · 임시 MEDIA_ROOT)"""

    def setUp(self):
        import shutil
        import tempfile
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        over = override_settings(MEDIA_ROOT=self.media)
        over.enable()
        self.addCleanup(over.disable)
        patch = mock.patch('album.photo_jobs.can_inspect', return_value=False)    # AI 없는 PC 와 같게 (CLIP 안 받음)
        patch.start()
        self.addCleanup(patch.stop)
        try:                                                                        # 묶기(opencv)는 그대로 · CLIP 만 끔
            from album.ml import scene
            clip = mock.patch.object(scene, 'available', return_value=False)
            clip.start()
            self.addCleanup(clip.stop)
        except ImportError:
            pass
        self.me, self.child = login_member(self.client)

    def post(self, data, client=None, **extra):
        return (client or self.client).post(reverse('album:upload'), dict({'image': upfile(data)}, **extra),
                                            HTTP_X_REQUESTED_WITH='fetch')

    def test_login_needed(self):
        from django.test import Client
        res = Client().get(reverse('album:upload'))
        self.assertEqual(res.status_code, 302)
        self.assertIn('next=%2Falbum%2Fupload%2F', res['Location'])

    def test_upload_saves_copy_thumb_and_date(self):
        from datetime import datetime
        from PIL import Image
        from album.models import Photo, PhotoGroup
        res = self.post(jpeg_bytes(size=(2000, 1500), when=datetime(2026, 12, 20, 9, 30), gps=True),
                        visibility='maternal')
        self.assertEqual(res.json(), {'state': 'done', 'msg': ''})
        p = Photo.objects.get()
        self.assertEqual((p.child, p.uploader, p.visibility, p.review_status), (self.child, self.me, 'maternal', 'checking'))
        self.assertEqual(timezone_day(p.taken_at), date(2026, 12, 20))
        with Image.open(p.thumbnail.path) as th:
            self.assertLessEqual(max(th.size), 512)
        with Image.open(p.image.path) as im:
            self.assertNotIn(0x8825, im.getexif())                                     # GPS 지움
        self.assertEqual(str(p.public_id), p.image.name.split('/')[-1][:-4])          # 파일 이름 = UUID
        g = PhotoGroup.objects.get()                                                    # AI 없어도 그날 한 묶음
        self.assertEqual((g.group_date, g.best_photo), (date(2026, 12, 20), p))

    def test_duplicate_and_bad_files(self):
        data = jpeg_bytes()
        self.assertEqual(self.post(data).json()['state'], 'done')
        self.assertEqual(self.post(data).json(), {'state': 'dup', 'msg': '이미 있는 사진이에요'})
        bad = self.client.post(reverse('album:upload'), {'image': upfile(b'not image', 'x.jpg')},
                               HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual(bad, {'state': 'fail', 'msg': '사진을 읽지 못했어요'})
        txt = self.client.post(reverse('album:upload'), {'image': upfile(b'x', 'x.txt', 'text/plain')},
                               HTTP_X_REQUESTED_WITH='fetch').json()
        self.assertEqual(txt['state'], 'fail')
        with mock.patch('album.photo_jobs.UPLOAD_MAX_MB', 0):
            self.assertIn('MB', self.post(jpeg_bytes(color=(1, 2, 3))).json()['msg'])

    def test_wrong_visibility_becomes_family(self):
        from album.models import Photo
        self.post(jpeg_bytes(), visibility='everyone')
        self.assertEqual(Photo.objects.get().visibility, 'family')

    def test_no_js_form(self):
        from album.models import Photo
        res = self.client.post(reverse('album:upload'), {'images': [upfile(jpeg_bytes((1, 1, 1))),
                                                                    upfile(jpeg_bytes((9, 9, 9)))]})
        self.assertRedirects(res, reverse('album:upload'), fetch_redirect_response=False)
        self.assertEqual(Photo.objects.count(), 2)
        self.assertContains(self.client.get(reverse('album:upload')), '2장 올렸어요')

    def test_file_url_rules(self):
        from django.test import Client
        from album.models import FamilyGroup, FamilyMember, Photo
        self.post(jpeg_bytes())
        p = Photo.objects.get()
        url = reverse('album:photo_file', args=[p.public_id])
        res = self.client.get(url + '?size=thumb')
        self.assertEqual((res.status_code, res['Cache-Control']), (200, 'private, max-age=3600'))
        self.assertEqual(Client().get(url).status_code, 404)                          # 로그인 안 함
        other = Client()
        gm, _ = login_member(other, 'gm@example.com', '남')
        self.assertEqual(other.get(url).status_code, 404)                              # 다른 집
        group = FamilyGroup.objects.get(child=self.child)
        fm = FamilyMember.objects.create(group=group, member=gm, relation='외할머니', side='maternal', status='ok')
        self.assertEqual(other.get(url).status_code, 404)                              # 가족이어도 검사 중 사진은 안 보임
        Photo.objects.update(review_status='pass')
        self.assertEqual(other.get(url).status_code, 200)                              # 통과 + 가족 모두
        Photo.objects.update(visibility='paternal')
        self.assertEqual(other.get(url).status_code, 404)                              # 친가만 → 외가는 못 봄
        Photo.objects.update(visibility='maternal')
        self.assertEqual(other.get(url).status_code, 200)
        fm.status = 'out'
        fm.save()
        self.assertEqual(other.get(url).status_code, 404)                              # 내보낸 가족
        self.assertEqual(self.client.get(f'/media/{p.image.name}').status_code, 404)  # media 주소로 바로는 못 봄

    def test_family_upload_needs_permission_and_uses_side(self):
        from django.test import Client
        from album.models import FamilyGroup, FamilyMember, Photo
        self.client.get(reverse('album:upload'))                                       # 그룹 만들어짐
        gm_client = Client()
        gm, _ = login_member(gm_client, 'gp@example.com', '남')
        _.delete()                                                                     # 할아버지는 자기 아이 없음
        fm = FamilyMember.objects.create(group=FamilyGroup.objects.get(child=self.child), member=gm,
                                         relation='친할아버지', side='paternal', status='ok')
        self.assertEqual(gm_client.get(reverse('album:upload')).status_code, 404)    # 올리기 권한 없음
        fm.perm_album_upload = True
        fm.save()
        res = gm_client.get(reverse('album:upload'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'name="visibility"')                               # 가족은 공개 범위 안 고름
        self.assertEqual(self.post(jpeg_bytes((5, 5, 5)), client=gm_client, visibility='private').json()['state'], 'done')
        p = Photo.objects.get()
        self.assertEqual((p.child, p.uploader, p.visibility), (self.child, gm, 'paternal'))

    def test_inspect_when_ai_ready(self):
        from album.models import Photo, PhotoTag
        got = {'review_status': 'flagged', 'review_reason': 'exposure', 'scene': 'bath', 'scene_conf': 0.9,
               'face_score': 0.5, 'sharpness': 120.0}
        with mock.patch('album.photo_jobs.can_inspect', return_value=True), \
                mock.patch('album.ml.pipeline.inspect', return_value=got, create=True):
            try:
                import album.ml.pipeline  # noqa: F401
            except ImportError:
                self.skipTest('opencv 없음')
            self.post(jpeg_bytes())
        p = Photo.objects.get()
        self.assertEqual((p.review_status, p.review_reason), ('flagged', 'exposure'))
        self.assertTrue(PhotoTag.objects.filter(photo=p, kind='activity', code='bath', is_auto=True).exists())

    def test_regroup_keeps_user_pick(self):
        from album import photo_jobs
        from album.models import Photo, PhotoGroup
        self.post(jpeg_bytes((1, 1, 1)))
        self.post(jpeg_bytes((2, 2, 2)))
        day = photo_jobs.photo_day(Photo.objects.first())
        g = PhotoGroup.objects.get()
        last = Photo.objects.order_by('-photo_id').first()
        g.best_photo, g.is_user_pick = last, True                                       # 부모가 직접 고름
        g.save()
        with mock.patch('album.photo_jobs.can_group', return_value=False):
            photo_jobs.regroup_day(self.child, day)
        g.refresh_from_db()
        self.assertEqual((g.best_photo, PhotoGroup.objects.count()), (last, 1))

    def test_recheck_command_without_ai(self):
        from io import StringIO
        from django.core.management import call_command
        self.post(jpeg_bytes())
        out = StringIO()
        call_command('album_recheck', stdout=out)
        self.assertIn('검사 중 1장은 그대로', out.getvalue())


def timezone_day(dt):
    from django.utils import timezone
    return timezone.localtime(dt).date()


@override_settings(ALBUM_REASON_GPT=True)
class PhotoConsentTests(TestCase):
    """A02 베스트 컷 이유 AI 동의 카드 · FamilyGroup 에 저장 (12/29) · GPT 를 켰을 때만 카드가 보임"""

    def setUp(self):
        self.me, self.child = login_member(self.client)

    def group(self):
        from album.models import FamilyGroup
        return FamilyGroup.objects.get(child=self.child)

    @override_settings(ALBUM_REASON_GPT=False)
    def test_hidden_when_gpt_off(self):
        self.assertNotContains(self.client.get(reverse('album:upload')), 'class="ai-flow"')

    def test_card_once_then_hidden(self):
        up = reverse('album:upload')
        self.assertContains(self.client.get(up), 'class="ai-flow"')               # 처음엔 보임
        self.client.post(reverse('album:photo_consent'), {'consent': 'yes'})
        self.assertTrue(self.group().ai_photo_consent)
        self.assertNotContains(self.client.get(up), 'class="ai-flow"')            # 고른 뒤엔 안 보임

    def test_no_and_wrong_value(self):
        url = reverse('album:photo_consent')
        self.assertRedirects(self.client.post(url, {'consent': 'no'}), reverse('album:upload'))
        g = self.group()
        self.assertEqual((g.ai_photo_consent, g.ai_photo_consent_at is not None), (False, True))   # 거절도 '물어봤음'
        self.client.post(url, {'consent': 'maybe'})                                 # 이상한 값은 무시
        self.client.get(url)                                                         # GET 은 저장 안 함
        self.assertEqual(self.group().ai_photo_consent_at, g.ai_photo_consent_at)

    def test_family_cannot_answer(self):
        from django.test import Client
        from album.models import FamilyMember
        self.client.get(reverse('album:upload'))
        other = Client()
        gm, kid = login_member(other, 'gm2@example.com', '남')
        kid.delete()
        FamilyMember.objects.create(group=self.group(), member=gm, relation='외할머니', status='ok')
        self.assertEqual(other.post(reverse('album:photo_consent'), {'consent': 'yes'}).status_code, 404)
        self.assertIsNone(self.group().ai_photo_consent_at)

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


class InviteBackendTests(TestCase):
    """12/24 가족 초대 연결부 (album/invite_backend.py · 이소윤 님 member/invitations.py 가 부름)"""

    def setUp(self):
        from datetime import date, timedelta
        from django.utils import timezone
        from album.invite_backend import FamilyInviteBackend, hash_code
        from album.models import FamilyGroup, InviteCode
        from child.models import Child
        from member.models import Member
        self.Member = Member
        self.b = FamilyInviteBackend()
        self.mom = Member.objects.create(email='mom@example.com', password='x', nickname='엄마', signup_type='mother')
        self.gran = Member.objects.create(email='gran@example.com', password='x', nickname='외할머니', signup_type='family')
        self.child = Child.objects.create(member=self.mom, name='예시', birth_date=date(2025, 5, 1), gender='unknown')
        self.group = FamilyGroup.objects.create(child=self.child, owner=self.mom, name='예시네 가족')
        self.code = 'HARU-7K2P-Q9'
        InviteCode.objects.create(group=self.group, code_hash=hash_code(self.code))
        InviteCode.objects.create(group=self.group, code_hash=hash_code('HARU-OLD0-00'), is_active=False)
        InviteCode.objects.create(group=self.group, code_hash=hash_code('HARU-LATE-00'),
                                  expires_at=timezone.now() - timedelta(minutes=1))

    def test_setting_points_here(self):
        from django.conf import settings
        from django.utils.module_loading import import_string
        self.assertIsNotNone(import_string(settings.FAMILY_INVITE_BACKEND)().is_valid(self.code))

    def test_is_valid(self):
        self.assertTrue(self.b.is_valid(self.code))
        self.assertTrue(self.b.is_valid(' haru-7k2p-q9 '))    # 빈칸 · 소문자 괜찮음
        self.assertFalse(self.b.is_valid('HARU-0000-00'))     # 없는 코드
        self.assertFalse(self.b.is_valid('HARU-OLD0-00'))     # 새 코드로 막힌 코드
        self.assertFalse(self.b.is_valid('HARU-LATE-00'))     # 만료
        self.assertFalse(self.b.is_valid(''))

    def test_create_pending_once(self):
        from album.models import FamilyMember
        self.assertTrue(self.b.create_pending(self.gran, self.code, '외할머니'))
        self.assertTrue(self.b.create_pending(self.gran, self.code, '외할머니'))   # 두 번 불러도 한 줄
        fm = FamilyMember.objects.get(group=self.group, member=self.gran)
        self.assertEqual((fm.status, fm.side), ('wait', 'maternal'))
        self.assertEqual(FamilyMember.objects.count(), 1)

    def test_create_pending_refuses(self):
        self.assertFalse(self.b.create_pending(self.gran, 'HARU-LATE-00', '외할머니'))   # 만료 코드
        self.assertFalse(self.b.create_pending(self.gran, self.code, '  '))              # 관계 없음
        self.assertFalse(self.b.create_pending(self.mom, self.code, '엄마'))             # 그룹 주인(부모) 본인

    def test_rejected_comes_back_as_wait_but_ok_stays(self):
        from album.models import FamilyMember
        self.b.create_pending(self.gran, self.code, '외할머니')
        FamilyMember.objects.update(status='no')
        self.b.create_pending(self.gran, self.code, '외할머니')
        self.assertEqual(FamilyMember.objects.get().status, 'wait')        # 거절 → 다시 대기
        FamilyMember.objects.update(status='ok')
        self.b.create_pending(self.gran, self.code, '이모')
        fm = FamilyMember.objects.get()
        self.assertEqual((fm.status, fm.relation), ('ok', '외할머니'))     # 승인된 사람은 그대로

    def test_is_approved(self):
        from album.models import FamilyMember
        cid = self.child.pk
        self.assertTrue(self.b.is_approved(str(self.mom.pk), cid))         # 부모
        self.assertFalse(self.b.is_approved(str(self.gran.pk), cid))       # 아직 가족 아님
        self.b.create_pending(self.gran, self.code, '외할머니')
        self.assertFalse(self.b.is_approved(str(self.gran.pk), cid))       # 대기
        FamilyMember.objects.update(status='ok')
        self.assertTrue(self.b.is_approved(str(self.gran.pk), str(cid)))   # 승인 (세션 글자도 됨)
        FamilyMember.objects.update(status='out')
        self.assertFalse(self.b.is_approved(str(self.gran.pk), cid))       # 내보냄
        self.assertFalse(self.b.is_approved('not-a-uuid', cid))
        self.assertFalse(self.b.is_approved(None, cid))



    def test_perms_reset_on_rejoin(self):
        # 12/24 reviewer: 내보냄 → 다시 요청하면 예전 권한이 남지 않음
        from album.models import FamilyMember
        self.b.create_pending(self.gran, self.code, '외할머니')
        FamilyMember.objects.update(status='out', perm_album_upload=True, perm_allergy_view=True, perm_album_view=False)
        self.b.create_pending(self.gran, self.code, '외할머니')
        fm = FamilyMember.objects.get()
        self.assertEqual((fm.status, fm.perm_album_view, fm.perm_album_upload, fm.perm_record_view, fm.perm_allergy_view),
                         ('wait', True, False, False, False))

class MlQualityTests(TestCase):
    """12/24 ML 1단계 (album/ml/quality.py) · 가짜 그림으로만 시험 (실제 사진 안 씀)"""

    def setUp(self):
        import cv2
        import numpy as np
        rng = np.random.default_rng(0)
        img = np.full((600, 800, 3), 200, np.uint8)
        for _ in range(40):   # 무늬 (원 · 사각형)
            x, y = int(rng.integers(0, 800)), int(rng.integers(0, 600))
            c = tuple(int(v) for v in rng.integers(0, 255, 3))
            cv2.circle(img, (x, y), int(rng.integers(10, 60)), c, -1) if rng.random() < .5 else \
                cv2.rectangle(img, (x, y), (x + 70, y + 40), c, -1)
        self.img = img
        self.cv2, self.np = cv2, np

    def test_sharpness_blur(self):
        from album.ml import quality as Q
        blur = self.cv2.GaussianBlur(self.img, (0, 0), 6)
        self.assertGreater(Q.sharpness(self.img), Q.sharpness(blur) * 5)
        self.assertTrue(Q.quality(blur)['blurry'])
        self.assertFalse(Q.quality(self.img)['blurry'])

    def test_size_does_not_change_sharpness_much(self):
        from album.ml import quality as Q
        big = self.cv2.resize(self.img, (1600, 1200), interpolation=self.cv2.INTER_CUBIC)
        a, b = Q.sharpness(self.img), Q.sharpness(big)
        self.assertLess(abs(a - b) / a, 0.5)              # 512 로 맞춰서 계산 → 비슷

    def test_dhash_similar_and_different(self):
        from album.ml import quality as Q
        h = Q.dhash(self.img)
        self.assertEqual(len(h), 16)
        small = self.cv2.resize(self.img, (400, 300))
        brighter = self.cv2.convertScaleAbs(self.img, alpha=1.0, beta=25)
        self.assertTrue(Q.is_similar(h, Q.dhash(small)))     # 크기만 다름
        self.assertTrue(Q.is_similar(h, Q.dhash(brighter)))  # 밝기만 다름
        self.assertFalse(Q.is_similar(h, Q.dhash(self.cv2.flip(self.img, 1))))   # 좌우 뒤집힘 = 다른 구도

    def test_dark_and_file_hash(self):
        from album.ml import quality as Q
        dark = (self.img * 0.1).astype(self.np.uint8)
        self.assertTrue(Q.quality(dark)['dark'])
        self.assertEqual(Q.file_hash(b'a'), Q.file_hash(b'a'))
        self.assertNotEqual(Q.file_hash(b'a'), Q.file_hash(b'b'))

    def test_load_bytes_and_bad(self):
        from album.ml import quality as Q
        ok, buf = self.cv2.imencode('.jpg', self.img)
        self.assertEqual(Q.load(buf.tobytes()).shape, self.img.shape)
        self.assertIsNone(Q.load(b'not an image'))


class MlFaceTests(TestCase):
    """12/24 ML 2단계 (album/ml/faces.py) · 점수 계산은 가짜 얼굴 상자로 · 검출은 모델이 있을 때만"""

    def setUp(self):
        import cv2
        import numpy as np
        rng = np.random.default_rng(1)
        self.img = rng.integers(0, 255, (600, 800, 3), dtype=np.uint8)   # 무늬가 많은 그림 (선명)
        self.blur = cv2.GaussianBlur(self.img, (0, 0), 8)

    def test_score_prefers_big_center_sharp_face(self):
        from album.ml import faces as F
        big_center = [{'box': (300, 200, 200, 200), 'conf': 0.9}]
        small_corner = [{'box': (0, 0, 60, 60), 'conf': 0.9}]
        self.assertGreater(F.face_score(self.img, big_center), F.face_score(self.img, small_corner))
        self.assertGreater(F.face_score(self.img, big_center), F.face_score(self.blur, big_center))   # 얼굴이 흐리면 낮음
        self.assertEqual(F.face_score(self.img, []), 0.0)
        self.assertLessEqual(F.face_score(self.img, [{'box': (0, 0, 800, 600), 'conf': 1.0}]), 1.0)

    def test_no_detector_does_not_flag(self):
        from unittest import mock
        from album.ml import faces as F
        with mock.patch.object(F, 'detector_name', return_value='none'):
            r = F.analyze(self.img)
        self.assertEqual((r['faces'], r['no_face']), (0, False))   # 검출기가 없으면 '얼굴 없음'으로 거르지 않음

    def test_detect_blank_has_no_face(self):
        import numpy as np
        from album.ml import faces as F
        if F.detector_name() == 'none':
            self.skipTest('얼굴 검출 모델 없음 (python manage.py ml_models)')
        blank = np.full((480, 640, 3), 230, np.uint8)
        self.assertEqual(F.find_faces(blank), [])
        self.assertTrue(F.analyze(blank)['no_face'])


class MlBestCutTests(TestCase):
    """12/24 ML 3단계 (album/ml/bestcut.py) · CNN 특징은 가짜 숫자로 (모델 없이 묶기 · 고르기 규칙만)"""

    def _items(self):
        import numpy as np
        def unit(v):
            v = np.array(v, float)
            return v / np.linalg.norm(v)
        # a1 · a2: 지문은 다르지만 특징이 가까움(같은 장면 · 구도만 다름) / b: 다른 장면 / c1 · c2: 지문이 거의 같음(연사)
        return [
            {'key': 'a1', 'dhash': '0000000000000000', 'feat': unit([1, 0.05, 0])},
            {'key': 'a2', 'dhash': 'ffffffff00000000', 'feat': unit([1, 0.10, 0])},
            {'key': 'b',  'dhash': '00000000ffffffff', 'feat': unit([0, 1, 0])},
            {'key': 'c1', 'dhash': 'f0f0f0f0f0f0f0f0', 'feat': unit([0, 0, 1])},
            {'key': 'c2', 'dhash': 'f0f0f0f0f0f0f0f1', 'feat': None},          # 특징 없어도 지문으로 묶임
        ]

    def test_group_dhash_then_dbscan(self):
        from album.ml import bestcut as B
        groups = B.group_photos(self._items())
        self.assertIn(['a1', 'a2'], groups)
        self.assertIn(['c1', 'c2'], groups)
        self.assertIn(['b'], groups)              # 혼자인 사진도 한 묶음
        self.assertEqual(len(groups), 3)

    def test_group_without_cnn_uses_dhash_only(self):
        from album.ml import bestcut as B
        items = [dict(i, feat=None) for i in self._items()]
        groups = B.group_photos(items)
        self.assertIn(['c1', 'c2'], groups)
        self.assertIn(['a1'], groups)             # 특징 없으면 구도가 다른 사진은 못 묶음

    def test_kmeans_needs_k(self):
        from album.ml import bestcut as B
        km = B.kmeans_groups(self._items(), 2)
        self.assertEqual(sum(len(g) for g in km), 4)   # 특징 있는 4장을 억지로 2묶음에

    def test_pick_best_and_close(self):
        from album.ml import bestcut as B
        r = B.pick_best([
            {'key': 'x', 'face_score': 0.8, 'sharpness': 400, 'brightness': 140},
            {'key': 'y', 'face_score': 0.2, 'sharpness': 400, 'brightness': 140},
        ])
        self.assertEqual((r['best'], r['close']), ('x', False))
        r = B.pick_best([
            {'key': 'x', 'face_score': 0.70, 'sharpness': 400, 'brightness': 140},
            {'key': 'y', 'face_score': 0.69, 'sharpness': 400, 'brightness': 140},
        ])
        self.assertTrue(r['close'])               # 점수 차가 작음 → 선정 이유 후보
        one = B.pick_best([{'key': 'z', 'face_score': 0, 'sharpness': 0, 'brightness': 0}])
        self.assertEqual((one['best'], one['close']), ('z', False))

    def test_face_score_uses_best_face(self):
        import numpy as np
        from album.ml import faces as F
        img = np.random.default_rng(2).integers(0, 255, (600, 800, 3), dtype=np.uint8)
        good = {'box': (300, 200, 200, 200), 'conf': 0.95}
        weak = {'box': (0, 0, 60, 60), 'conf': 0.6}
        self.assertEqual(F.face_score(img, [weak, good]), F.face_score(img, [good]))   # 순서와 상관없이 가장 높은 얼굴


    def test_average_has_no_chain(self):
        # 12/24: 조금씩 이어진 사진 5장 → DBSCAN 은 사슬로 다 묶고, 평균 연결은 안 묶음
        import numpy as np
        from album.ml import bestcut as B
        hashes = ['0000000000000000', 'ffffffffffffffff', '00000000ffffffff', 'ffffffff00000000', '0f0f0f0f0f0f0f0f']
        items = [{'key': f'p{i}', 'dhash': hashes[i],
                  'feat': np.array([np.cos(np.radians(10 * i)), np.sin(np.radians(10 * i)), 0])} for i in range(5)]
        self.assertEqual(len(B.group_photos(items, method='dbscan', eps=0.02)), 1)
        self.assertGreater(len(B.group_photos(items, method='average', thresh=0.02)), 1)

    def test_time_split(self):
        from datetime import datetime, timedelta
        from album.ml import bestcut as B
        t = datetime(2026, 12, 24, 10, 0)
        items = [dict(i, taken_at=t + timedelta(minutes=m)) for i, m in zip(self._items()[3:], (0, 30))]
        self.assertEqual(len(B.group_photos(items)), 2)          # 지문이 같아도 30분 떨어지면 다른 묶음
        items[1]['taken_at'] = t + timedelta(minutes=2)
        self.assertEqual(len(B.group_photos(items)), 1)

    def test_pair_score(self):
        from album.ml import bestcut as B
        sc = B.pair_score([['a', 'b', 'c'], ['d']], [['a', 'b'], ['c', 'd']])
        self.assertEqual(sc, {'right': 1, 'total': 2, 'wrong': 2})

    def test_taken_at(self):
        from io import BytesIO
        from PIL import Image
        from album.ml import quality as Q
        buf = BytesIO()
        Image.new('RGB', (8, 8)).save(buf, 'JPEG')
        self.assertIsNone(Q.taken_at(buf.getvalue()))          # EXIF 없음
        ex = Image.Exif()
        ex[306] = '2026:12:24 10:05:00'
        buf = BytesIO()
        Image.new('RGB', (8, 8)).save(buf, 'JPEG', exif=ex)
        self.assertEqual(Q.taken_at(buf.getvalue()).minute, 5)

    def test_auto_answer(self):
        from album.management.commands.ml_check import auto_answer
        ans, bad = auto_answer(['묶음01_1', '묶음01_2', '묶음01_3_흐림', '묶음02_1', '혼자_거실', '4cb621b4cc6434ca', 'IMG_1', 'IMG_2'])
        self.assertEqual(ans, [['묶음01_1', '묶음01_2', '묶음01_3_흐림']])   # 1장뿐인 묶음02 · 혼자 · 밑줄 없음은 빠짐
        self.assertEqual(bad, {'묶음01_3_흐림'})

    def test_crop_and_color(self):
        # 12/24 방법 A: 얼굴 기준으로 자르기 · 옷 색이 같으면 거리 0 · 다르면 멂
        import numpy as np
        from album.ml import bestcut as B
        img = np.zeros((400, 300, 3), np.uint8)
        img[200:, :] = (0, 0, 255)                                    # 아래쪽 = 빨간 옷
        face = {'box': (125, 100, 50, 50), 'conf': 0.9}
        self.assertEqual(B.baby_crop(img, None).shape, img.shape)     # 얼굴 없으면 전체
        clothes = B.baby_crop(img, face, B.CLOTHES_BOX)
        self.assertEqual(clothes.shape[:2], (125, 125))               # 얼굴 1배 아래부터 2.5배 · 양옆 0.75배
        red = B.color_feat(clothes)
        blue = img.copy(); blue[200:, :] = (255, 0, 0)
        self.assertAlmostEqual(float(red @ red), 1.0, places=5)
        self.assertLess(float(red @ B.color_feat(B.baby_crop(blue, face, B.CLOTHES_BOX))), 0.5)
        self.assertIsNone(B.make_features(img, None, ['color'])['color'])   # 얼굴 없으면 옷 색 안 씀
        feats = B.make_features(img, face, ['color'])
        self.assertEqual(set(feats), {'color'})                       # CNN 은 필요할 때만 계산
        items = B.use_feature([{'key': 'a', 'dhash': '0' * 16, 'feats': feats}], 'color')
        self.assertIsNone(items[0]['feat'])


class MlSceneTests(TestCase):
    """12/24 ML 4단계 (album/ml/scene.py) · CLIP 모델 없이 규칙만"""

    def test_folder_label(self):
        from album.ml import scene as S
        self.assertEqual([S.folder_label(n) for n in ('아기 목욕사진', '아기 식사사진', '아기 외출사진', '아기 자는사진', '베스트컷 사진')],
                         ['bath', 'meal', 'out', 'sleep', None])

    def test_evaluate(self):
        from album.ml import scene as S
        rows = [('meal', 'meal', 0.9), ('meal', 'out', 0.8), ('bath', 'bath', 0.3), ('sleep', 'sleep', 0.7)]
        ev = S.evaluate(rows, 0.5)
        self.assertEqual((ev['done'], ev['right'], ev['skip']), (3, 2, 0.25))   # 확신 0.3 은 '모름'
        self.assertEqual(ev['matrix']['bath'], {'모름': 1})
        self.assertEqual(S.evaluate([], 0.5)['acc'], 0.0)

    def test_scenes_have_names_and_texts(self):
        from album.ml import scene as S
        self.assertEqual(len(S.SCENES), 6)
        self.assertTrue(all(name and texts for name, texts in S.SCENES.values()))

    def test_sleep_first(self):
        from album.ml import scene as S
        self.assertEqual(S.pick({'out': 0.6, 'sleep': 0.35, 'meal': 0.05}), 'sleep')   # 카시트에서 자는 사진
        self.assertEqual(S.pick({'out': 0.75, 'sleep': 0.2, 'meal': 0.05}), 'out')     # 잠 확률이 낮으면 그대로
        self.assertEqual(S.pick({'out': 0.4, 'meal': 0.3, 'sleep': 0.3}), 'out')       # 3등이면 그대로
        r = S.finish({'out': 0.6, 'sleep': 0.35, 'meal': 0.05}, 0.4)
        self.assertEqual((r['scene'], r['conf']), ('sleep', 0.6))                    # 잠으로 골라도 '분류 안 함' 아님
        self.assertIsNone(S.finish({'out': 0.35, 'sleep': 0.33, 'meal': 0.32}, 0.4)['scene'])


class MlReviewTests(TestCase):
    """12/24 업로드 검사 (album/ml/review.py) · 목욕 장면 → A08 에서 부모가 고르기"""

    def test_decide(self):
        from album.ml import review as R
        from album.views import REVIEW_REASONS
        bath = {'top': 'bath', 'probs': {'bath': 0.9}}
        near = {'top': 'home', 'probs': {'home': 0.5, 'bath': 0.35}}
        home = {'top': 'home', 'probs': {'home': 0.9, 'bath': 0.05}}
        face = {'no_face': False}
        self.assertEqual(R.decide(bath, 500, face), ('flagged', 'exposure'))
        self.assertEqual(R.decide(near, 500, face), ('flagged', 'exposure'))       # 1등이 아니어도 놓치지 않게
        self.assertEqual(R.decide(home, 500, face), ('pass', ''))
        self.assertEqual(R.decide(home, 5, face), ('flagged', 'blurry'))
        self.assertEqual(R.decide(None, 500, {'no_face': True}), ('flagged', 'no_face'))   # 장면 모델 없어도 돌아감
        for reason in ('exposure', 'blurry', 'no_face'):
            self.assertIn(reason, REVIEW_REASONS)                                   # 화면 문구가 있는 코드만


class MlPipelineTests(TestCase):
    """12/24 업로드 흐름 함수 (album/ml/pipeline.py) · DB 는 안 건드림"""

    def _jpeg(self, color=(200, 150, 120), gps=True, seed=1):
        from io import BytesIO
        from PIL import Image
        import numpy as np
        rng = np.random.default_rng(seed)
        ramp = np.linspace(-80, 80, 800)[None, :, None] * (1 if seed == 1 else -1)   # 밝기 방향이 다르면 지문이 다름
        arr = (np.array(color) + ramp + rng.integers(-20, 20, (600, 800, 3))).clip(0, 255).astype('uint8')
        im = Image.fromarray(arr)
        ex = Image.Exif()
        ex[306] = '2026:12:24 10:05:00'
        if gps:
            ex[0x8825] = {1: 'N', 2: (37.0, 33.0, 0.0)}        # GPS 정보 (지워져야 함)
        buf = BytesIO()
        im.save(buf, 'JPEG', exif=ex)
        return buf.getvalue()

    def test_prepare_strips_exif(self):
        from io import BytesIO
        from PIL import Image
        from album.ml import pipeline
        got = pipeline.prepare(self._jpeg())
        self.assertEqual(got['taken_at'].minute, 5)                     # 찍은 시간은 원본에서 읽음
        for key in ('image_bytes', 'thumb_bytes'):
            with Image.open(BytesIO(got[key])) as im:
                self.assertEqual(len(im.getexif()), 0)                  # 저장 사본엔 GPS · EXIF 없음
        with Image.open(BytesIO(got['thumb_bytes'])) as im:
            self.assertEqual(max(im.size), 512)
        self.assertIsNone(pipeline.prepare(b'not an image'))
        from PIL import Image
        buf = BytesIO()
        Image.new('RGBA', (20, 20), (0, 0, 0, 0)).save(buf, 'PNG', pnginfo=None)
        with Image.open(BytesIO(pipeline.prepare(buf.getvalue())['thumb_bytes'])) as im:
            self.assertGreater(im.getpixel((5, 5))[0], 240)              # 투명 → 흰 바탕 (검게 안 됨)

    def test_inspect_and_group_day(self):
        from album.ml import pipeline
        a, b = self._jpeg(), self._jpeg(gps=False)
        r = pipeline.inspect(a)
        self.assertIn(r['review_status'], ('pass', 'flagged'))
        self.assertEqual(pipeline.inspect(b'x')['review_status'], 'flagged')
        groups = pipeline.group_day([{'key': 'a', 'data': a}, {'key': 'b', 'data': b},
                                     {'key': 'c', 'data': self._jpeg(color=(30, 60, 200), seed=2)}, {'key': 'bad', 'data': b'x'}])
        self.assertEqual(sorted(sorted(g['keys']) for g in groups), [['a', 'b'], ['c']])   # 같은 사진끼리 · 못 읽는 건 빠짐
        self.assertTrue(all(g['best'] in g['keys'] for g in groups))


@override_settings(ALBUM_REASON_GPT=True)   # GPT 경로 시험 (진짜 API 는 가짜로 바꿔 둠)
class MlReasonTests(TestCase):
    """12/24 ML 7단계 베스트 컷 선정 이유 (album/ml/reason.py) · 실제 API 는 부르지 않음"""

    def _two(self):
        best = {'key': 'a', 'data': b'A', 'face_score': 0.8, 'sharpness': 400, 'brightness': 140}
        second = {'key': 'b', 'data': b'B', 'face_score': 0.5, 'sharpness': 390, 'brightness': 138}
        return best, second

    def test_rule_reason(self):
        from album.ml import reason as R
        best, second = self._two()
        self.assertEqual(R.rule_reason(best, second), '얼굴이 가장 잘 보여요')
        self.assertEqual(R.rule_reason(dict(best, face_score=0.5, sharpness=600), second), '흔들림 없이 가장 선명해요')
        self.assertEqual(R.rule_reason(second, second), '비슷한 사진 중 가장 고르게 잘 나왔어요')

    def test_no_consent_never_calls_api(self):
        from unittest import mock
        from album.ml import reason as R
        with mock.patch.object(R, 'ask_gpt') as ask:
            r = R.best_reason(*self._two(), consent=False)
        ask.assert_not_called()                                         # 동의 없으면 밖으로 안 보냄
        self.assertEqual((r['best'], r['by']), ('a', 'rule'))

    def test_consent_uses_ai_and_checks_words(self):
        from unittest import mock
        from album.ml import reason as R
        with mock.patch.object(R, 'ask_gpt', return_value={'pick': 2, 'reason': '눈을 뜨고 웃는 순간이에요'}):
            r = R.best_reason(*self._two(), consent=True)
        self.assertEqual((r['best'], r['reason'], r['by']), ('b', '눈을 뜨고 웃는 순간이에요', 'ai'))
        with mock.patch.object(R, 'ask_gpt', return_value={'pick': 1, 'reason': '가장 예쁘게 나왔어요'}):
            self.assertEqual(R.best_reason(*self._two(), consent=True)['by'], 'rule')   # 외모 평가 말 → 규칙
        with mock.patch.object(R, 'ask_gpt', return_value=None):
            self.assertEqual(R.best_reason(*self._two(), consent=True)['by'], 'rule')   # 실패 → 규칙
        for bad in ('예뻐요', '귀여운 표정이에요', '이쁜 순간'):
            self.assertIsNone(R._ok(bad))
        self.assertEqual(R._ok('햇살이 비치는 순간이에요'), '햇살이 비치는 순간이에요')

    def test_bath_never_sent_even_with_consent(self):
        from unittest import mock
        from album.ml import reason as R
        best, second = self._two()
        for extra in ({'review_status': 'flagged', 'review_reason': 'exposure'},     # A08 목욕
                      {'review_status': 'pass', 'review_reason': 'exposure'},        # 부모가 공유한 목욕 사진도
                      {'review_status': 'checking', 'review_reason': ''}):           # 검사 중
            with mock.patch.object(R, 'ask_gpt') as ask:
                r = R.best_reason(dict(best, **extra), second, consent=True)
            ask.assert_not_called()
            self.assertEqual(r['by'], 'rule')

    def test_sent_copy_is_small_and_clean(self):
        import base64
        from io import BytesIO
        from PIL import Image
        from album.ml import reason as R
        buf = BytesIO()
        ex = Image.Exif()
        ex[0x8825] = {1: 'N', 2: (37.0, 33.0, 0.0)}
        Image.new('RGB', (2000, 1500), (200, 180, 160)).save(buf, 'JPEG', exif=ex)
        block = R._image_block(buf.getvalue())
        with Image.open(BytesIO(base64.b64decode(block['image_url']['url'].split(',', 1)[1]))) as im:
            self.assertEqual((max(im.size), len(im.getexif())), (512, 0))   # 512px · GPS 없음


try:
    import openai as _openai     # 선택 패키지 (requirements-ai.txt) · 없는 PC 에서는 아래 시험 건너뜀
except ImportError:
    _openai = None


@skipUnless(_openai, 'openai 패키지 없음')
class LlmTests(TestCase):
    """12/24 외부 AI 를 GPT 로 (album/llm.py) · 진짜 OpenAI 는 부르지 않음 (가짜 클라이언트)"""

    def _fake(self, content='{"pick": 2, "reason": "눈을 떴어요"}', finish='stop', refusal=None):
        from types import SimpleNamespace as NS
        sent = {}

        class Fake:
            def __init__(self, **kw):
                self.chat = NS(completions=NS(create=self.create))

            def create(self, **kw):
                sent.update(kw)
                return NS(choices=[NS(finish_reason=finish, message=NS(content=content, refusal=refusal))])
        return Fake, sent

    def test_ask_json_and_reason(self):
        from unittest import mock
        import openai
        from album import llm
        from album.ml import reason as R
        Fake, sent = self._fake()
        with mock.patch.object(openai, 'OpenAI', Fake):
            self.assertIsNone(R.ask_gpt(b'x', b'y'))                  # 깨진 사진 → 보내지 않고 None
            from PIL import Image
            from io import BytesIO
            buf = BytesIO()
            Image.new('RGB', (900, 600), (100, 120, 140)).save(buf, 'JPEG')
            got = R.ask_gpt(buf.getvalue(), buf.getvalue())
        self.assertEqual(got, {'pick': 2, 'reason': '눈을 떴어요'})
        self.assertEqual(sent['model'], llm.model_name())
        parts = sent['messages'][1]['content']
        self.assertEqual(sum(p['type'] == 'image_url' for p in parts), 2)          # 사진은 2장만
        self.assertTrue(parts[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))

    def test_refusal_or_cut_gives_none(self):
        from unittest import mock
        import openai
        from album import llm
        for kw in ({'refusal': '못 해요'}, {'finish': 'length'}, {'content': '그냥 글'}):
            Fake, _ = self._fake(**kw)
            with mock.patch.object(openai, 'OpenAI', Fake):
                self.assertIsNone(llm.ask_json('s', 'u', {}, 'n'))


class MlDetailTests(TestCase):
    """12/24 베스트 컷 세부 기준 (album/ml/detail.py) · CLIP 없이"""

    def test_frontal_and_scores(self):
        import numpy as np
        from album.ml import detail as D
        front = {'box': (60, 40, 80, 80), 'marks': [(80, 70), (120, 70), (100, 90), (85, 110), (115, 110)]}
        side = dict(front, marks=[(80, 70), (120, 70), (118, 90), (85, 110), (115, 110)])
        self.assertEqual(D._frontal(front), 1.0)
        self.assertLess(D._frontal(side), 0.2)                                     # 코가 한쪽 눈 쪽 → 옆모습
        img = np.random.default_rng(0).integers(0, 255, (200, 200, 3), dtype=np.uint8)
        d = D.scores(img, front, use_clip=False)
        self.assertEqual(set(d), {'face_sharp', 'face_bright', 'face_size', 'not_cut', 'frontal', 'wide_shot'})
        self.assertEqual(d['not_cut'], 1.0)
        self.assertEqual(D.scores(img, dict(front, box=(0, 40, 80, 80)), use_clip=False)['not_cut'], 0.0)   # 가장자리 → 잘림
        self.assertEqual(D.scores(img, None), {})

    def test_total_pick_reason(self):
        from album.ml import bestcut as B, detail as D, reason as R
        a = {'face_sharp': 0.9, 'frontal': 1.0, 'eyes_open': 0.9}
        b = {'face_sharp': 0.9, 'frontal': 0.3, 'eyes_open': 0.9}
        self.assertEqual(D.total({}), 0.0)
        self.assertEqual(D.total({'frontal': 0.5}), 0.5)                          # 있는 기준만으로 다시 나눔
        r = B.pick_best([{'key': 'a', 'detail': a}, {'key': 'b', 'detail': b}])   # detail 이 있으면 세부 기준으로
        self.assertEqual(r['best'], 'a')
        self.assertEqual(D.reason(a, b), '정면을 보고 있어요')
        self.assertEqual(D.reason(a, a), D.EVEN_TEXT)
        no_face = [{'key': 'x', 'detail': {}, 'face_score': 0, 'sharpness': 10, 'brightness': 140},
                   {'key': 'y', 'detail': {}, 'face_score': 0, 'sharpness': 500, 'brightness': 140}]
        self.assertEqual(B.pick_best(no_face)['best'], 'y')                       # 모두 얼굴 없음 → 예전 3기준 (선명한 쪽)
        best = {'key': 'a', 'face_score': .5, 'sharpness': 1, 'brightness': 140, 'detail': a}
        second = {'key': 'b', 'face_score': .5, 'sharpness': 1, 'brightness': 140, 'detail': b}
        got = R.best_reason(best, second, consent=True)                            # GPT 꺼짐(기본) → 동의해도 로컬
        self.assertEqual((got['by'], got['reason']), ('rule', '정면을 보고 있어요'))

    def test_wdetail_parse(self):
        from django.core.management.base import CommandError
        from album.management.commands.ml_check import parse_weights
        from album.ml import detail as D
        w = parse_weights('sharp=.15, smile=.25')
        self.assertEqual((w['face_sharp'], w['smile'], w['frontal']), (0.15, 0.25, D.W['frontal']))   # 안 적은 건 그대로
        for bad in ('nose=.1', 'sharp=abc', 'sharp=-1', 'sharp=nan', 'eyes=inf'):
            with self.assertRaises(CommandError):
                parse_weights(bad)

    def test_every_criterion_has_text_and_name(self):
        from album.management.commands.ml_check import SHORT, WKEYS
        from album.ml import detail as D, scene as S
        self.assertAlmostEqual(sum(D.W.values()), 1.0)
        self.assertEqual(set(D.TEXT), set(D.W))                                    # 기준마다 이유 문장
        self.assertEqual(set(WKEYS.values()), set(D.W))                            # --wdetail 이름
        self.assertEqual(set(SHORT), set(D.W))
        self.assertTrue(set(S.TRAITS) <= set(D.W))                                 # CLIP 기준도 가중치 있음

    def test_moments_weights(self):
        from album.ml import detail as D
        self.assertIs(D.weights_for(None), D.W)                                   # 안 고름 → 기본
        w = D.weights_for(['feeling'])
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertEqual((w['smile'], w['calm']), (0, 0))                          # 웃음 기준은 빠지고
        self.assertGreater(w['expressive'], 0.5)                                   # 생생한 표정이 큼
        self.assertGreater(w['face_sharp'], 0)                                     # 기본 품질은 항상
        self.assertEqual(D.weights_for([]), D.weights_for(list(D.DEFAULT_MOMENTS)))
        for bad in (['nope'], ['smile', 'eye', 'play', 'sleep']):
            with self.assertRaises(ValueError):
                D.weights_for(bad)

    def test_crying_photo_wins_when_feeling_picked(self):
        from album.ml import detail as D
        cry = {'face_sharp': 1.0, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'smile': 0, 'calm': .05, 'expressive': .95, 'eyes_open': .1, 'look_cam': .5, 'frontal': .8}
        joy = {'face_sharp': .9, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'smile': .9, 'calm': 1, 'expressive': .3, 'eyes_open': .6, 'look_cam': .9, 'frontal': .9}
        m = [{'key': 'cry', 'detail': cry}, {'key': 'joy', 'detail': joy}]
        self.assertEqual(D.pick(m)['best'], 'joy')                                 # 기본: 웃는 사진
        w = D.weights_for(['feeling'])
        self.assertEqual(D.pick(m, w)['best'], 'cry')                              # 생생한 표정: 우는 사진
        self.assertEqual(D.reason(cry, joy, w), D.TEXT['expressive'])

    def test_family_and_wide_scores(self):
        import numpy as np
        from album.ml import detail as D
        img = np.full((400, 400, 3), 120, np.uint8)
        face = {'box': (150, 150, 40, 40), 'marks': None}
        d = D.scores(img, face, use_clip=False, n_faces=2)
        self.assertEqual(d['with_family'], 1.0)
        self.assertAlmostEqual(d['wide_shot'], round(1 - d['face_size'], 3))
        self.assertNotIn('with_family', D.scores(img, face, use_clip=False))

    def test_moment_rows_cover_all(self):
        from album.ml import detail as D
        shown = [m for _, ms in D.MOMENT_ROWS for m in ms]
        self.assertEqual(sorted(shown), sorted(D.MOMENTS))                       # 13개 모두 화면 두 줄 안에
        for m in ('grow', 'eat', 'held', 'outing', 'special'):
            self.assertAlmostEqual(sum(D.weights_for([m]).values()), 1.0)

    def test_auto_nap_group(self):
        from album.ml import detail as D
        nap1 = {'face_sharp': 1.0, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'sleeping': .95, 'eyes_open': .3, 'smile': .2}
        nap2 = {'face_sharp': .7, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'sleeping': .80, 'eyes_open': .9, 'smile': .6}
        r = D.pick([{'key': 'a', 'detail': nap1}, {'key': 'b', 'detail': nap2}])
        self.assertEqual((r['best'], r['auto']), ('a', ['낮잠']))                 # 눈 뜸 · 웃음은 안 보고 더 곤히 자는 사진
        self.assertNotEqual(D.reason(nap1, nap2), D.TEXT['eyes_open'])
        awake = dict(nap2, sleeping=.1)
        self.assertEqual(D.auto_weights([nap1, awake])[1], [])                   # 반만 자면 낮잠 묶음 아님

    def test_auto_family_mixed(self):
        from album.ml import detail as D
        _, tags = D.auto_weights([{'with_family': 1.0, 'face_sharp': 1}, {'with_family': 0.0, 'face_sharp': 1}])
        self.assertEqual(tags, ['가족'])
        _, tags = D.auto_weights([{'with_family': 1.0}, {'with_family': 1.0}])
        self.assertEqual(tags, [])                                                # 모두 가족 사진이면 비교 안 함

    def test_family_all_faces_not_cut(self):
        import numpy as np
        from album.ml import detail as D
        img = np.full((400, 400, 3), 120, np.uint8)
        baby = {'box': (150, 150, 60, 60), 'marks': None}
        mom_cut = {'box': (0, 100, 60, 60), 'marks': None}                       # 왼쪽 끝에 잘린 엄마 얼굴
        tiny = {'box': (300, 300, 10, 10), 'marks': None}                        # 너무 작은 얼굴은 셈에서 빠짐
        d = D.scores(img, baby, use_clip=False, n_faces=3, all_faces=[baby, mom_cut, tiny])
        self.assertEqual((d['not_cut'], d['with_family']), (0.0, 1.0))
        d = D.scores(img, baby, use_clip=False, n_faces=2, all_faces=[baby, tiny])
        self.assertEqual((d['not_cut'], d['with_family']), (1.0, 0.0))

    def test_reason_uses_group_weights(self):
        from album.ml import detail as D
        nap = lambda s, e: {'face_sharp': 1.0, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'sleeping': s, 'eyes_open': e, 'smile': .3}
        ms = [{'key': k, 'detail': d} for k, d in (('a', nap(.95, .1)), ('b', nap(.9, .1)), ('c', nap(.2, .9)))]
        r = D.pick(ms)
        self.assertEqual(r['auto'], ['낮잠'])                                      # 3장 중 2장 → 낮잠 묶음
        a, c = ms[0]['detail'], ms[2]['detail']
        self.assertNotEqual(D.reason(a, c, r['weights']), D.TEXT['eyes_open'])     # 묶음 가중치를 받으면 눈 뜸으로 비교 안 함

    def test_moment_order_matters(self):
        from album.ml import detail as D
        w = D.weights_for(['feeling', 'play', 'sleep'])
        self.assertGreater(w['expressive'], w['playing'])
        self.assertGreater(w['playing'], w['sleeping'])                            # 1번 > 2번 > 3번
        self.assertAlmostEqual(w['expressive'] / w['playing'], 0.5 / 0.3)
        self.assertAlmostEqual(sum(D.weights_for(['play', 'eat']).values()), 1.0)

    def test_reason_needs_real_value(self):
        from album.ml import detail as D
        w = D.weights_for(['outing'])
        a = {'face_sharp': 1, 'face_bright': .97, 'face_clear': 1, 'not_cut': 1, 'outdoor': .26}
        b = dict(a, outdoor=.09, face_bright=.98)
        self.assertNotEqual(D.reason(a, b, w), D.TEXT['outdoor'])                  # 1등도 실내(0.26) → 바깥 풍경 문장 안 씀
        self.assertEqual(D.reason(dict(a, outdoor=.8), b, w), D.TEXT['outdoor'])


class BestMomentsTests(DbPhotos, TestCase):
    """A03-1 베스트 고르는 기준 (보고 싶은 순간 · 12/24) · FamilyGroup.bestcut_moments 에 저장 (12/29)"""

    def _day(self):
        return self.client.get(self.day_url())

    def _post(self, **data):
        return self.client.post(reverse('album:best_moments'), dict({'day': self.DAY.isoformat()}, **data))

    def saved(self):
        from album.models import FamilyGroup
        return FamilyGroup.objects.get(child=self.child).bestcut_moments

    def test_modal_default(self):
        r = self._day()
        self.assertContains(r, 'id="best-moments"')
        self.assertContains(r, 'name="order" value="smile,eye"')                  # 기본: 웃는 얼굴 · 눈 맞춤
        self.assertContains(r, 'name="moment"', count=13)
        html = r.content.decode()
        self.assertLess(html.index('이 순간들로 고르기'), html.index('name="reset"'))         # Enter → 저장 (기본으로 아님)

    def test_save_order(self):
        r = self._post(order='feeling,play,sleep', moment=['play', 'sleep', 'feeling'])
        self.assertRedirects(r, self.day_url(), fetch_redirect_response=False)
        self.assertEqual(self.saved(), ['feeling', 'play', 'sleep'])                # 누른 순서 그대로
        self.assertContains(self._day(), 'name="order" value="feeling,play,sleep"')

    def test_bad_values(self):
        self._post(order='nope,smile,smile,eye,play,sleep', moment=['nope', 'sleep', 'play', 'eye', 'smile', 'smile'])
        self.assertEqual(self.saved(), ['smile', 'eye', 'play'])                    # 모르는 값 · 겹침 빼고 3개까지
        self._post(order='smile,eye', moment=['feeling'])                            # JS 없음: 숨은 order 가 옛값이어도 체크가 기준
        self.assertEqual(self.saved(), ['feeling'])
        self._post(order='', moment=['eat', 'held'])                                 # order 가 비면 칸 순서
        self.assertEqual(self.saved(), ['eat', 'held'])

    def test_reset_and_empty(self):
        self._post(order='eat', moment=['eat'])
        self._post(reset='1', order='eat', moment=['eat'])
        self.assertEqual(self.saved(), [])
        self._post(order='eat', moment=['eat'])
        self._post(order='eat')                                                      # 하나도 체크 안 함 → 기본
        self.assertEqual(self.saved(), [])

    def test_bad_day_and_get(self):
        r = self.client.post(reverse('album:best_moments'), {'day': 'x', 'order': 'eat', 'moment': 'eat'})
        self.assertRedirects(r, reverse('album:calendar'), fetch_redirect_response=False)
        self._post(reset='1')
        r = self.client.get(reverse('album:best_moments') + '?order=eat&moment=eat')  # GET 은 저장 안 함
        self.assertRedirects(r, reverse('album:calendar'), fetch_redirect_response=False)
        self.assertEqual(self.saved(), [])

    def test_pick_best_passes_moments(self):
        from album.ml import bestcut as B, detail as D
        cry = {'face_sharp': 1.0, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'smile': 0, 'calm': .05, 'expressive': .95, 'eyes_open': .1, 'look_cam': .5, 'frontal': .8}
        joy = {'face_sharp': .9, 'face_bright': .9, 'face_clear': 1, 'not_cut': 1, 'smile': .9, 'calm': 1, 'expressive': .3, 'eyes_open': .6, 'look_cam': .9, 'frontal': .9}
        m = [dict(key='cry', detail=cry, face_score=1, sharpness=1, brightness=1), dict(key='joy', detail=joy, face_score=1, sharpness=1, brightness=1)]
        self.assertEqual(B.pick_best(m)['best'], 'joy')
        self.assertEqual(B.pick_best(m, D.weights_for(['feeling']))['best'], 'cry')      # 업로드 묶기에도 부모 선택이 넘어감


class NewsCheckCommandTests(TestCase):
    def test_runs_without_key(self):
        import os
        from io import StringIO
        from unittest import mock
        from django.core.management import call_command
        out = StringIO()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OPENAI_API_KEY', None)
            call_command('news_check', stdout=out)
        text = out.getvalue()
        self.assertEqual(text.count('이름 숨김: OK'), 3)                            # 아이 이름은 밖으로 안 감
        self.assertIn('AI 초안 0/3', text)                                         # 키 없으면 문장 틀


class NewsFilterTests(TestCase):
    """신문 AI 초안: 지어낸 말 거르기 · 문단 수 · 사진 속 모습 (12/24 PC 시험 뒤)"""

    def test_drop_made_up_people_and_health(self):
        from album import news_draft as N
        facts = {'수유 횟수': '6회', '사진 장수': '2장'}
        d = {'headline': '○○, 오늘도 수유!', 'caption': '수유 시간',
             'body': ['○○는 오늘 6번 수유했다. 엄마와 아빠는 ○○가 건강하게 자라는 모습을 보며 기뻐했다.', '둘째 문단이다.']}
        got = N.clean(d, '서아', facts)
        self.assertEqual(got['body'], ['서아는 오늘 6번 수유했다.'])            # 지어낸 문장 빠짐 · 기록 2칸 → 1문단

    def test_person_in_record_is_kept(self):
        from album import news_draft as N
        facts = {'하루 메모': '오늘 외할머니가 오셨다', '수면': '13시간', '수유 횟수': '7회'}
        d = {'headline': '외할머니 방문', 'caption': '', 'body': ['외할머니가 오셨다. 할아버지도 웃었다.']}
        self.assertEqual(N.clean(d, '서아', facts)['body'], ['외할머니가 오셨다.'])

    def test_all_dropped_goes_template(self):
        from unittest import mock
        from album import news_draft as N
        bad = {'headline': '○○ 건강 소식', 'caption': '', 'body': ['엄마가 기뻐했다.']}
        with mock.patch.object(N, 'ai_draft', return_value=bad):
            draft, source = N.make_draft({'feed': 6}, '서아')
        self.assertEqual(source, 'template')

    def test_photo_moments(self):
        from album import news_draft as N
        got = N.photo_moments([{'smile': .9, 'playing': .2}, {'playing': .8}, None, {}])
        self.assertEqual(got, ['웃는 얼굴', '노는 모습'])
        facts = N.build_facts({'photo_moments': got}, '서아')
        self.assertEqual(facts['사진 속 모습'], '웃는 얼굴, 노는 모습')
        self.assertIn('웃는 얼굴', ' '.join(N.template_draft(facts)['body']))

    def test_no_false_hits(self):
        from album import news_draft as N
        known = '비가 와서 집에서 놀았다'
        for ok in ('인형을 안고 놀았다.', '블록으로 모형을 만들었다.', '여러 형태를 쌓았다.', '이모저모 바쁜 하루였다.'):
            self.assertTrue(N._ok_sentence(ok, known), ok)
        for bad in ('온 가족이 웃었다.', '형이 놀아 줬다.', '아버지가 안아 줬다.', '건강하게 자란다.', '열이 났다.'):
            self.assertFalse(N._ok_sentence(bad, known), bad)
        self.assertTrue(N._ok_sentence('병원에 다녀왔다.', '오늘 병원 다녀옴'))      # 부모가 적은 사실은 그대로
        self.assertFalse(N._ok_sentence('병원에 다녀왔다.', known))
        self.assertEqual(N.photo_moments([{'with_family': 1.0}]), ['가족과 함께한 모습'])

    def test_guess_and_caption(self):
        from album import news_draft as N
        facts = {'수유 횟수': '6회', '사진 장수': '2장'}
        d = {'headline': '○○의 하루', 'caption': '수유 중인 ○○의 모습',
             'body': ['○○는 오늘 6번 수유를 했다. 바쁜 하루였겠지만, 맛있는 시간을 보냈다.']}
        got = N.clean(d, '서아', facts)
        self.assertEqual(got['body'], ['서아는 오늘 6번 수유를 했다.'])          # 추측하는 말 빠짐
        self.assertEqual(got['caption'], '오늘의 서아 (2장 중 엄선한 한 장)')           # 사진 분석 없으면 사진 설명은 코드가
        facts2 = dict(facts, **{'사진 속 모습': '노는 모습'})
        self.assertEqual(N.clean(dict(d, caption='노는 ○○'), '서아', facts2)['caption'], '노는 서아')
        self.assertFalse(N._ok_sentence('큰 즐거움이 되었을 것 같다.', ''))

    def test_guess_more_and_scene_only_caption(self):
        from album import news_draft as N
        for bad in ('정말 즐거웠겠다.', '신났겠다.', '즐거울 것이다.', '좋은 하루가 될 것이다.', '기뻤던 것 같아요.', '웃는 듯하다.'):
            self.assertFalse(N._ok_sentence(bad, ''), bad)
        for ok in ('똑같았다.', '같이 놀았다.', '블록을 쌓았다.'):
            self.assertTrue(N._ok_sentence(ok, ''), ok)
        self.assertTrue(N._ok_sentence('졸린 것 같다고 적었다.', '졸린 것 같다'))      # 부모가 적은 말은 그대로
        facts = {'사진 속 장면': '거실', '사진 장수': '3장', '수면': '12시간'}             # 장면만 있음 → AI 사진 설명 안 씀
        got = N.clean({'headline': '거실의 하루', 'caption': '웃는 ○○', 'body': ['○○는 12시간 잤다.']}, '서아', facts)
        self.assertEqual(got['caption'], '오늘의 서아 (3장 중 엄선한 한 장)')

    def test_emotion_needs_evidence_and_headline_not_copy(self):
        from album import news_draft as N
        facts = {'수유 횟수': '6회', '사진 장수': '2장'}
        d = {'headline': '○○는 오늘 6번 수유를 했다', 'caption': '',
             'body': ['○○는 오늘 6번 수유를 했다. 즐거운 시간을 보냈다.']}
        got = N.clean(d, '서아', facts)
        self.assertEqual(got['body'], ['서아는 오늘 6번 수유를 했다.'])           # 근거 없는 감정 → 빠짐
        self.assertNotEqual(got['headline'], '서아는 오늘 6번 수유를 했다')       # 본문을 베낀 제목 → 문장 틀 제목
        facts2 = dict(facts, **{'사진 속 모습': '웃는 얼굴'})
        got2 = N.clean(dict(d, headline='꼬박꼬박 수유!'), '서아', facts2)
        self.assertEqual(got2['body'], ['서아는 오늘 6번 수유를 했다. 즐거운 시간을 보냈다.'])   # 웃는 얼굴 → 감정 말 그대로
        self.assertEqual(got2['headline'], '꼬박꼬박 수유!')
        self.assertTrue(N._ok_sentence('즐겁게 놀았다.', '즐겁게 놀았다고 메모', feel=False))   # 부모가 쓴 말은 그대로

    def test_short_headline_ok_and_caption_feel(self):
        from album import news_draft as N
        facts = {'첫 순간': '첫 뒤집기', '수면': '13시간', '수유 횟수': '7회', '사진 속 모습': '곤히 자는 모습'}
        d = {'headline': '○○, 드디어 첫 뒤집기!', 'caption': '즐거운 순간',
             'body': ['○○는 오늘 드디어 첫 뒤집기를 했다.']}
        got = N.clean(d, '서아', facts)
        self.assertEqual(got['headline'], '서아, 드디어 첫 뒤집기!')              # 짧은 제목은 그대로
        self.assertEqual(got['caption'], '오늘의 서아')                           # 자는 모습뿐 → '즐거운' 사진 설명 안 씀

    def test_template_has_sense(self):
        from album import news_draft as N
        t = lambda r: N.template_draft(N.build_facts(r, '서아'))['headline']
        self.assertEqual(t({'first': '첫 뒤집기'}), '[속보] ○○, 첫 뒤집기!')
        self.assertEqual(t({'first': '첫 이'}), '[속보] ○○, 첫 이!')                 # '첫 이 성공' 같은 어색한 말 없음
        self.assertEqual(t({'photo_moments': ['곤히 자는 모습']}), '쉿! ○○, 꿈나라 출장 중')
        self.assertEqual(t({'sleep': '13시간'}), '13시간 쿨쿨, 꿈나라 출장 완료')
        self.assertEqual(t({'feed': 6}), '하루 6번, 꼬박꼬박 냠냠')
        self.assertEqual(t({'feed': 2}), '오늘의 냠냠 일지, 수유 2번')              # 적으면 '꼬박꼬박' 안 씀
        self.assertEqual(t({'sleep': '45분'}), '○○ 일보, 오늘의 하루 소식')          # '45분' 을 45시간으로 읽지 않음
        self.assertEqual(t({}), '○○ 일보, 오늘의 하루 소식')
        for r in ({'first': '첫 뒤집기', 'memo': '외할머니 오심', 'feed': 7}, {'feed': 6}, {'photo_moments': ['웃는 얼굴']}):
            d = N.template_draft(N.build_facts(r, '서아'))
            text = ' '.join([d['headline'], *d['body'], d['caption']])
            self.assertIsNone(N.HEALTH_RE.search(text))                              # 센스 있어도 건강 · 추측 말 없음
            self.assertIsNone(N.GUESS_RE.search(text))

    def test_pc4_fake_quote_caption_people_empty_words(self):
        from album import news_draft as N
        facts = {'첫 순간': '첫 뒤집기', '첫 순간 메모': '○○가 처음으로 혼자 뒤집었어요!', '하루 메모': '오늘 외할머니가 오셨다',
                 '수면': '13시간', '수유 횟수': '7회', '사진 장수': '12장', '사진 속 모습': '웃는 얼굴'}
        d = {'headline': '[속보] ○○, 첫 뒤집기 성공!', 'caption': '외할머니와 함께하는 시간',
             'body': ['○○가 처음으로 혼자 뒤집었다. 가족 기록에 따르면 이번 첫 순간이 정말 특별했다고 한다.',
                      '가족 기록에 따르면 "○○가 처음으로 혼자 뒤집었어요!"라고 한다. ○○는 7번의 수유를 했다고 한다.']}
        got = N.clean(d, '서아', facts)
        self.assertEqual(got['body'][0], '서아가 처음으로 혼자 뒤집었다.')                      # 가짜 인용 빠짐
        self.assertIn('처음으로 혼자 뒤집었어요', got['body'][1])                              # 진짜 인용 · 기록 숫자는 남음
        self.assertIn('7번의 수유', got['body'][1])
        self.assertEqual(got['caption'], '오늘의 서아 (12장 중 엄선한 한 장)')                  # 메모 속 사람은 사진 설명에 X
        few = {'수유 횟수': '6회', '사진 장수': '2장'}
        d2 = {'headline': '오늘도 맛있는 수유 6회', 'caption': '',
              'body': ['○○는 하루에 6번 수유를 했다. 수유 시간은 언제나 중요한 시간이다.']}
        got2 = N.clean(d2, '서아', few)
        self.assertEqual(got2['body'], ['서아는 하루에 6번 수유를 했다.'])                     # 빈말 빠짐
        self.assertEqual(got2['headline'], '하루 6번, 꼬박꼬박 냠냠')                          # '맛있는' 제목만 문장 틀로 (본문은 AI 그대로)

    def test_pc4_review_edges(self):
        from album import news_draft as N
        known = '첫 뒤집기 12장 7회'
        self.assertFalse(N._ok_sentence('가족 기록에 "정말 놀라웠다라고 7번 말했다고 한다.', known))   # 따옴표 짝 없음
        self.assertFalse(N._ok_sentence('"엄청 신기했다"는 말이 나왔다.', known))                  # 전해 들은 말
        self.assertTrue(N._ok_sentence('수유는 7번 했다고 한다.', known))                          # 7번 = 7회
        self.assertFalse(N._ok_sentence('12번 뒤집었다고 한다.', known))                           # 12장 ≠ 12번
        few = {'첫 순간': '첫 이', '사진 장수': '2장'}
        self.assertTrue(N._has_fact('서아의 첫 이가 났다.', few))                                    # 1글자 낱말도 값 통째로
        self.assertFalse(N._has_fact('2장의 사진은 소중한 추억이다.', few))                           # 사진 장수 · 흔한 말은 사실 X
        self.assertFalse(N._has_fact('집에서 보내는 하루는 언제나 특별하다.', {'하루 메모': '집에서 블록 놀이'}))   # '집에서' 만으론 사실 X
        self.assertTrue(N._has_fact('블록 놀이를 했다.', {'하루 메모': '집에서 블록 놀이'}))

    def test_pc5_people_only_in_memo(self):
        from album import news_draft as N
        known = '오늘 외할머니가 오셨다 웃는 얼굴'
        self.assertTrue(N._ok_sentence('오늘 외할머니가 오셨다.', known, True, False))
        self.assertFalse(N._ok_sentence('서아는 외할머니와 즐겁게 놀았다.', known, True, False))   # 메모엔 '오셨다' 뿐
        self.assertTrue(N._ok_sentence('서아는 외할머니와 즐겁게 놀았다.', known + ' 가족과 함께한 모습', True, True))   # 사진에 가족이 있으면 허용
        self.assertTrue(N._ok_sentence('서아는 웃는 얼굴로 즐겁게 놀았다.', known, True, False))   # 사람 없는 문장은 그대로

    def test_pc5_review_headline_and_groups(self):
        from album import news_draft as N
        facts = {'하루 메모': '오늘 외할머니가 오셨다', '수유 횟수': '7회', '수면': '13시간', '사진 속 모습': '웃는 얼굴'}
        got = N.clean({'headline': '외할머니와 함께 즐거운 하루', 'caption': '', 'body': ['오늘 외할머니가 오셨다.']}, '서아', facts)
        self.assertNotIn('외할머니', got['headline'])                                       # 제목도 같은 규칙
        self.assertTrue(N._ok_sentence('서아는 아빠와 함께 놀았다.', '아빠랑 놀았다', True, False))      # 같은 묶음 말이면 허용
        self.assertTrue(N._ok_sentence('외할머니 품에 안겨 잠들었다.', '외할머니 품에 안긴 모습', True, False))

    def test_pc6_keep_memo_report_tone_headline(self):
        from album import news_draft as N
        facts = {'첫 순간': '첫 뒤집기', '첫 순간 메모': '○○가 처음으로 혼자 뒤집었어요!', '하루 메모': '오늘 외할머니가 오셨다',
                 '사진 속 장면': '거실, 놀이', '수면': '13시간', '수유 횟수': '7회', '사진 장수': '12장', '사진 속 모습': '웃는 얼굴, 뒤집거나 서는 몸짓'}
        d = {'headline': '[속보] ○○, 처음으로 혼자 뒤집기 성공!', 'caption': '',
             'body': ['○○가 처음으로 혼자 뒤집었다.', '거실에서 신나는 놀이가 진행되었다.', '수면은 13시간, 수유는 7회 했다. 사진 속 ○○는 웃는 얼굴이었다.']}
        got = N.clean(d, '서아', facts)
        text = ' '.join(got['body'])
        self.assertNotIn('진행되었다', text)                                                 # 보고서 말투 문장 빠짐
        self.assertIn('오늘 외할머니가 오셨다', text)                                         # 빠진 메모는 다시 실림
        self.assertEqual(text.count('처음으로 혼자 뒤집'), 1)                                # 실린 메모는 두 번 안 실음
        self.assertLessEqual(len(got['body']), N.BODY_MAX_PARAS)
        few = {'수유 횟수': '6회', '사진 장수': '2장'}
        got2 = N.clean({'headline': '수유는 6번, 배부르게 잘 먹었다!', 'caption': '', 'body': ['하루 동안 ○○는 수유를 6번 했다.']}, '서아', few)
        self.assertEqual(got2['headline'], '하루 6번, 꼬박꼬박 냠냠')                         # '~다!' 제목 · 꾸밈 → 문장 틀 제목

    def test_pc6_review_edges(self):
        from album import news_draft as N
        facts = {'하루 메모': '오늘 외할머니가 오셨다', '수면': '13시간', '수유 횟수': '7회'}
        self.assertIsNone(N.clean({'headline': '제목!', 'caption': '', 'body': ['놀이가 진행되었다.']}, '서아', facts))   # 다 걸러지면 문장 틀로
        self.assertIsNone(N.HEADLINE_SENTENCE_RE.search('까르르 바다!'))                     # 명사 '바다' 는 그대로
        self.assertTrue(N.HEADLINE_SENTENCE_RE.search('배부르게 잘 먹었다!'))
        self.assertFalse(N._mentioned('낮잠 안 잤다', '서아는 낮잠을 잤다.'))                  # 뜻이 뒤집히는 메모
        got = N._keep_memos(['서아는 13시간 잤다.'], {'하루 메모': '"맘마"라고 했다'}, 3)
        self.assertEqual(got[-1], '하루 메모에는 "\'맘마\'라고 했다"라고 적혀 있다.')           # 겹따옴표 → 홑따옴표

    def test_name_josa_batchim(self):
        from album import news_draft as N
        self.assertEqual(N.put_name('○○가 웃었다. ○○는 잤다. ○○를 안았다.', '서준'), '서준이가 웃었다. 서준이는 잤다. 서준이를 안았다.')
        self.assertEqual(N.put_name('○○가 웃었다. 오늘의 ○○', '서아'), '서아가 웃었다. 오늘의 서아')     # 받침 없으면 그대로
        self.assertEqual(N.put_name('[속보] ○○, 첫 뒤집기! 오늘의 ○○', '서준'), '[속보] 서준, 첫 뒤집기! 오늘의 서준')   # 조사 없으면 그대로
        self.assertEqual(N.put_name('○○가 웃었다', 'Joon'), 'Joon가 웃었다')
        self.assertEqual(N.put_name('○○에게도 ○○처럼 ○○까지', '서준'), '서준이에게도 서준이처럼 서준이까지')                               # 한글 아닌 이름은 손대지 않음
        d = N.template_draft(N.build_facts({'first': '첫 뒤집기', 'sleep': '13시간', 'feed': 7}, '서준'))
        text = ' '.join(N.clean(d, '서준')['body'])
        self.assertNotIn('서준는', text)
        self.assertIn('서준이는', text)

    def test_ai_headline_too_long(self):
        from album import news_draft as N
        facts = {'첫 순간': '첫 뒤집기', '수면': '13시간', '수유 횟수': '7회'}
        d = {'headline': '[속보] ○○, 처음으로 혼자 뒤집기 성공!', 'caption': '', 'body': ['○○가 처음으로 혼자 뒤집었다.']}
        self.assertEqual(N.clean(d, '서아', facts)['headline'], '[속보] 서아, 첫 뒤집기!')          # 24자 → 문장 틀 제목
        self.assertEqual(N.clean(dict(d, headline='[속보] ○○, 데굴데굴 첫 뒤집기!'), '서아', facts)['headline'],
                         '[속보] 서아, 데굴데굴 첫 뒤집기!')                                          # 20자 이내는 그대로


class SceneEncodeCacheTests(TestCase):
    def test_same_image_same_key(self):
        import numpy as np
        from album.ml import scene
        a = np.zeros((40, 60, 3), np.uint8)
        b = a.copy()
        c = a.copy(); c[0, 0] = 255                          # 7칸마다 고르는 자리 (0,0) 이 다름
        self.assertEqual(scene._img_key(a), scene._img_key(b))
        self.assertNotEqual(scene._img_key(a), scene._img_key(c))
        self.assertNotEqual(scene._img_key(a), scene._img_key(np.zeros((60, 40, 3), np.uint8)))   # 모양이 다르면 다름

    def test_no_clip_returns_empty(self):
        import numpy as np
        from unittest import mock
        from album.ml import scene
        with mock.patch.object(scene, '_clip', return_value=None), \
                mock.patch.object(scene, '_trait_text', return_value=None):      # lru_cache 에 None 이 남지 않게
            self.assertIsNone(scene._encode(np.zeros((8, 8, 3), np.uint8)))
            self.assertEqual(scene.traits(np.zeros((8, 8, 3), np.uint8), 'image'), {})


class ViewDbTests(DbPhotos, TestCase):
    """DB 연결 ② (12/29): 홈 · 달력 · 날짜별 · 상세 · 다운로드 (그린 사진)"""

    def family(self, side='maternal', **perm):
        """승인된 외가 가족 브라우저 (자기 아이 없음)"""
        from django.test import Client
        from album.access import family_group
        from album.models import FamilyMember
        c = Client()
        gm, kid = login_member(c, 'gm@example.com', '남')
        kid.delete()
        FamilyMember.objects.create(group=family_group(self.child), member=gm, relation='외할머니', side=side,
                                    status='ok', **perm)
        return c, gm

    def test_home_today_best_swap_and_reset(self):
        from django.utils import timezone
        from album.models import Photo, PhotoGroup
        today = timezone.localdate()
        g = PhotoGroup.objects.create(child=self.child, group_date=today)
        Photo.objects.filter(pk__in=[p.pk for p in self.photos[:2]]).update(
            taken_at=timezone.now(), photo_group=g)
        g.best_photo = self.photos[0]
        g.save()
        res = self.client.get(reverse('album:home'))
        self.assertContains(res, reverse('album:photo_file', args=[self.photos[0].public_id]))
        self.assertContains(res, 'href="#swap-best"')
        self.client.post(reverse('album:home'), {'action': 'pick', 'photo': str(self.photos[1].public_id)})
        g.refresh_from_db()
        self.assertEqual((g.best_photo, g.is_user_pick), (self.photos[1], True))
        self.assertContains(self.client.get(reverse('album:home')), '내가 고른 한 장')
        self.client.post(reverse('album:home'), {'action': 'pick', 'photo': str(self.photos[2].public_id)})   # 다른 묶음 사진은 무시
        g.refresh_from_db()
        self.assertEqual(g.best_photo, self.photos[1])
        self.client.post(reverse('album:home'), {'action': 'reset'})
        self.assertFalse(PhotoGroup.objects.filter(child=self.child, group_date=today, is_user_pick=True).exists())

    def test_home_empty_today(self):
        res = self.client.get(reverse('album:home'))
        self.assertContains(res, '오늘 사진이 아직 없어요')
        self.assertNotContains(res, 'href="#swap-best"')

    def test_calendar_counts_and_thumb(self):
        res = self.client.get(reverse('album:calendar') + '?ym=2026-12')
        self.assertContains(res, f'{self.COUNT}장')
        self.assertContains(res, reverse('album:photo_file', args=[self.photos[0].public_id]) + '?size=thumb')

    def test_day_memo_tags_visibility(self):
        from album.models import DayMemo, Photo, PhotoTag
        url = self.day_url()
        self.client.post(url, {'memo': '처음으로 뒤집었어요'})
        self.assertEqual(DayMemo.objects.get(child=self.child).text, '처음으로 뒤집었어요')
        self.assertContains(self.client.get(url), '처음으로 뒤집었어요')
        self.client.post(url, {'memo': ''})                                          # 빈 칸 → 지우기
        self.assertFalse(DayMemo.objects.exists())
        self.client.post(url, {'photo': '2', 'place': 'out', 'activity': 'meal'})
        tags = {t.kind: (t.code, t.is_auto, t.edited) for t in PhotoTag.objects.filter(photo=self.photos[1])}
        self.assertEqual(tags, {'place': ('out', False, True), 'activity': ('meal', False, True)})
        self.client.post(url, {'photos': [str(self.photos[0].public_id), str(uuid.uuid4())], 'visibility': 'private'})
        self.assertEqual(list(Photo.objects.order_by('photo_id').values_list('visibility', flat=True)),
                         ['private', 'family', 'family'])

    def test_day_404_and_prev_next(self):
        from datetime import datetime, time
        from django.core.files.base import ContentFile
        from django.utils import timezone
        from album.models import Photo
        self.assertEqual(self.client.get(reverse('album:day', args=['2026-12-08'])).status_code, 404)
        ph = Photo(child=self.child, uploader=self.me, review_status='pass',
                   taken_at=timezone.make_aware(datetime.combine(date(2026, 12, 9), time(8))))
        ph.image.save('x.jpg', ContentFile(jpeg_bytes()), save=False)
        ph.save()
        self.assertContains(self.client.get(self.day_url()), reverse('album:day', args=['2026-12-09']))

    def test_family_sees_only_passed_and_side(self):
        from album.models import Photo
        Photo.objects.filter(pk=self.photos[0].pk).update(review_status='checking')
        Photo.objects.filter(pk=self.photos[1].pk).update(visibility='paternal')
        c, _ = self.family()
        html = c.get(self.day_url()).content.decode()
        self.assertNotIn(str(self.photos[0].public_id), html)                       # 검사 중
        self.assertNotIn(str(self.photos[1].public_id), html)                       # 친가만
        self.assertIn(str(self.photos[2].public_id), html)
        self.assertNotIn('name="memo"', html)                                        # 가족은 메모 · 태그 못 고침
        self.assertNotIn('태그 저장', html)
        self.assertEqual(c.post(self.day_url(), {'memo': 'x'}).status_code, 404)
        self.assertEqual(c.get(reverse('album:photo', args=[self.photos[0].public_id])).status_code, 404)

    def test_detail_make_best_visibility_trash(self):
        from album.models import Photo
        p = self.photos[2]
        url = reverse('album:photo', args=[p.public_id])
        res = self.client.get(url)
        self.assertContains(res, reverse('album:photo_file', args=[p.public_id]))
        self.client.post(url, {'make_best': str(p.public_id)})
        self.group.refresh_from_db()
        self.assertEqual((self.group.best_photo, self.group.is_user_pick), (p, True))
        self.client.post(url, {'visibility': 'maternal'})
        p.refresh_from_db()
        self.assertEqual(p.visibility, 'maternal')
        self.client.post(url, {'trash': str(p.public_id)})
        p.refresh_from_db()
        self.assertIsNotNone(p.deleted_at)
        from album.models import PhotoGroup                                          # 고른 대표가 휴지통 → 그날 다시 묶기
        g = PhotoGroup.objects.get(child=self.child, group_date=self.DAY)
        self.assertEqual((g.best_photo, g.is_user_pick), (self.photos[0], False))

    def test_family_detail_and_download_rules(self):
        from album.models import Photo
        c, gm = self.family(perm_album_upload=True)
        p = self.photos[0]
        url = reverse('album:photo', args=[p.public_id])
        res = c.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'photo_download')
        self.assertEqual(c.get(reverse('album:photo_download', args=[p.public_id])).status_code, 404)   # 남이 올린 사진
        c.post(url, {'make_best': str(p.public_id), 'visibility': 'private', 'trash': str(p.public_id)})
        p.refresh_from_db()
        self.assertEqual((p.visibility, p.deleted_at), ('family', None))            # 가족은 못 바꿈 · 못 지움
        Photo.objects.filter(pk=p.pk).update(uploader=gm)
        self.assertEqual(c.get(reverse('album:photo_download', args=[p.public_id])).status_code, 200)   # 내가 올린 사진

    def test_download_name_and_file(self):
        p = self.photos[0]
        res = self.client.get(reverse('album:photo_download', args=[p.public_id]))
        self.assertEqual(res.status_code, 200)
        self.assertIn('attachment', res['Content-Disposition'])
        self.assertIn('2026-12-07_09-00.jpg', res['Content-Disposition'])
        self.assertTrue(b''.join(res.streaming_content).startswith(b'\xff\xd8'))    # JPEG



class Step3DbTests(DbPhotos, TestCase):
    """DB 연결 ③ (12/29): 확인 필요 · 휴지통 · 장면별 · 첫 순간"""
    COUNT = 4

    family = ViewDbTests.family

    def test_review_choices_and_later(self):
        from album.models import Photo
        for p, why in zip(self.photos[:3], ('exposure', 'no_face', 'blurry')):
            Photo.objects.filter(pk=p.pk).update(review_status='flagged', review_reason=why)
        url = reverse('album:review')
        res = self.client.get(url)
        self.assertContains(res, '3장 남았어요')
        self.assertContains(res, reverse('album:photo_file', args=[self.photos[0].public_id]))
        a, b, c = (str(p.public_id) for p in self.photos[:3])
        self.client.post(url, {'photo': a, 'later': '1'})                           # 나중에 → 맨 뒤로 · 그대로 flagged
        html = self.client.get(url).content.decode()
        self.assertLess(html.index(b), html.index(a))
        self.client.post(url, {'photo': b, 'choice': 'share'})
        self.client.post(url, {'photo': c, 'choice': 'delete'})
        self.client.post(url, {'photo': a, 'choice': 'private'})
        got = {str(p.public_id): (p.review_status, p.visibility, p.deleted_at is not None) for p in Photo.objects.all()}
        self.assertEqual(got[a], ('pass', 'private', False))
        self.assertEqual(got[b], ('pass', 'family', False))
        self.assertEqual(got[c][2], True)
        self.assertContains(self.client.get(url), '확인할 사진이 없어요')

    def test_review_family_404(self):
        c, _ = self.family()
        self.assertEqual(c.get(reverse('album:review')).status_code, 404)

    def test_trash_restore_and_delete(self):
        import os
        from django.utils import timezone
        from album.models import FirstMoment, Photo
        p1, p2 = self.photos[1], self.photos[2]
        FirstMoment.objects.create(child=self.child, photo=p2, name='첫 웃음', day=self.DAY, created_by=self.me)
        Photo.objects.filter(pk__in=[p1.pk, p2.pk]).update(deleted_at=timezone.now(), deleted_by=self.me)
        url = reverse('album:trash')
        res = self.client.get(url)
        self.assertContains(res, '30일 남음')
        thumb = reverse('album:photo_file', args=[p1.public_id]) + '?size=thumb&amp;trash=1'
        self.assertContains(res, thumb)
        self.assertEqual(self.client.get(thumb.replace('&amp;', '&')).status_code, 200)   # 휴지통 썸네일
        self.client.post(url, {'action': 'restore', 'photo': [str(p1.public_id)]})
        p1.refresh_from_db()
        self.assertIsNone(p1.deleted_at)
        path = p2.image.path
        self.client.post(url, {'action': 'delete', 'photo': [str(p2.public_id), str(self.photos[0].public_id)]})
        self.assertFalse(Photo.objects.filter(pk=p2.pk).exists())                    # 파일까지
        self.assertFalse(os.path.exists(path))
        self.assertTrue(Photo.objects.filter(pk=self.photos[0].pk, deleted_at=None).exists())   # 휴지통 밖 사진은 무시
        self.assertIsNone(FirstMoment.objects.get().photo)                           # 첫 순간은 사진 없이 남음

    def test_trash_family_own_only(self):
        from django.utils import timezone
        from album.models import Photo
        c, gm = self.family()
        Photo.objects.filter(pk=self.photos[0].pk).update(deleted_at=timezone.now(), deleted_by=gm)
        Photo.objects.filter(pk=self.photos[1].pk).update(deleted_at=timezone.now(), deleted_by=self.me)
        html = c.get(reverse('album:trash')).content.decode()
        self.assertIn(str(self.photos[0].public_id), html)
        self.assertNotIn(str(self.photos[1].public_id), html)                       # 부모가 지운 사진은 안 보임
        f = reverse('album:photo_file', args=[self.photos[1].public_id]) + '?trash=1'
        self.assertEqual(c.get(f).status_code, 404)
        c.post(reverse('album:trash'), {'action': 'delete', 'photo': [str(self.photos[1].public_id)]})
        self.assertTrue(Photo.objects.filter(pk=self.photos[1].pk).exists())

    def test_trash_old_hidden(self):
        from datetime import timedelta
        from django.utils import timezone
        from album.models import Photo
        Photo.objects.filter(pk=self.photos[0].pk).update(deleted_at=timezone.now() - timedelta(days=31), deleted_by=self.me)
        self.assertNotContains(self.client.get(reverse('album:trash')), str(self.photos[0].public_id))

    def test_scenes_folders(self):
        from album.models import PhotoTag
        PhotoTag.objects.create(photo=self.photos[0], kind='place', code='out', name='외출')
        PhotoTag.objects.create(photo=self.photos[0], kind='activity', code='meal', name='식사')
        PhotoTag.objects.create(photo=self.photos[1], kind='place', code='out', name='외출')
        PhotoTag.objects.create(photo=self.photos[2], kind='activity', code='bath', name='목욕')
        url = reverse('album:scenes')
        res = self.client.get(url)                                                   # 처음: 가장 많은 폴더 (외출 2장)
        self.assertEqual((res.context['place'], res.context['act'], res.context['count']), ('out', 'all', 2))
        res = self.client.get(url + '?place=out&act=meal')
        self.assertEqual(res.context['count'], 1)
        self.assertContains(res, reverse('album:photo_file', args=[self.photos[0].public_id]))
        res = self.client.get(url + '?place=all&act=etc')                           # 목욕 → 기타 폴더
        self.assertEqual(res.context['count'], 1)

    def test_scenes_no_tags_shows_all(self):
        res = self.client.get(reverse('album:scenes'))
        self.assertEqual((res.context['place'], res.context['act'], res.context['count']), ('all', 'all', self.COUNT))

    def test_firsts_add_edit_delete(self):
        from album.models import FirstMoment
        url = reverse('album:firsts')
        p = self.photos[0]
        self.assertContains(self.client.get(url), reverse('album:photo_file', args=[p.public_id]))   # 고를 사진
        self.client.post(url, {'action': 'add', 'name': '첫 뒤집기', 'day': self.DAY.isoformat(), 'memo': '야호',
                               'photo': str(p.public_id)})
        fm = FirstMoment.objects.get()
        self.assertEqual((fm.name, fm.day, fm.photo, fm.created_by), ('첫 뒤집기', self.DAY, p, self.me))
        self.assertContains(self.client.get(url), '첫 뒤집기')
        self.client.post(url, {'action': 'edit', 'id': str(fm.public_id), 'name': '첫 웃음', 'day': self.DAY.isoformat()})
        fm.refresh_from_db()
        self.assertEqual(fm.name, '첫 웃음')
        res = self.client.post(url, {'action': 'add', 'name': '', 'day': self.DAY.isoformat()})
        self.assertRedirects(res, url + '#add-first', fetch_redirect_response=False)
        self.client.post(url, {'action': 'add', 'name': '첫 이', 'day': '2026-12-08', 'photo': 'nope'})
        self.assertIsNone(FirstMoment.objects.get(name='첫 이').photo)                 # 이상한 사진 값 → 사진 없이
        self.client.post(url, {'action': 'delete', 'id': str(fm.public_id)})
        self.assertFalse(FirstMoment.objects.filter(pk=fm.pk).exists())
        self.assertTrue(type(p).objects.filter(pk=p.pk).exists())                    # 사진은 그대로

    def test_firsts_family_view_only(self):
        from album.models import FirstMoment, Photo
        FirstMoment.objects.create(child=self.child, photo=self.photos[0], name='첫 옹알이', day=self.DAY, created_by=self.me)
        Photo.objects.filter(pk=self.photos[0].pk).update(visibility='paternal')
        c, _ = self.family()
        res = c.get(reverse('album:firsts'))
        self.assertContains(res, '첫 옹알이')
        self.assertNotContains(res, str(self.photos[0].public_id))                  # 외가는 친가 사진 못 봄 → 사진 없이
        self.assertNotContains(res, 'href="#add-first"')
        self.assertEqual(c.post(reverse('album:firsts'), {'action': 'add', 'name': 'x', 'day': self.DAY.isoformat()}).status_code, 404)



class NewsDbTests(DbPhotos, TestCase):
    """DB 연결 ④ (12/29): 신문 만들기 · 고치기 · 사진 바꾸기 · 보내기 · 가족은 보낸 신문만 · 월별 모아보기"""

    family = ViewDbTests.family

    def make(self, day=None):
        from album.models import Newspaper
        self.client.post(reverse('album:news_make'), {'day': (day or self.DAY).isoformat()})
        return Newspaper.objects.get(child=self.child, day=day or self.DAY)

    def test_make_once_with_best_photo(self):
        paper = self.make()
        self.assertEqual((paper.photo, paper.draft_source, paper.sent_at), (self.photos[0], 'template', None))
        self.assertTrue(paper.headline and paper.body)
        self.make()                                                                   # 두 번 눌러도 1부
        from album.models import Newspaper
        self.assertEqual(Newspaper.objects.count(), 1)
        res = self.client.get(reverse('album:news', args=[paper.public_id]))
        self.assertContains(res, paper.headline)
        self.assertContains(res, reverse('album:photo_file', args=[self.photos[0].public_id]))
        self.assertContains(res, '초안 · 아직 안 보냄')
        self.assertRedirects(self.client.get(reverse('album:news_latest')),
                             reverse('album:news', args=[paper.public_id]), fetch_redirect_response=False)

    def test_make_rules(self):
        self.assertEqual(self.client.post(reverse('album:news_make'), {'day': '2026-12-08'}).status_code, 404)   # 사진 없는 날
        self.assertEqual(self.client.post(reverse('album:news_make'), {'day': 'x'}).status_code, 404)
        c, _ = self.family()
        self.assertEqual(c.post(reverse('album:news_make'), {'day': self.DAY.isoformat()}).status_code, 404)
        self.assertRedirects(self.client.get(reverse('album:news_latest')), reverse('album:home'),
                             fetch_redirect_response=False)                        # 신문이 없으면 홈으로

    def test_save_photo_send(self):
        from album.models import Photo
        paper = self.make()
        url = reverse('album:news', args=[paper.public_id])
        self.client.post(url, {'go': 'save', 'headline': '새 제목', 'body': '첫 문단\r\n\r\n둘째 문단'})
        paper.refresh_from_db()
        self.assertEqual((paper.headline, paper.body), ('새 제목', '첫 문단\n둘째 문단'))
        self.client.post(url, {'go': 'save', 'headline': '', 'body': 'x'})          # 빈 제목은 저장 안 함
        paper.refresh_from_db()
        self.assertEqual(paper.headline, '새 제목')
        Photo.objects.filter(pk=self.photos[1].pk).update(visibility='private')
        self.client.post(url, {'go': 'photo', 'photo': str(self.photos[1].public_id)})   # 나만 보기 사진 → 안 바뀜
        paper.refresh_from_db()
        self.assertEqual(paper.photo, self.photos[0])
        self.client.post(url, {'go': 'photo', 'photo': str(self.photos[2].public_id)})
        paper.refresh_from_db()
        self.assertEqual(paper.photo, self.photos[2])
        self.client.post(url, {'go': 'send'})
        paper.refresh_from_db()
        self.assertIsNotNone(paper.sent_at)

    def test_family_sent_only(self):
        paper = self.make()
        url = reverse('album:news', args=[paper.public_id])
        c, _ = self.family()
        self.assertEqual(c.get(url).status_code, 404)                                # 안 보낸 신문
        self.client.post(url, {'go': 'send'})
        res = c.get(url)
        self.assertContains(res, paper.headline)
        self.assertContains(res, '신문을 보냈어요')
        self.assertNotContains(res, 'name="go" value="save"')
        self.assertEqual(c.post(url, {'go': 'send'}).status_code, 404)              # 가족은 못 고침
        self.assertEqual(c.get(reverse('album:news_month', args=['2026-12'])).status_code, 404)
        other = self.client_class()
        login_member(other, 'other@example.com', '남')
        self.assertEqual(other.get(url).status_code, 404)                            # 다른 집

    def test_family_hidden_photo_not_in_paper(self):
        from album.models import Photo
        paper = self.make()
        self.client.post(reverse('album:news', args=[paper.public_id]), {'go': 'send'})
        Photo.objects.filter(pk=self.photos[0].pk).update(visibility='paternal')    # 신문 뒤에 친가만으로 바꿈
        c, _ = self.family()
        self.assertNotContains(c.get(reverse('album:news', args=[paper.public_id])), str(self.photos[0].public_id))

    def test_month_and_home_card(self):
        from django.utils import timezone
        from album.models import FirstMoment, Photo
        paper = self.make()
        FirstMoment.objects.create(child=self.child, name='첫 뒤집기', day=self.DAY, created_by=self.me)
        res = self.client.get(reverse('album:news_month', args=['2026-12']))
        self.assertContains(res, paper.headline)
        self.assertContains(res, '첫 뒤집기')
        self.assertEqual(self.client.get(reverse('album:news_month', args=['2026-11'])).status_code, 404)
        today = timezone.localdate()                                                 # 홈: 오늘 사진 있음 → 만들기 버튼
        Photo.objects.filter(pk=self.photos[1].pk).update(taken_at=timezone.now())
        home = self.client.get(reverse('album:home'))
        self.assertContains(home, '오늘 신문 만들기')
        today_paper = self.make(today)
        home = self.client.get(reverse('album:home'))
        self.assertNotContains(home, '오늘 신문 만들기')
        self.assertContains(home, reverse('album:news', args=[today_paper.public_id]))



class FamilyDbTests(TestCase):
    """DB 연결 ⑤ (12/29): 초대 코드 → 가족 참여 → 승인 대기 → 승인 · 권한 · 친가/외가 · 내보내기"""

    def setUp(self):
        from django.test import Client
        self.me, self.child = login_member(self.client)
        self.gm = Client()
        self.grandma, kid = login_member(self.gm, 'gm@example.com', '남')
        kid.delete()

    def make_code(self, expires='24h'):
        res = self.client.post(reverse('album:family'), {'make_code': '1', 'expires': expires})
        self.assertRedirects(res, reverse('album:family') + '?new=1', fetch_redirect_response=False)
        page = self.client.get(res['Location'])
        code = re.search(r'HARU-[A-Z0-9]{4}-[A-Z0-9]{2}', page.content.decode()).group(0)
        return code, page

    def join(self, code, relation='외할머니'):
        return self.gm.post(reverse('album:join'), {'go': 'request', 'code': code, 'relation': relation})

    def fm(self):
        from album.models import FamilyMember
        return FamilyMember.objects.get(member=self.grandma)

    def test_code_shown_once_and_hashed(self):
        from album.models import InviteCode
        code, page = self.make_code()
        self.assertEqual(page['Cache-Control'], 'no-store')
        self.assertNotContains(self.client.get(reverse('album:family') + '?new=1'), code)   # 새로고침 → 안 보임
        ic = InviteCode.objects.get()
        self.assertNotEqual(ic.code_hash, code)
        self.assertNotIn(code, ic.code_hash)
        code2, _ = self.make_code('1h')                                              # 새 코드 → 전 코드는 막힘
        self.assertEqual(InviteCode.objects.filter(is_active=True).count(), 1)
        self.assertContains(self.gm.get(reverse('album:join') + '?code=' + code2), '초대했어요')
        self.assertNotContains(self.gm.get(reverse('album:join') + '?code=' + code), '초대했어요')

    def test_join_wait_approve_flow(self):
        code, _ = self.make_code()
        res = self.gm.get(reverse('album:join') + '?code=' + code.lower())          # 소문자도 됨
        self.assertContains(res, f'{self.me.nickname}가 초대했어요')
        self.assertContains(res, '하루네 가족')
        self.assertRedirects(self.join(code), reverse('album:wait'), fetch_redirect_response=False)
        fm = self.fm()
        self.assertEqual((fm.status, fm.side, fm.relation), ('wait', 'maternal', '외할머니'))
        self.assertContains(self.gm.get(reverse('album:wait')), '외가')
        self.assertRedirects(self.gm.get(reverse('album:home')), reverse('album:wait'),
                             fetch_redirect_response=False)                         # 대기 중 → 앨범 대신 대기 화면
        self.assertContains(self.client.get(reverse('album:family')), '외할머니')     # 부모: 승인 기다리는 가족
        self.client.post(reverse('album:family'), {'member': str(fm.public_id), 'decide': 'ok'})
        fm.refresh_from_db()
        self.assertEqual((fm.status, fm.perm_album_view, fm.perm_allergy_view, fm.perm_album_upload),
                         ('ok', True, True, False))
        self.assertIsNotNone(fm.approved_at)
        self.assertRedirects(self.gm.get(reverse('album:wait')),
                             reverse('album:home') + f'?child_id={self.child.pk}', fetch_redirect_response=False)
        self.assertEqual(self.gm.get(reverse('album:home')).status_code, 200)
        fm.refresh_from_db()
        self.assertIsNotNone(fm.last_seen_at)                                        # 마지막 방문

    def test_reject_cancel_and_owner(self):
        code, _ = self.make_code()
        self.join(code)
        self.client.post(reverse('album:family'), {'member': str(self.fm().public_id), 'decide': 'no'})
        self.assertContains(self.gm.get(reverse('album:wait')), '승인 요청 결과')    # 거절 안내 (이유 없음)
        code2, _ = self.make_code()
        self.join(code2, '이모')                                                     # 새 코드 → 다시 대기
        self.assertEqual(self.fm().status, 'wait')
        self.gm.post(reverse('album:wait'), {'go': 'cancel'})                        # 요청 취소 → 줄 지움
        from album.models import FamilyMember
        self.assertFalse(FamilyMember.objects.filter(member=self.grandma).exists())
        res = self.client.post(reverse('album:join'), {'go': 'request', 'code': code2, 'relation': '이모'})
        self.assertContains(res, '코드를 다시 확인해 주세요')                         # 부모 본인은 못 들어감

    def test_perm_side_out_fetch(self):
        code, _ = self.make_code()
        self.join(code)
        fm = self.fm()
        url = reverse('album:family')
        self.client.post(url, {'member': str(fm.public_id), 'decide': 'ok'})
        h = {'HTTP_X_REQUESTED_WITH': 'fetch'}
        r = self.client.post(url, {'member': str(fm.public_id), 'perm': 'perm_album_upload', 'value': '1'}, **h)
        self.assertEqual(r.json(), {'ok': True, 'on': True})
        r = self.client.post(url, {'member': str(fm.public_id), 'perm': 'status', 'value': '1'}, **h)   # 아무 칸이나 못 바꿈
        self.assertEqual(r.status_code, 400)
        self.client.post(url, {'member': str(fm.public_id), 'side': 'paternal'}, **h)
        fm.refresh_from_db()
        self.assertEqual((fm.perm_album_upload, fm.side, fm.status), (True, 'paternal', 'ok'))
        self.assertEqual(self.client.post(url, {'member': str(uuid.uuid4()), 'side': 'other'}, **h).status_code, 404)
        self.client.post(url, {'out': str(fm.public_id)})
        fm.refresh_from_db()
        self.assertEqual(fm.status, 'out')
        self.assertRedirects(self.gm.get(reverse('album:home')), reverse('allergy:dev_login'),
                             fetch_redirect_response=False)                         # 아이도 가족도 없음 → 아이 등록(혼자 판: 시연)

    def test_family_cannot_manage(self):
        code, _ = self.make_code()
        self.join(code)
        self.client.post(reverse('album:family'), {'member': str(self.fm().public_id), 'decide': 'ok'})
        self.assertEqual(self.gm.get(reverse('album:family')).status_code, 404)
        self.assertEqual(self.gm.post(reverse('album:family'), {'make_code': '1'}).status_code, 404)

    def test_wrong_code_lock(self):
        for i in range(5):
            res = self.gm.get(reverse('album:join'), {'code': f'HARU-XXXX-X{i}', 'typed': '1'})
        self.assertContains(res, '10분 동안 입력할 수 없어요')
        code, _ = self.make_code()
        res = self.gm.get(reverse('album:join'), {'code': code, 'typed': '1'})
        self.assertNotContains(res, '확인된 코드예요')                                # 잠긴 동안은 맞는 코드도 안 봄
        self.assertNotContains(res, '하루네 가족')


    def test_post_counts_wrong_code(self):
        """승인 요청(POST)으로도 틀린 코드는 횟수에 셈 · 잠기면 맞는 코드도 안 받음 (reviewer 12/30)"""
        for i in range(5):
            res = self.gm.post(reverse('album:join'), {'go': 'request', 'code': f'HARU-XXXX-X{i}', 'relation': '이모'})
        self.assertContains(res, '10분 동안 입력할 수 없어요')
        code, _ = self.make_code()
        self.join(code)
        from album.models import FamilyMember
        self.assertFalse(FamilyMember.objects.filter(member=self.grandma).exists())

    def test_album_view_off_shows_notice(self):
        code, _ = self.make_code()
        self.join(code)
        fm = self.fm()
        self.client.post(reverse('album:family'), {'member': str(fm.public_id), 'decide': 'ok'})
        self.client.post(reverse('album:family'), {'member': str(fm.public_id), 'perm': 'perm_album_view', 'value': '0'},
                         HTTP_X_REQUESTED_WITH='fetch')
        self.assertContains(self.gm.get(reverse('album:wait')), '앨범 보기가 꺼져 있어요')
        self.assertRedirects(self.gm.get(reverse('album:home')), reverse('album:wait'), fetch_redirect_response=False)


class PrivateMediaTests(TestCase):
    """/media/ 아래 아기 사진 · 알레르기 사진 폴더는 돌려 쓴 주소로도 안 열림 (reviewer 12/30)"""

    def test_bypass_paths_404(self):
        import shutil
        import tempfile
        from django.http import Http404
        from django.test import RequestFactory
        from mompa.urls import media_file
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        for folder in ('photo', 'allergy', 'etc'):
            os.makedirs(os.path.join(media, folder))
            with open(os.path.join(media, folder, 'a.jpg'), 'wb') as f:
                f.write(b'x')
        rf = RequestFactory()
        with override_settings(MEDIA_ROOT=media):
            for path in ('photo/a.jpg', '/photo/a.jpg', './photo/a.jpg', 'x/../photo/a.jpg', 'PHOTO/a.jpg',
                         'Allergy/a.jpg', 'photo\\a.jpg', 'photo'):
                with self.subTest(path=path), self.assertRaises(Http404):
                    media_file(rf.get('/media/' + path), path)
            self.assertEqual(media_file(rf.get('/media/etc/a.jpg'), 'etc/a.jpg').status_code, 200)   # 다른 파일은 그대로
