# render: 템플릿(html)에 데이터를 채워서 완성된 화면으로 돌려주는 함수
from django.shortcuts import render, redirect
from django.conf import settings   # ALBUM_REASON_GPT (베스트 컷 이유 GPT 켜기 · 기본 꺼짐)
from django.urls import reverse   # 이름으로 주소 만들기 (초대 링크)
from django.http import Http404, FileResponse   # 없는 페이지(404) 알리기 · 파일 내려주기 (A04 저장)
from django.core.exceptions import ValidationError   # UUID 모양이 아닌 값
from django.db import transaction

import calendar             # 달력 칸 만들기 (파이썬 기본 모듈)
from datetime import date, timedelta   # 날짜 계산 · 하루씩 더하기
from urllib.parse import urlencode     # 돌아올 주소(next) 만들기

from .news_draft import make_draft    # A06 신문 AI 초안 (외부 AI → 실패하면 문장 틀)
from .ml import moments as M          # 베스트 컷 '보고 싶은 순간' 목록 (가벼운 파일 · opencv 안 불러옴)


# ─────────────────────────────────────────────
# 이 파일 읽는 법 (12/21 · 화면용 views → 모델 연결은 직접 씀)
# - EXAMPLE_… 로 시작하는 값   = 화면 확인용 예시 데이터 → 모델 연결 후 지우고 DB 조회로 바꿈
# - request.session[...] 저장  = 모델 전 임시 저장 (브라우저 쿠키에만) → DB 저장으로 바꿈
# - 'is_parent': True 같은 고정값 = 로그인 · 가족 권한이 붙으면 실제 값으로 바꿈
# - 함수마다 위 '✍ 직접 쓸 부분' = 모델 연결 때 할 일 (순서대로) + 예시 코드
#
# 모든 화면 공통으로 먼저 만들 함수 4개 (예: album/permissions.py · 다른 팀 화면에서도 import)
#   me = current_member(request)  → 로그인한 회원 (12/24 이소윤 님 방식 · 모든 ✍ 의 me 는 이것)
#       로그인 때 request.session['session_id'] = str(member.member_id) 를 넣어 둠 (member/views.py login)
#       mid = request.session.get('session_id') → Member.objects.filter(pk=mid, is_active=True).first() · 없으면 None
#       None 이면 redirect('member:login') (이소윤 님 child/views.py _get_active_member_id 와 같은 방식)
#       ※ Member 는 Django 로그인 사용자가 아님 → request.user 쓰지 않기
#   get_child(request)            → 지금 고른 아이 (이소윤님 child 앱 · 아이가 여럿이면 세션에 고른 아이 id)
#   is_parent(me, child)          → 부모인지: FamilyGroup.objects.filter(child=child, owner=me).exists()
#   visible_photos(me, child)     → 볼 수 있는 사진만 (지운 사진 · 검사 중 사진 · 공개 범위 거름)
#       qs = Photo.objects.filter(child=child, deleted_at=None)
#       부모면 qs 전부 · 가족이면 qs.filter(review_status='pass', visibility__in=['family', 내 side])
#       + 가족은 FamilyMember(status='ok', perm_album_view=True) 일 때만
# 날짜: 촬영일(taken_at)이 없으면 업로드일 → Coalesce('taken_at', 'uploaded_at')
# ─────────────────────────────────────────────

# ─────────────────────────────────────────────
# 팀 공통 base.html(home/base.html) 계약 값
# - show_sidebar: 오른쪽 아이 프로필 · 오늘의 육아 요약 / is_logged_in · has_child: 헤더 · 오른쪽 상태
# - 지금은 시연값 → 인증이 붙으면 서버에서 실제 로그인 · 아이 접근 권한으로 바꿈
# ─────────────────────────────────────────────
BASE_CONTEXT = {'show_sidebar': True, 'is_logged_in': True, 'has_child': True}


def render_page(request, template, context, **base):
    """공통 base 값 + 화면 값으로 render (base 로 화면마다 바꿀 수 있음: show_sidebar=False 등)"""
    return render(request, template, {**BASE_CONTEXT, **base, **context})


# ─────────────────────────────────────────────
# DB 연결 ② 공통 (12/29) — 홈 · 달력 · 날짜별 · 상세가 같이 씀
# - 사진은 access.visible_photos(acc) 로만 꺼냄 (부모 = 전부 · 가족 = 통과 + 공개 범위)
# - 날짜 = 찍은 날(없으면 올린 날) · DB 시간은 UTC 라 한국 날짜로 바꿔서 셈
# - 화면에 넘기는 사진 한 장 모양 (예시 데이터와 같은 키 → 템플릿은 그대로)
#   public_id · no(그날 몇 번째 · 주소 ?p= 에 씀, DB 번호 아님) · time · place/activity(+_name)
#   uploader · is_mine · is_best · is_ai_best · image_url · thumb_url
# ─────────────────────────────────────────────
SCENE_NAMES = {'home': '집', 'out': '외출', 'meal': '식사', 'play': '놀이', 'sleep': '잠', 'etc': '기타', 'bath': '목욕'}
PLACE_WORDS = {'home': '집에서', 'out': '밖에서'}


def local_day(photo):
    from django.utils import timezone
    return timezone.localtime(photo.shown_date()).date()


def photos_by_day(acc, start=None, end=None):
    """볼 수 있는 사진 → {날짜: [사진, …(시간순)]} · start ~ end 날짜만 (없으면 전부)"""
    from .access import visible_photos
    days = {}
    qs = (visible_photos(acc).select_related('uploader', 'photo_group').prefetch_related('tags'))
    for p in sorted(qs, key=lambda x: (x.shown_date(), x.photo_id)):
        d = local_day(p)
        if (start and d < start) or (end and d > end):
            continue
        days.setdefault(d, []).append(p)
    return days


def photo_row(p, acc, no):
    """Photo → 화면 한 장 (위 키 모양)"""
    from django.utils import timezone
    tags = {t.kind: t for t in p.tags.all()}
    place, act = tags.get('place'), tags.get('activity')
    pg = p.photo_group
    is_best = bool(pg and pg.best_photo_id == p.photo_id)
    url = reverse('album:photo_file', args=[p.public_id])
    return {
        'public_id': p.public_id, 'no': no,
        'time': timezone.localtime(p.shown_date()).strftime('%H:%M'),
        'place': place.code if place else '', 'place_name': SCENE_NAMES.get(place.code, '미분류') if place else '미분류',
        'activity': act.code if act else '', 'activity_name': SCENE_NAMES.get(act.code, '미분류') if act else '미분류',
        'uploader': p.uploader.nickname if p.uploader else '알 수 없음',
        'is_mine': p.uploader_id == acc.me.member_id,
        'is_best': is_best, 'is_ai_best': is_best and not pg.is_user_pick,
        'image_url': url, 'thumb_url': url + '?size=thumb',
        'review_status': p.review_status, 'visibility': p.visibility, 'group_id': p.photo_group_id,
    }


def day_rows(acc, photos):
    """그날 사진 목록 → 화면 줄 · 대표가 안 보이면(가족이 못 보는 사진 · 아직 안 묶음) 첫 사진을 대표로 보여 줌"""
    rows = [photo_row(p, acc, i) for i, p in enumerate(photos, start=1)]
    if rows and not any(r['is_best'] for r in rows):
        rows[0]['is_best'] = True
    return rows


def day_best(rows):
    """그날 대표 한 장 (사진이 가장 많은 묶음의 대표)"""
    if not rows:
        return None, []
    groups = {}
    for r in rows:
        groups.setdefault(r['group_id'], []).append(r)
    group = max(groups.values(), key=len)
    best = next((r for r in group if r['is_best']), None) or next((r for r in rows if r['is_best']), group[0])
    return best, group


# ─────────────────────────────────────────────
# A01 앨범 홈  (주소: /album/)
#
# 화면이 뜨는 순서
#   1) 브라우저가 /album/ 요청
#   2) mompa/urls.py 가 'album/' 을 보고 album/urls.py 로 넘김
#   3) album/urls.py 가 '' (나머지 주소 없음) 을 보고 이 함수를 부름
#   4) 이 함수가 context(데이터)를 템플릿에 넘겨서 화면 완성
#
# 지금은 모델이 없어서 예시 데이터로 화면 모양만 확인
# (Photo · PhotoGroup 모델을 만든 뒤 DB에서 꺼내 오도록 바꿈)
# ─────────────────────────────────────────────
# DB 연결 ② (12/29): 오늘 사진 · 베스트 컷 바꾸기(부모만) · 숫자 · 이번 달 필름 (신문 카드는 ④ 에서)
def album_home(request):     # request: 브라우저가 보낸 요청 정보 (로그인한 사람 등)
    from django.utils import timezone
    from . import photo_jobs
    from .access import album_access
    from .models import FamilyMember, FirstMoment, Photo, PhotoGroup

    acc, go = album_access(request)
    if go:
        return go
    today = timezone.localdate()
    month = photos_by_day(acc, start=today.replace(day=1), end=today)
    rows = day_rows(acc, month.get(today, []))
    best, group = day_best(rows)

    # ② 다른 컷으로 바꾸기 (부모만 · 같은 묶음 사진만 · 'reset' = AI 가 다시 고르기)
    if request.method == 'POST':
        if acc.is_parent and best and best['group_id']:
            pg = PhotoGroup.objects.get(pk=best['group_id'])
            if request.POST.get('action') == 'reset':
                pg.is_user_pick = False
                pg.save(update_fields=['is_user_pick'])
                photo_jobs.enqueue(photo_jobs.regroup_day, acc.child, today)      # 뒤에서 다시 고름
            else:
                chosen = next((r for r in group if str(r['public_id']) == request.POST.get('photo')), None)
                if chosen:
                    pg.best_photo = Photo.objects.get(public_id=chosen['public_id'])
                    pg.is_user_pick, pg.best_reason = True, ''
                    pg.save(update_fields=['best_photo', 'is_user_pick', 'best_reason'])
        return redirect('album:home')

    first = FirstMoment.objects.filter(child=acc.child, day=today).first()
    paper = news_papers(acc).filter(day=today).select_related('photo').first()   # ⑤ 오늘의 신문 (가족은 보낸 신문만)
    news_card = None
    if paper:
        view = paper_view(paper, acc)
        news_card = {
            'public_id': paper.public_id, 'extra': view['first'],
            'paper_name': f'{acc.child.name}일보', 'date': f'{today:%Y.%m.%d} {WEEKDAYS[today.weekday()]}',
            'issue_no': (today - acc.child.birth_date).days, 'headline': paper.headline,
            'lead': view['body'][0] if view['body'] else '', 'sent': bool(paper.sent_at),
            'thumb_url': view['photo_url'] + '?size=thumb' if view['photo_url'] else '',
        }
    can_make_news = acc.is_parent and paper is None and bool(rows)      # 오늘 사진이 있으면 '오늘 신문 만들기'
    flagged = Photo.objects.filter(child=acc.child, review_status='flagged', deleted_at=None).count() if acc.is_parent else 0

    film_days = sorted(month)[-6:]               # 최근 6일 (날짜순)
    month_total = sum(len(v) for v in month.values())
    context = {
        # ①② 오늘의 베스트 컷 (없으면 None → '오늘 사진을 올려 보세요')
        'best': {'date': f'{today:%m.%d}', 'place': PLACE_WORDS.get(best['place'], ''), 'time': best['time'],
                 'activity_name': best['activity_name'], 'group_size': len(group), 'image_url': best['image_url'],
                 'is_user_pick': not best['is_ai_best'] and bool(best['group_id'])} if best else None,
        'best_group': group,
        'is_parent': acc.is_parent,
        'first_moment': {'name': first.name, 'date': f'{today:%m.%d}'} if first else None,   # ③ 첫 순간 도장
        'stats': {'photos': len(rows),
                  'firsts': FirstMoment.objects.filter(child=acc.child, day=today).count(),
                  'family': FamilyMember.objects.filter(group__child=acc.child, status='ok').count()},
        'news': news_card,
        'can_make_news': can_make_news,
        'today_iso': today.isoformat(),
        'cleanup': {'total': flagged, 'scene': 0, 'check': flagged},   # ⑥ 장면 고르기는 ③ 에서
        'month': today.month,
        'month_total': month_total,
        'month_days': len(month),
        'film': [{'date': f'{d:%m.%d}', 'iso': d.isoformat(),
                  'image_url': (day_best(day_rows(acc, month[d]))[0] or {}).get('thumb_url')} for d in film_days],
        'film_more': max(0, len(month) - len(film_days)),     # 필름에 안 보인 나머지 날 수
        'tabs': [
            {'name': '달력', 'desc': '개월별로 보기', 'icon': 'calendar', 'color': 'blue', 'url': 'album:calendar'},
            {'name': '장면별', 'desc': '장소 · 활동', 'icon': 'scene', 'color': 'green', 'url': 'album:scenes'},
            {'name': '첫 순간', 'desc': '모아 보기', 'icon': 'first', 'color': 'pink', 'url': 'album:firsts'},
            {'name': '가족 공유', 'desc': '초대 · 권한', 'icon': 'family', 'color': 'purple', 'url': 'album:family'},
            {'name': '휴지통', 'desc': '30일 보관', 'icon': 'trash', 'color': 'peach', 'url': 'album:trash'},
        ],
    }
    return render_page(request, 'album/album_home.html', context)


# ─────────────────────────────────────────────
# A02 사진 담기  (주소: /album/upload/) — DB 연결 ① (12/29)
# - 부모 또는 올리기 권한(perm_album_upload)이 있는 승인 가족만 · 아니면 404
# - 브라우저 JS 가 사진을 한 장씩 POST (fetch) → JSON {state: done | dup | fail, msg}
#   진행 막대가 실제로 움직이고, 실패한 사진만 다시 올림 · JS 가 꺼져 있으면 여러 장 한 번에 (form)
# - 저장: GPS · 기기 정보 지운 사본 + 512px 사본 · 찍은 날(EXIF) · 같은 사진은 '이미 있는 사진이에요'
#   → 뒤에서 검사 · 하루 묶기 (album/photo_jobs.py) · AI 패키지가 없으면 '검사 중' 그대로 (부모만 보임)
# ─────────────────────────────────────────────
def photo_upload(request):
    from django.http import JsonResponse
    from django.utils import timezone
    from . import photo_jobs
    from .access import album_access, family_group

    acc, go = album_access(request)
    if go:
        return go
    if not acc.can_upload:
        raise Http404
    group = family_group(acc.child)

    if request.method == 'POST':
        visibility = request.POST.get('visibility', 'family')
        files = request.FILES.getlist('image') or request.FILES.getlist('images')
        rows = [photo_jobs.save_upload(acc, f, visibility)[:2] for f in files[:photo_jobs.UPLOAD_MAX_COUNT]]
        if request.headers.get('x-requested-with') == 'fetch':           # 화면 JS (한 장씩)
            state, msg = rows[0] if rows else ('fail', '사진을 골라 주세요')
            return JsonResponse({'state': state, 'msg': msg})
        done = sum(1 for st, _ in rows if st == 'done')                    # JS 가 꺼진 브라우저 (여러 장 한 번에)
        request.session['album_upload_msg'] = f'{done}장 올렸어요' + (
            f' · {len(rows) - done}장은 올리지 못했어요' if len(rows) > done else '')
        return redirect('album:upload')

    context = {
        'need_consent': acc.is_parent and getattr(settings, 'ALBUM_REASON_GPT', False)
                        and group.ai_photo_consent_at is None,           # 한 번도 안 고른 부모만 (거절도 다시 안 물음)
        'is_parent': acc.is_parent,          # 부모만 공개 범위 칩 (가족은 자기 쪽으로 자동)
        'sides': SIDES,
        'done_day': timezone.localdate().isoformat(),
        'max_mb': photo_jobs.UPLOAD_MAX_MB,
        'max_count': photo_jobs.UPLOAD_MAX_COUNT,
        'upload_msg': request.session.pop('album_upload_msg', ''),
    }
    return render_page(request, 'album/photo_upload.html', context)


# ─────────────────────────────────────────────
# A02 베스트 컷 이유 AI 동의 (주소: /album/upload/consent/ · POST 만) — DB 연결 ① (12/29)
# '좋아요' / '괜찮아요' → FamilyGroup 에 저장 (거절도 '물어봤음' 기록) → 사진 담기로 · 부모만
# 사진 묶을 때 reason.best_reason(..., consent=group.ai_photo_consent) (album/photo_jobs.regroup_day)
# ─────────────────────────────────────────────
def photo_consent(request):
    from django.utils import timezone
    from .access import album_access, family_group, parent_required

    acc, go = album_access(request)
    if go:
        return go
    parent_required(acc)
    choice = request.POST.get('consent') if request.method == 'POST' else None
    if choice in ('yes', 'no'):
        group = family_group(acc.child)
        group.ai_photo_consent = (choice == 'yes')
        group.ai_photo_consent_at = timezone.now()
        group.save(update_fields=['ai_photo_consent', 'ai_photo_consent_at'])
    return redirect('album:upload')


# ─────────────────────────────────────────────
# 사진 파일 (주소: /album/photo/<UUID>/file/ · 512px 는 ?size=thumb) — DB 연결 ① (12/29)
# /media/photo/ 주소는 막아 둠 (mompa/urls.py) → 볼 수 있는 사람만 여기로 (부모 · 공개된 사진의 승인 가족)
# ─────────────────────────────────────────────
def photo_file(request, public_id):
    from .access import photo_for
    photo = trash_photo_for(request, public_id) if request.GET.get('trash') else photo_for(request, public_id)[0]
    field = photo.thumbnail if request.GET.get('size') == 'thumb' and photo.thumbnail else photo.image
    try:
        res = FileResponse(field.open('rb'), content_type='image/jpeg')
    except (FileNotFoundError, ValueError):
        raise Http404
    res['Cache-Control'] = 'private, max-age=3600'      # 이 브라우저에만 (가족끼리 함께 쓰는 캐시에 안 남김)
    res['X-Content-Type-Options'] = 'nosniff'
    return res


def trash_photo_for(request, public_id):
    """휴지통 사진 파일 · 부모(내 아이 사진) 또는 내가 지운 사진(아직 승인된 가족)만 · 아니면 404"""
    from .access import current_member, family_memberships
    from .models import Photo
    me = current_member(request)
    try:
        photo = Photo.objects.select_related('child').filter(public_id=public_id, deleted_at__isnull=False).first()
    except ValidationError:
        photo = None
    if me is None or photo is None:
        raise Http404
    if photo.child.member_id == me.member_id:
        return photo
    if photo.deleted_by_id == me.member_id and any(f.group.child_id == photo.child_id for f in family_memberships(me)):
        return photo
    raise Http404


# ─────────────────────────────────────────────
# A08 확인이 필요한 사진  (주소: /album/review/)
# 부모만 볼 수 있음 (권한 검사는 모델 연결 후 추가)
# 지금은 예시 데이터로 화면 모양만 확인
# ─────────────────────────────────────────────

# 멈춘 이유: DB(review_reason)에는 짧은 코드, 화면에는 쉬운 말
REVIEW_REASONS = {
    'no_face': ('아이가 보이지 않아요',
                '사진에서 아이 얼굴을 찾지 못했어요. 풍경이나 물건 사진이면 그대로 공유해도 괜찮아요.'),
    'exposure': ('목욕 사진일 수 있어요',      # 12/24: 목욕 장면이면 모두 여기로 (album/ml/review.py) · 부드러운 말로
                 '목욕이나 기저귀 사진일 수 있어요. 가족에게 공유할지, 나만 볼지 골라 주세요.'),
    'blurry': ('사진이 너무 흐려요',
               '흔들린 사진 같아요. 비슷한 사진이 더 있다면 지워도 좋아요.'),
}


# DB 연결 ③ (12/29): 부모만 (가족 404) · 확인 필요(flagged) 사진 · 세 가지 선택 · '나중에'는 세션에 (모델 칸 없음)
REVIEW_LATER_KEY = 'album_review_later'      # '나중에' 누른 사진 public_id → 목록 맨 뒤로


def photo_review(request):
    from django.utils import timezone
    from .access import album_access, parent_required
    from .models import Photo
    from .photo_jobs import enqueue, regroup_day
    acc, go = album_access(request)
    if go:
        return go
    parent_required(acc)
    later = request.session.get(REVIEW_LATER_KEY, [])
    qs = (Photo.objects.filter(child=acc.child, review_status='flagged', deleted_at=None)
          .select_related('uploader').order_by('-uploaded_at'))
    photos = sorted(qs, key=lambda x: str(x.public_id) in later)          # 나중에 = 뒤로 (그 안은 최근 올린 것부터)

    if request.method == 'POST':
        pid, choice = request.POST.get('photo', ''), request.POST.get('choice')
        photo = next((x for x in photos if str(x.public_id) == pid), None)
        if photo is not None:
            if request.POST.get('later'):
                request.session[REVIEW_LATER_KEY] = [i for i in later if i != pid] + [pid]
            elif choice == 'share':                                       # 가족과 공유 (나만 보기였으면 가족 모두로)
                photo.review_status = 'pass'
                if photo.visibility == 'private':
                    photo.visibility = 'family'
                photo.save(update_fields=['review_status', 'visibility'])
            elif choice == 'private':
                photo.review_status, photo.visibility = 'pass', 'private'
                photo.save(update_fields=['review_status', 'visibility'])
            elif choice == 'delete':                                      # 휴지통 30일
                photo.deleted_at, photo.deleted_by = timezone.now(), acc.me
                photo.save(update_fields=['deleted_at', 'deleted_by'])
                regroup_after_trash(acc.child, local_day(photo))
            if choice in ('share', 'private', 'delete') and not request.POST.get('later'):
                request.session[REVIEW_LATER_KEY] = [i for i in later if i != pid]
                if choice != 'delete':
                    enqueue(regroup_day, acc.child, local_day(photo))     # 통과 사진도 그날 묶음에 넣기
        return redirect('album:review')

    items = []
    for x in photos:
        title, text = REVIEW_REASONS.get(x.review_reason, ('한 번 확인해 주세요', '자동 검사에서 멈춘 사진이에요. 공유할지 골라 주세요.'))
        url = reverse('album:photo_file', args=[x.public_id])
        items.append({
            'public_id': x.public_id, 'reason': x.review_reason, 'reason_title': title, 'reason_text': text,
            'date': timezone.localtime(x.shown_date()).strftime('%m.%d %H:%M'),
            'uploader': x.uploader.nickname if x.uploader else '알 수 없음',
            'later': str(x.public_id) in later, 'image_url': url, 'thumb_url': url + '?size=thumb',
        })
    try:
        current_no = int(request.GET.get('n', 1))
    except ValueError:
        current_no = 1
    if not 1 <= current_no <= len(items):
        current_no = 1
    context = {
        'items': items,
        'current_no': current_no,
        'current': items[current_no - 1] if items else None,
    }
    return render_page(request, 'album/photo_review.html', context)


# ─────────────────────────────────────────────
# A03 앨범 달력  (주소: /album/calendar/?ym=2026-12)
# - 달력 칸은 파이썬 기본 모듈 calendar 로 만듦 (라이브러리 필요 없음)
# - 개월 라벨은 아이 생년월일 기준
# 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: 내 아이 사진만 → child__member=me,
#  날짜별 장수는 TruncDate + Count 로 한 번에 가져옴)
# ─────────────────────────────────────────────
def months_between(birth, day):
    """생후 몇 개월인지 (생일 날짜가 안 지났으면 1 빼기)"""
    months = (day.year - birth.year) * 12 + (day.month - birth.month)
    if day.day < birth.day:
        months -= 1
    return max(months, 0)


def month_span(birth, today, y, m):
    """그 달에서 실제로 센 기간: 태어난 날 이후 ~ 오늘까지로 자름"""
    last_day = calendar.monthrange(y, m)[1]
    start = max(date(y, m, 1), birth)
    end = min(date(y, m, last_day), today)
    return start, max(start, end)


def age_range(birth, today, y, m):
    """그 달 동안의 생후 개월 (처음, 끝)  예: (3, 4)"""
    start, end = month_span(birth, today, y, m)
    return months_between(birth, start), months_between(birth, end)


def next_month(y, m):
    """다음 달 (12월 다음은 다음 해 1월)"""
    return (y + 1, 1) if m == 12 else (y, m + 1)


# DB 연결 ② (12/29): 생년월일 = 아이 · 날짜별 장수 · 대표 사진 · 첫 순간 = DB
def album_calendar(request):
    """
    주 단위로 이어지는 달력: 위아래로 넘기면 11월 → 12월 → 1월이 이어서 보임
    - 서버: 태어난 달 ~ 다음 달까지 '주' 목록 + 달마다 요약 데이터를 한 번에 넘김
    - 화면(JS): 지금 보이는 주의 달을 찾아서 위쪽 달 · 요약을 바꿔 끼움
    """
    from django.utils import timezone
    from .access import album_access
    from .models import FirstMoment

    acc, go = album_access(request)
    if go:
        return go
    today = timezone.localdate()
    birth = acc.child.birth_date
    by_day = photos_by_day(acc)
    counts, thumbs = {}, {}
    for d, ps in by_day.items():
        counts.setdefault((d.year, d.month), {})[d.day] = len(ps)
        thumbs[d] = (day_best(day_rows(acc, ps))[0] or {}).get('thumb_url')
    firsts_db = {}
    for f in FirstMoment.objects.filter(child=acc.child).order_by('day', 'created_at'):
        firsts_db.setdefault((f.day.year, f.day.month, f.day.day), f.name)

    # 보여줄 달 목록: 태어난 달 ~ 다음 달 (다음 달은 미래라 연하게)
    month_list = []
    y, m = birth.year, birth.month
    last = next_month(today.year, today.month)
    while (y, m) <= last:
        month_list.append((y, m))
        y, m = next_month(y, m)

    # 처음 보여줄 달: 주소의 ?ym=2026-11 (없거나 범위 밖이면 이번 달)
    try:
        y, m = map(int, request.GET.get('ym', '').split('-'))
    except ValueError:
        y, m = today.year, today.month
    if (y, m) not in month_list:
        y, m = today.year, today.month
    start_ym = f'{y}-{m:02d}'

    # ③ 주 목록: 첫 달 1일이 있는 주의 일요일부터 7일씩
    def sunday_of(d):
        return d - timedelta(days=(d.weekday() + 1) % 7)   # 그 주 일요일

    day = sunday_of(date(month_list[0][0], month_list[0][1], 1))
    # 끝: 마지막 달 첫 주부터 6주 (마지막 달도 맨 위로 올릴 수 있게)
    last_y, last_m = month_list[-1]
    last_day = sunday_of(date(last_y, last_m, 1)) + timedelta(days=6 * 7 - 1)

    weeks = []
    while day <= last_day:
        cells = []
        for _ in range(7):
            ym = f'{day.year}-{day.month:02d}'
            cells.append({
                'ym': ym,
                'iso': day.isoformat(),          # 날짜별 보기 주소용 (2026-12-07)
                'month': day.month,
                'day': day.day,
                'count': counts.get((day.year, day.month), {}).get(day.day, 0),
                'thumb_url': thumbs.get(day),                                 # 그날 대표 사진 (512px)
                'first': firsts_db.get((day.year, day.month, day.day)),       # ④ 첫 순간 도장
                'is_today': day == today,                                     # ⑤ 오늘 동그라미
                'is_off': day > today or day < birth,                         # 미래 · 태어나기 전
            })
            day += timedelta(days=1)
        # 이 주가 어느 달인지: 목요일 칸 기준 (주 가운데)
        weeks.append({'ym': cells[4]['ym'], 'cells': cells})

    # ① ⑥ 달마다 머리 · 요약 데이터 (JS가 보이는 달에 맞춰 바꿔 끼움)
    months = {}
    for i, (my, mm) in enumerate(month_list):
        start, end = month_span(birth, today, my, mm)
        age_from, age_to = age_range(birth, today, my, mm)
        photos = counts.get((my, mm), {})
        firsts = [{'date': f'{fm}.{fd:02d}', 'name': name}
                  for (fy, fm, fd), name in sorted(firsts_db.items()) if (fy, fm) == (my, mm)]
        months[f'{my}-{mm:02d}'] = {
            'year': my,
            'month': mm,
            'is_future': date(my, mm, 1) > today,
            'age': f'{age_from}~{age_to}' if age_to != age_from else f'{age_from}',
            'days': f'{(start - birth).days + 1}~{(end - birth).days + 1}',   # 생후 일수 (태어난 날 = 1일)
            'photos': sum(photos.values()),
            'photo_days': len(photos),
            'firsts': firsts,
            'prev': f'{month_list[i - 1][0]}-{month_list[i - 1][1]:02d}' if i > 0 else None,
            'next': f'{month_list[i + 1][0]}-{month_list[i + 1][1]:02d}' if i < len(month_list) - 1 else None,
        }

    context = {
        'weekdays': ['일', '월', '화', '수', '목', '금', '토'],
        'weeks': weeks,
        'months': months,                 # JS용 (json_script 로 넘김)
        'start_ym': start_ym,
        'm': months[start_ym],            # 처음 화면에 찍어 둘 달 (JS 없이도 보이게)
    }
    return render_page(request, 'album/album_calendar.html', context)


# ─────────────────────────────────────────────
# A03-1 날짜별 보기  (주소: /album/day/2026-12-07/)
# ① 날짜 · 생후 일수 (‹ › 는 사진 있는 이전 · 다음 날)  ② 하루 메모 (부모만 씀)
# ③ 확인 필요 메모  ④ 장소 · 활동 분류 칩  ⑤ 그날 베스트 컷
# ⑥ 그날 사진 전체 (시간순, 가족이 올린 사진엔 이름)  ⑦ 사진 정보 · 태그 고치기
# 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: get_object_or_404 대신 내 아이 사진만 → child__member=me)
# ─────────────────────────────────────────────

# 태그 종류 (DB에는 코드, 화면에는 이름)
PLACES = {'home': '집', 'out': '외출'}
ACTIVITIES = {'meal': '식사', 'play': '놀이', 'sleep': '잠', 'etc': '기타'}

# 휴지통 (A12 · DB 연결 ③) — 화면 알림 한 줄 · 보관 일수
TRASH_MSG_KEY = 'album_trash_msg'    # 알림 한 줄 (예) '3장 되살렸어요' · 한 번 보여 주고 지움
TRASH_KEEP_DAYS = 30                 # 보관 일수 (12/22 한 달로 · 예: 12/1 에 지우면 12/31 에 완전히 지워짐) · purge_trash 명령도 이 값을 씀


# DB 연결 ② (12/29): 그날 사진 · 이전/다음 날 · 하루 메모(부모만 씀) · 태그 고치기(부모만) · 여러 장 공개 범위 / 휴지통
def album_day(request, day):
    from django.utils import timezone
    from .access import album_access
    from .models import DayMemo, Photo, PhotoTag

    acc, go = album_access(request)
    if go:
        return go
    try:
        day = date.fromisoformat(day)
    except ValueError:
        raise Http404('날짜가 올바르지 않아요')
    by_day = photos_by_day(acc)
    objs = by_day.get(day, [])
    if not objs:
        if request.method == 'POST':
            return redirect('album:calendar')
        raise Http404('이 날은 사진이 없어요')   # 사진 없는 날은 달력에서 누를 수 없음
    back = reverse('album:day', args=[day.isoformat()])

    if request.method == 'POST':
        if not acc.is_parent:                     # 메모 · 태그 · 공개 범위 · 휴지통은 부모만 (가족은 보기만)
            raise Http404
        mine = {str(p.public_id): p for p in objs}
        if 'memo' in request.POST:               # ② 하루 메모 (빈 칸이면 지우기)
            text = request.POST['memo'].strip()[:100]
            if text:
                DayMemo.objects.update_or_create(child=acc.child, day=day, defaults={'text': text, 'written_by': acc.me})
            else:
                DayMemo.objects.filter(child=acc.child, day=day).delete()
            return redirect(back)
        picked = [mine[k] for k in dict.fromkeys(request.POST.getlist('photos')) if k in mine]   # 그날 사진만 (틀린 값은 무시)
        if request.POST.get('trash') == '1' and picked:          # ⑥ 휴지통으로 (30일 보관)
            Photo.objects.filter(pk__in=[p.pk for p in picked]).update(deleted_at=timezone.now(), deleted_by=acc.me)
            request.session[TRASH_MSG_KEY] = f'{len(picked)}장을 휴지통으로 보냈어요. {TRASH_KEEP_DAYS}일 안에는 되살릴 수 있어요.'
            regroup_after_trash(acc.child, day)
            return redirect('album:trash')
        if request.POST.get('visibility') in dict(Photo.VISIBILITY_CHOICES) and picked:   # ⑥ 공개 범위 한 번에
            Photo.objects.filter(pk__in=[p.pk for p in picked]).update(visibility=request.POST['visibility'])
            return redirect(back)
        try:                                     # ⑦ 태그 고치기 (photo = 그날 몇 번째)
            target = objs[int(request.POST.get('photo', '')) - 1]
        except (ValueError, IndexError):
            target = None
        if target is not None:
            for kind, choices in (('place', PLACES), ('activity', ACTIVITIES)):
                code = request.POST.get(kind)
                if code in choices:
                    PhotoTag.objects.filter(photo=target, kind=kind).delete()
                    PhotoTag.objects.create(photo=target, kind=kind, code=code, name=choices[code],
                                            is_auto=False, edited=True)       # 부모가 고친 태그 (다음 분류 참고)
            return redirect(f"{back}?p={request.POST['photo']}")
        return redirect(back + '?select=1')

    photos = day_rows(acc, objs)
    days = sorted(by_day)
    idx = days.index(day)

    # ④ 장면 칩: ?scene=meal 처럼 고르면 그 장면만 (all = 전체)
    scene = request.GET.get('scene', 'all')
    scenes = [{'code': 'all', 'name': '전체', 'count': len(photos)}]
    for code, name in list(PLACES.items()) + list(ACTIVITIES.items()):
        n = sum(1 for p in photos if code in (p['place'], p['activity']))
        if n:
            scenes.append({'code': code, 'name': name, 'count': n})
    if scene not in [s['code'] for s in scenes]:
        scene = 'all'
    shown = photos if scene == 'all' else [p for p in photos if scene in (p['place'], p['activity'])]

    # ⑤ ⑦ 고른 사진: ?p=3 (없거나 잘못되면 베스트 컷)
    best = next(p for p in photos if p['is_best'])
    try:
        current = next(p for p in photos if p['no'] == int(request.GET.get('p', best['no'])))
    except (ValueError, StopIteration):
        current = best

    memo = DayMemo.objects.filter(child=acc.child, day=day).first()
    weekday = '월화수목금토일'[day.weekday()]
    context = {
        'day': day,
        'day_label': f'{day.month}월 {day.day}일 {weekday}요일',
        'age_days': (day - acc.child.birth_date).days + 1,     # 생후 일수 (태어난 날 = 1일)
        'calendar_ym': f'{day.year}-{day.month:02d}',
        'prev_day': days[idx - 1] if idx > 0 else None,
        'next_day': days[idx + 1] if idx < len(days) - 1 else None,
        'memo': memo.text if memo else '',
        'can_edit_memo': acc.is_parent,
        'review_count': sum(1 for p in objs if p.review_status == 'flagged') if acc.is_parent else 0,
        'scenes': scenes,
        'scene': scene,
        'photos': shown,
        'total': len(photos),
        'current': current,
        'places': PLACES,
        'activities': ACTIVITIES,
        'is_parent': acc.is_parent,
        'select_mode': acc.is_parent and request.GET.get('select') == '1',
        'sides': SIDES,
        **moment_context(acc),                   # 베스트 고르는 기준 모달 (부모만)
    }
    return render_page(request, 'album/album_day.html', context)


def regroup_after_trash(child, day):
    """휴지통에 보낸 뒤 그날 다시 묶기 (대표가 휴지통에 가면 새 대표) · 부모가 고른 묶음의 대표가 지워지면 그 묶음도 다시"""
    from . import photo_jobs
    from .models import PhotoGroup
    PhotoGroup.objects.filter(child=child, group_date=day, is_user_pick=True,
                              best_photo__deleted_at__isnull=False).update(is_user_pick=False)
    photo_jobs.enqueue(photo_jobs.regroup_day, child, day)


# ─────────────────────────────────────────────
# A03-1 '베스트 고르는 기준' (보고 싶은 순간 · 12/24)
# - 부모가 13개 중 3개까지, 누른 순서대로 고름 (1번이 가장 중요 · album/ml/moments.py)
# - 안 고르면 웃는 얼굴 + 눈 맞춤 · '기본으로' 누르면 처음 값
# - 지금은 세션에 임시 저장 (화면 확인용)
# ─────────────────────────────────────────────
def picked_moments(group):
    """가족 그룹에 저장된 '보고 싶은 순간' (순서대로) · 없으면 기본값"""
    return M.clean(group.bestcut_moments or []) or list(M.DEFAULT_MOMENTS)


def moment_context(acc):
    """모달에 쓸 값: 두 줄 · 칸마다 순서(rank) · 폴라로이드에 붙일 목록"""
    from .access import family_group
    picked = picked_moments(family_group(acc.child))
    rows = [{'title': title, 'items': [{'code': c, 'name': M.MOMENTS[c][0], 'sub': M.MOMENTS[c][2],
                                         'rank': picked.index(c) + 1 if c in picked else 0} for c in codes]}
            for title, codes in M.MOMENT_ROWS]
    return {'moment_rows': rows, 'max_moments': M.MAX_MOMENTS,
            'moment_order': ','.join(picked),
            'moment_picked': [{'code': c, 'name': M.MOMENTS[c][0], 'rank': i + 1} for i, c in enumerate(picked)],
            'moment_default': ' · '.join(M.MOMENTS[c][0] for c in M.DEFAULT_MOMENTS)}


def best_moments(request):
    """POST: 고른 순간 저장(부모만 · FamilyGroup.bestcut_moments) → 베스트 다시 고르기 → 그 날짜 화면으로
    '기본으로'는 지우기 · GET 은 그냥 돌아감 (DB 연결 ② · 12/29)
    다시 고르기: 저장해 둔 세부 점수(detail_scores)로 → 사진을 다시 읽지 않음 · 부모가 직접 고른 묶음은 그대로"""
    from .access import album_access, family_group, parent_required
    acc, go = album_access(request)
    if go:
        return go
    try:
        back = reverse('album:day', args=[date.fromisoformat(request.POST.get('day', '')).isoformat()])
    except ValueError:
        back = reverse('album:calendar')       # 날짜가 틀리면 달력으로
    if request.method == 'POST':
        parent_required(acc)
        group = family_group(acc.child)
        if request.POST.get('reset'):
            picked = []
        else:
            checked = [v for v in dict.fromkeys(request.POST.getlist('moment')) if v in M.MOMENTS]   # 체크된 칸이 기준
            order = [c for c in request.POST.get('order', '').split(',') if c in checked]      # 누른 순서 (화면 JS)
            picked = M.clean(order + [c for c in checked if c not in order])                 # JS 가 없으면 칸 순서
        group.bestcut_moments = picked or []
        group.save(update_fields=['bestcut_moments'])
        repick_best(acc.child, group.bestcut_moments)
    return redirect(back)


def repick_best(child, moments):
    """새 기준으로 대표 다시 고르기 (세부 점수가 있는 2장 이상 묶음만 · 부모가 고른 묶음 빼고)"""
    try:
        from .ml import detail
    except ImportError:                         # opencv 가 없는 PC → 다음에 사진을 올릴 때 새 기준으로
        return
    from .models import PhotoGroup
    w = detail.weights_for(moments or None)
    for g in PhotoGroup.objects.filter(child=child, is_user_pick=False):
        members = [{'key': p.pk, 'detail': p.detail_scores or {}} for p in g.photos.filter(deleted_at=None)]
        if len(members) < 2 or not any(m['detail'] for m in members):
            continue                            # 세부 점수 없는 묶음은 그대로
        r = detail.pick(members, w)
        if r['best'] != g.best_photo_id:
            g.best_photo_id, g.best_reason = r['best'], ''
            g.save(update_fields=['best_photo', 'best_reason'])


# ─────────────────────────────────────────────
# A10 장면별  (주소: /album/scenes/?place=out&act=meal)
# ① 폴더 6개: 장소 2개(집 · 외출) + 활동 4개(식사 · 놀이 · 잠 · 기타)
#    장소 하나 + 활동 하나를 같이 고를 수 있음 (예: 외출 + 식사 = 밖에서 먹은 사진)
#    고른 폴더를 다시 누르면 풀림 · 폴더의 장수는 '다른 쪽에서 고른 것' 안에서 셈
# ② 고른 사진: 최근 날짜부터 날짜별로 · 30장씩
#    아래로 내리면 다음 30장을 이어 붙임 (?page=2&part=1 → 사진 목록 조각만 돌려줌)
# - 처음 들어오면(주소에 place · act 둘 다 없음) 사진이 가장 많은 폴더를 자동으로 고름
# - 둘 다 풀면(place=all&act=all) 사진 전체
# 지금은 예시 데이터로 화면 모양만 확인
# ─────────────────────────────────────────────
SCENE_PAGE_SIZE = 30   # 한 번에 보여 줄 장수 (예) 30 → 1쪽 1~30장, 2쪽 31~60장

# 폴더 위 색 탭 (가이드 연한 색에서 고름 · 예) 집 = 연파랑)
SCENE_COLORS = {
    'home': '#E5EFF7', 'out': '#EDF5E6',
    'meal': '#F6E5EC', 'play': '#FFF1DC', 'sleep': '#E5EFF7', 'etc': '#EEEAF4',
}


def all_photo_rows(acc):
    """볼 수 있는 사진 전체 → 화면 줄 · 최근 날짜부터 (그날 안은 시간순) · 장면 폴더에 없는 활동(목욕 등)은 '기타'로"""
    rows = []
    for day, photos in sorted(photos_by_day(acc).items(), reverse=True):
        for r in day_rows(acc, photos):
            if r['activity'] and r['activity'] not in ACTIVITIES:
                r['activity'] = 'etc'
            rows.append({**r, 'day': day})
    return rows


def scene_choice(value, choices):
    """주소의 값이 맞는 코드인지 확인 (예) 'meal' → 'meal' · 'abc' → 'all' · 없음 → None)"""
    if value is None:
        return None
    return value if value in choices else 'all'


# DB 연결 ③ (12/29): 볼 수 있는 사진(부모 전부 · 가족은 통과 + 공개 범위) · 태그(PhotoTag)로 폴더 · 태그 없는 사진은 폴더에 안 들어감
def album_scenes(request):
    from .access import album_access
    acc, go = album_access(request)
    if go:
        return go
    birth = acc.child.birth_date
    photos = all_photo_rows(acc)

    # ① 고른 장소 · 활동 (all = 안 고름)
    place = scene_choice(request.GET.get('place'), PLACES)
    act = scene_choice(request.GET.get('act'), ACTIVITIES)

    def count_in(key, code, rows):
        return sum(1 for p in rows if p[key] == code)

    # 처음 들어옴: 사진이 가장 많은 폴더 하나를 자동으로 (예) 집 41장이 가장 많으면 place=home)
    if place is None and act is None:
        folders = [('place', c, count_in('place', c, photos)) for c in PLACES]
        folders += [('activity', c, count_in('activity', c, photos)) for c in ACTIVITIES]
        kind, code, n = max(folders, key=lambda f: f[2])
        if n:                                                         # 태그 붙은 사진이 없으면 전체
            place, act = (code, 'all') if kind == 'place' else ('all', code)
    place, act = place or 'all', act or 'all'

    # 다른 쪽에서 고른 것 안에서 폴더 장수 세기 (예) 외출을 고르면 식사 폴더 = 밖에서 먹은 사진 수)
    in_place = photos if place == 'all' else [p for p in photos if p['place'] == place]
    in_act = photos if act == 'all' else [p for p in photos if p['activity'] == act]

    def folder(kind, code, name, rows):
        key = 'place' if kind == 'place' else 'activity'
        mine = [p for p in rows if p[key] == code]
        is_on = (place if kind == 'place' else act) == code
        # 누르면 갈 주소: 고른 폴더면 풀고(all), 아니면 이 폴더로 바꿈 · 다른 쪽 선택은 그대로
        new_place = ('all' if is_on else code) if kind == 'place' else place
        new_act = ('all' if is_on else code) if kind == 'activity' else act
        return {
            'kind': kind, 'code': code, 'name': name,
            'count': len(mine),
            'last': mine[0]['day'] if mine else None,   # photos 가 최근 날짜부터라 첫 장 = 최근
            'color': SCENE_COLORS[code],
            'is_on': is_on,
            'query': urlencode({'place': new_place, 'act': new_act}),
        }

    folders = [folder('place', c, n, in_act) for c, n in PLACES.items()]
    folders += [folder('activity', c, n, in_place) for c, n in ACTIVITIES.items()]

    # ② 고른 사진 + 30장씩 나누기
    shown = [p for p in in_place if act == 'all' or p['activity'] == act]
    try:
        page = max(1, int(request.GET.get('page', 1)))
    except ValueError:
        page = 1
    start = (page - 1) * SCENE_PAGE_SIZE
    chunk = shown[start:start + SCENE_PAGE_SIZE]
    has_next = start + SCENE_PAGE_SIZE < len(shown)

    # 날짜별로 묶기 (예) [{'day': 12/16, 'photos': [...]}, {'day': 12/15, ...}]
    groups = []
    for p in chunk:
        if not groups or groups[-1]['day'] != p['day']:
            groups.append({
                'day': p['day'],
                'label': f"{p['day'].month}월 {p['day'].day}일 {'월화수목금토일'[p['day'].weekday()]}",
                'age_days': (p['day'] - birth).days + 1,
                'photos': [],
            })
        groups[-1]['photos'].append(p)

    names = [n for n in (PLACES.get(place), ACTIVITIES.get(act)) if n]
    context = {
        'total': len(photos),
        'folders': folders,
        'place': place,
        'act': act,
        'title': ' · '.join(names) or '사진 전체',     # 예) '외출 · 식사'
        'count': len(shown),
        'groups': groups,
        # 다음 30장 주소 (없으면 빈 값 → 화면에서 '더 보기' 숨김)
        'next_query': urlencode({'place': place, 'act': act, 'page': page + 1}) if has_next else '',
    }
    # 아래로 내렸을 때 부르는 주소(part=1): 사진 목록 조각만 (머리 · 폴더 없이)
    if request.GET.get('part') == '1':
        return render(request, 'album/_scene_items.html', context)
    return render_page(request, 'album/album_scenes.html', context)


# ─────────────────────────────────────────────
# A11 첫 순간  (주소: /album/firsts/)
# ① 머리: ‹ 앨범 홈 · 개수 · [+ 첫 순간 남기기] (창 #add-first)
# ② 성장 자: 태어난 날 ~ 오늘 막대 · 개월 눈금 · 첫 순간 번호(오래된 것 = 1)
# ③ 폴라로이드 벽: 최근 것부터 · 생후 일수 도장 · 사진 없는 첫 순간도 남길 수 있음
#    카드마다 [고치기] (창 #edit-<id>: 이름 · 날짜 · 메모 고치기, 지우기)
# 지금은 세션에 임시 저장 (브라우저 쿠키 · 모델 연결 후 DB 로)
# ─────────────────────────────────────────────
FIRSTS_MSG_KEY = 'album_firsts_msg'     # 저장 · 오류 알림 한 줄 (한 번 보여 주고 지움)
FIRST_NAME_MAX = 20                     # 이름 글자 수 (예) '첫 소리 내 웃기' 8자
FIRST_MEMO_MAX = 100                    # 메모 글자 수 (하루 메모와 같게)
# 이름 칩: 누르면 이름 칸에 들어감 (기록용 이름일 뿐 · '몇 개월엔 해야 한다' 같은 기준은 넣지 않음)
FIRST_NAME_CHIPS = ['첫 옹알이', '첫 뒤집기', '첫 소리 내 웃기', '첫 이유식', '첫 외출', '첫 이', '첫 걸음', '첫 말']
# 폴라로이드 기울기 (도) — 카드 순서대로 돌려 씀
FIRST_TILTS = [-1.5, 1.2, -0.8, 1.0, -1.2, 0.8]

def recent_photos(acc, limit=12):
    """창에서 고를 최근 사진 (예) 12장 · 최근 날짜부터"""
    return all_photo_rows(acc)[:limit]


def check_first(post, birth, today):
    """첫 순간 입력 확인 → (값, 오류) · 오류가 있으면 값은 None
    예) 이름 '' → '이름을 써 주세요' · 날짜 '2027-01-01' → '오늘 이후 날짜는 고를 수 없어요'"""
    name = post.get('name', '').strip()
    memo = post.get('memo', '').strip()
    try:
        day = date.fromisoformat(post.get('day', ''))
    except ValueError:
        return None, '날짜를 골라 주세요.'
    if not name:
        return None, '이름을 써 주세요. (예) 첫 뒤집기'
    if len(name) > FIRST_NAME_MAX:
        return None, f'이름은 {FIRST_NAME_MAX}자까지 쓸 수 있어요.'
    if len(memo) > FIRST_MEMO_MAX:
        return None, f'메모는 {FIRST_MEMO_MAX}자까지 쓸 수 있어요.'
    if day > today:
        return None, '오늘 이후 날짜는 고를 수 없어요.'
    if day < birth:
        return None, '태어난 날보다 앞 날짜는 고를 수 없어요.'
    return {'name': name, 'memo': memo, 'day': day.isoformat()}, ''


# DB 연결 ③ (12/29): FirstMoment · 남기기 · 고치기 · 지우기는 부모만 (가족 POST 는 404) · 신문 호외 링크는 ④ 에서
def album_firsts(request):
    from django.utils import timezone
    from .access import album_access, parent_required, visible_photos
    from .models import FirstMoment
    acc, go = album_access(request)
    if go:
        return go
    birth = acc.child.birth_date
    today = timezone.localdate()

    # 남기기 · 고치기 · 지우기 (POST → 저장 → 같은 화면으로 다시 GET)
    if request.method == 'POST':
        parent_required(acc)
        action = request.POST.get('action')
        target = request.POST.get('id', '')
        try:
            fm = FirstMoment.objects.filter(child=acc.child, public_id=target).first() if target else None
        except ValidationError:
            fm = None
        msg = ''
        if action == 'delete':
            if fm is not None:
                fm.delete()
                msg = '첫 순간을 지웠어요. 사진은 앨범에 그대로 있어요.'
        elif action in ('add', 'edit'):
            values, error = check_first(request.POST, birth, today)
            if error:
                request.session[FIRSTS_MSG_KEY] = {'text': error, 'is_error': True}
                # 오류면 그 창을 다시 열어 둠 (예) #add-first · #edit-<id>)
                anchor = '#add-first' if action == 'add' else f'#edit-{target}'
                return redirect(reverse('album:firsts') + anchor)
            values['day'] = date.fromisoformat(values['day'])
            if action == 'add':
                try:                                                   # 목록에 없는 · 볼 수 없는 사진이면 사진 없이
                    photo = visible_photos(acc).filter(public_id=request.POST.get('photo') or None).first()
                except ValidationError:
                    photo = None
                FirstMoment.objects.create(child=acc.child, photo=photo, created_by=acc.me, **values)
                msg = f"첫 순간을 남겼어요: {values['name']}"
            elif fm is not None:
                for k, v in values.items():
                    setattr(fm, k, v)
                fm.save()
                msg = '고쳤어요.'
            else:   # 없는 id (이미 지운 첫 순간 등) → 알림만
                request.session[FIRSTS_MSG_KEY] = {'text': '찾을 수 없는 첫 순간이에요.', 'is_error': False}
        if msg:
            request.session[FIRSTS_MSG_KEY] = {'text': msg, 'is_error': False}
        return redirect('album:firsts')

    # ② 성장 자: 0일 ~ 오늘 생후 일수를 0 ~ 100% 로
    total = max((today - birth).days + 1, 1)                      # 오늘 생후 일수 (예) 119
    months = int((total - 1) // 30.4)                              # 지난 개월 수 (예) 3
    ticks = [{'label': f'{m}개월', 'x': round(m * 30.4 / total * 100, 1)} for m in range(months + 1)]

    seen = set(visible_photos(acc).values_list('photo_id', flat=True))   # 휴지통 · 못 보는 사진이면 사진 없이
    firsts = []
    last_x, lift = None, False
    rows = FirstMoment.objects.filter(child=acc.child).select_related('photo', 'created_by').order_by('day', 'created_at')
    for no, r in enumerate(rows, start=1):
        age = (r.day - birth).days + 1
        x = round(age / total * 100, 1)
        # 가까운 번호끼리 겹치지 않게 위 · 아래로 엇갈림 (예) 12% 안에 붙어 있으면 번갈아 올림 · 390 화면 기준)
        lift = (not lift) if last_x is not None and x - last_x < 12 else False
        last_x = x
        photo = r.photo if r.photo_id in seen else None
        firsts.append({
            'id': str(r.public_id), 'day': r.day.isoformat(), 'name': r.name, 'memo': r.memo,
            'by': r.created_by.nickname if r.created_by else '알 수 없음',
            'no': no, 'date': r.day, 'age_days': age, 'x': x, 'lift': lift,
            'photo': str(photo.public_id) if photo else '',
            'thumb_url': reverse('album:photo_file', args=[photo.public_id]) + '?size=thumb' if photo else '',
            'news_id': None,                                       # ④ 신문 연결 때
        })
    for i, f in enumerate(reversed(firsts)):   # 벽은 최근 것부터
        f['tilt'] = FIRST_TILTS[i % len(FIRST_TILTS)]
    if firsts:
        firsts[-1]['is_new'] = True

    context = {
        'child_name': acc.child.name,
        'today_age': total,
        'ticks': ticks,
        'pins': firsts,                        # 자: 오래된 것부터
        'wall': list(reversed(firsts)),        # 벽: 최근 것부터
        'recent': recent_photos(acc) if acc.is_parent else [],
        'chips': FIRST_NAME_CHIPS,
        'birth': birth,
        'today': today,
        'name_max': FIRST_NAME_MAX,
        'memo_max': FIRST_MEMO_MAX,
        'message': request.session.pop(FIRSTS_MSG_KEY, None),
        'can_edit': acc.is_parent,             # 가족은 보기만
    }
    return render_page(request, 'album/album_firsts.html', context)


# ─────────────────────────────────────────────
# A12 휴지통  (주소: /album/trash/ · A01 폴더 탭 '휴지통'에서 옴)
# ① 머리: ‹ 앨범 홈 · 몇 장 · 30일 보관 안내
# ② 남은 날짜별 묶음: '내일 지워져요'(빨강) → '5일 남음' … · 묶음마다 [모두 고르기]
#    사진 칸은 누르면 고르기만 (상세로 안 감 · 휴지통 사진은 다른 화면에서 안 보이니까)
# ③ 아래 막대 (1장 이상 고르면 나타나서 화면 아래에 붙어 따라옴)
#    [되살리기] 바로 되살림 · [바로 지우기] 한 번 더 묻고 완전히 지움
# - 들어오는 길: A04 '휴지통으로' · A03-1 여러 장 고르기 '휴지통으로'
# 지금은 세션 임시 저장으로 동작 (위 A12 휴지통 함수들)
# ─────────────────────────────────────────────
# ✍ 직접 쓸 부분 (모델 연결 후)
#   0) models.py Photo 의 deleted_at · deleted_by 칸 그대로 씀 (이미 있음 · 주석 풀 때 같이)
#   1) 권한: 부모는 휴지통 전체 · 가족은 자기가 지운 사진만 (deleted_by=me) · 아니면 403
#   2) 목록: Photo.objects.filter(child=child, deleted_at__isnull=False).order_by('deleted_at', 'taken_at')
#      남은 날 = TRASH_KEEP_DAYS - (timezone.localdate() - photo.deleted_at.date()).days
#   3) 되살리기: qs.filter(public_id__in=ids).update(deleted_at=None, deleted_by=None)
#   4) 바로 지우기: 파일까지 지움 → for p in qs.filter(public_id__in=ids): p.image.delete(); p.thumbnail.delete(); p.delete()
#      (첫 순간이 이 사진을 쓰면 FirstMoment.photo 는 on_delete=SET_NULL 로 '사진 없이' 남음)
#   5) 30일 지난 사진 자동 삭제: 하루 한 번 도는 관리 명령 (album/management/commands/purge_trash.py)
#      limit = timezone.now() - timedelta(days=TRASH_KEEP_DAYS)
#      Photo.objects.filter(deleted_at__lt=limit) → 위 4) 처럼 파일 · 행 지우기
def trash_photos(acc):
    """휴지통 사진: 부모 = 그 아이 사진 전부 · 가족 = 내가 지운 사진만"""
    from .models import Photo
    qs = Photo.objects.filter(child=acc.child, deleted_at__isnull=False)
    return qs if acc.is_parent else qs.filter(deleted_by=acc.me)


def trash_left(photo, today):
    """완전히 지워질 때까지 남은 날 (예) 오늘 지움 → 30 · 0 이하 = 오늘 밤 purge_trash 가 지움"""
    from django.utils import timezone
    return TRASH_KEEP_DAYS - (today - timezone.localtime(photo.deleted_at).date()).days


def purge_photo(photo):
    """파일 먼저 → DB 줄 (DB 를 먼저 지우면 파일 경로를 잃음) · 첫 순간 · 묶음 대표는 SET_NULL 로 사진 없이 남음"""
    for f in (photo.image, photo.thumbnail):
        if f:
            f.delete(save=False)
    photo.delete()


# DB 연결 ③ (12/29): Photo.deleted_at · 되살리기 · 바로 지우기 (파일까지) · 30일 지난 사진은 purge_trash 명령이 지움
def album_trash(request):
    from django.utils import timezone
    from .access import album_access
    from .photo_jobs import enqueue, regroup_day
    acc, go = album_access(request)
    if go:
        return go
    today = timezone.localdate()
    rows = [p for p in trash_photos(acc).select_related('deleted_by') if trash_left(p, today) > 0]

    # 되살리기 · 바로 지우기 (POST → 저장 → 같은 화면으로 다시 GET)
    if request.method == 'POST':
        action = request.POST.get('action')
        wanted = set(request.POST.getlist('photo'))
        picked = [p for p in rows if str(p.public_id) in wanted]        # 휴지통에 있는 것만 받음
        if picked and action in ('restore', 'delete'):
            if action == 'restore':
                days = set()
                for p in picked:
                    p.deleted_at, p.deleted_by = None, None
                    p.save(update_fields=['deleted_at', 'deleted_by'])
                    days.add(local_day(p))
                for d in sorted(days):                                    # 되살린 날 다시 묶기
                    enqueue(regroup_day, acc.child, d)
                msg = f'{len(picked)}장 되살렸어요. 앨범에 다시 보여요.'
            else:
                for p in picked:
                    purge_photo(p)
                msg = f'{len(picked)}장을 완전히 지웠어요.'
            request.session[TRASH_MSG_KEY] = msg
        return redirect('album:trash')

    # 남은 날짜별로 묶기 (적게 남은 것부터) · 묶음 안은 사진 날짜 → 시간순
    groups = {}
    for p in rows:
        when = timezone.localtime(p.shown_date())
        url = reverse('album:photo_file', args=[p.public_id])
        groups.setdefault(trash_left(p, today), []).append({
            'id': str(p.public_id), 'day': when.date(), 'time': when.strftime('%H:%M'),
            'by': p.deleted_by.nickname if p.deleted_by else '알 수 없음',
            'is_mine': p.deleted_by_id == acc.me.member_id,      # 다른 가족이 지운 사진엔 이름 표시
            'thumb_url': url + '?size=thumb&trash=1',
        })
    trash = [{
        'left': left,
        'title': '내일 지워져요' if left == 1 else f'{left}일 남음',
        'is_soon': left == 1,
        'photos': sorted(items, key=lambda x: (x['day'], x['time'])),
    } for left, items in sorted(groups.items())]

    context = {
        'groups': trash,
        'total': len(rows),
        'keep_days': TRASH_KEEP_DAYS,
        'message': request.session.pop(TRASH_MSG_KEY, ''),
    }
    return render_page(request, 'album/album_trash.html', context)



# ─────────────────────────────────────────────
# A04 사진 상세  (주소: /album/photo/<public_id>/)
# ① 크게 보기 (‹ › 같은 날 사진)  ② 베스트 컷 이유 (대표 사진에만)
# ③ 촬영 정보  ④ 그 무렵 성장 (가까운 키 · 몸무게, 30일 넘게 떨어지면 숨김)
# ⑤ 같이 묶인 사진 (부모가 대표 바꾸기)  ⑥ 사진 도구 (저장 · 공개 범위 · 태그 · 휴지통)
# 주소는 숫자 번호 대신 UUID → 다른 사진 번호를 짐작할 수 없음
# 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: get_object_or_404(Photo, public_id=public_id, child__member=me))
# ─────────────────────────────────────────────

# 공개 범위의 친가 · 외가 칩 (그룹은 아이 1명당 1개, 가족마다 side 칸으로 구분)
# 값은 Photo.visibility 코드와 같게: family / paternal / maternal / private
SIDES = [{'code': 'paternal', 'name': '친가'}, {'code': 'maternal', 'name': '외가'}]


# DB 연결 ② (12/29): 볼 수 있는 사진만 (access.photo_for · 아니면 404)
# - '이 사진을 대표로' · 공개 범위: 부모만 / 휴지통 · 저장: 부모 또는 올린 본인
# - 성장 기록은 팀 공통 표(나은철 님)와 연결할 때 · 지금은 안 보임
def photo_detail(request, public_id):
    from django.utils import timezone
    from .access import photo_for
    from .models import Photo

    photo_obj, acc = photo_for(request, public_id)
    day = local_day(photo_obj)
    objs = photos_by_day(acc, start=day, end=day).get(day, [])
    photos = day_rows(acc, objs)
    photo = next(r for r in photos if r['public_id'] == photo_obj.public_id)
    mine = photo_obj.uploader_id == acc.me.member_id
    can_trash = acc.is_parent or mine

    if request.method == 'POST':
        pid = str(photo_obj.public_id)
        if request.POST.get('make_best') == pid and acc.is_parent and photo_obj.photo_group_id:   # ⑤ 대표로
            pg = photo_obj.photo_group
            pg.best_photo, pg.is_user_pick, pg.best_reason = photo_obj, True, ''
            pg.save(update_fields=['best_photo', 'is_user_pick', 'best_reason'])
            request.session['album_msg'] = '이 사진을 대표로 바꿨어요. 앨범 홈 · 달력에도 보여요.'
        elif request.POST.get('trash') == pid and can_trash:                                      # ⑥ 휴지통
            photo_obj.deleted_at, photo_obj.deleted_by = timezone.now(), acc.me
            photo_obj.save(update_fields=['deleted_at', 'deleted_by'])
            regroup_after_trash(acc.child, day)
            request.session[TRASH_MSG_KEY] = f'사진 1장을 휴지통으로 보냈어요. {TRASH_KEEP_DAYS}일 안에는 되살릴 수 있어요.'
            return redirect('album:trash')
        elif acc.is_parent and request.POST.get('visibility') in dict(Photo.VISIBILITY_CHOICES):   # ⑥ 공개 범위
            photo_obj.visibility = request.POST['visibility']
            photo_obj.save(update_fields=['visibility'])
            request.session['album_msg'] = '공개 범위를 바꿨어요.'
        return redirect('album:photo', public_id=photo_obj.public_id)

    i = photos.index(photo)
    group = [r for r in photos if photo['group_id'] and r['group_id'] == photo['group_id']] or [photo]
    group_best = next((r for r in group if r['is_best']), group[0])
    reason = photo_obj.photo_group.best_reason if photo['is_best'] and photo_obj.photo_group_id else ''
    weekday = '월화수목금토일'[day.weekday()]
    context = {
        'photo': photo,
        'day': day,
        'day_label': f'{day.month}월 {day.day}일 {weekday}요일',
        'age_days': (day - acc.child.birth_date).days + 1,
        'index': i + 1,
        'total': len(photos),
        'prev_photo': photos[i - 1] if i > 0 else None,
        'next_photo': photos[i + 1] if i < len(photos) - 1 else None,
        'best_reason': reason,                     # ② 베스트 컷 이유 (대표 사진에만 · 비슷한 사진이 있을 때)
        'growth': None,
        'group': group,
        'group_best': group_best,
        'message': request.session.pop('album_msg', ''),
        'visibility': photo_obj.visibility,
        'sides': SIDES,
        'is_parent': acc.is_parent,                # 대표 바꾸기 · 공개 범위는 부모만
        'can_download': can_trash,                 # 올린 본인 · 부모만 저장
        'can_trash': can_trash,
    }
    return render_page(request, 'album/photo_detail.html', context)


# ─────────────────────────────────────────────
# A04 ⑥ 사진 저장  (주소: /album/photo/<public_id>/download/) — DB 연결 ② (12/29)
# - 외부 링크 공유 대신 파일로 간직 · 서버를 거쳐 내려줌 (볼 수 있는 사람 + 부모 또는 올린 본인만)
# - 파일 = 위치 정보 지운 사본 · 이름: 아이 이름_날짜_시간.jpg  (예) 서아_2026-12-07_13-40.jpg
# - 받은 기록은 남기지 않음 (12/21 결정)
# ─────────────────────────────────────────────
def photo_download(request, public_id):
    from django.utils import timezone
    from .access import photo_for
    photo, acc = photo_for(request, public_id)
    if not (acc.is_parent or photo.uploader_id == acc.me.member_id):
        raise Http404
    taken = timezone.localtime(photo.shown_date())
    name = f'{acc.child.name}_{taken:%Y-%m-%d_%H-%M}.jpg'
    try:
        res = FileResponse(photo.image.open('rb'), as_attachment=True, filename=name)
    except (FileNotFoundError, ValueError):
        raise Http404
    res['Cache-Control'] = 'private, no-store'
    return res


# ─────────────────────────────────────────────
# A05 가족 관리 (부모)  (주소: /album/family/)
# ① 초대 코드 (만료 시간 고르기 · 새로 만들면 이전 코드 막힘 · 원문은 만들 때 한 번만)
# ② 승인 기다리는 가족 (승인 · 거절)
# ③ 함께 보는 가족 (관계 · 친가/외가 · 승인일 · 마지막 방문 · 내보내기)
# ④ 가족별 권한 스위치 (누르면 바로 저장)   ⑤ 권한 기본값 안내
# DB 연결 ⑤ (12/29): 부모만 · 코드 원문은 만들 때 한 번만 (DB 에는 해시만 · invite_backend.hash_code)
# ─────────────────────────────────────────────

# 가족별 권한 4개 (FamilyMember 의 perm_ 칸 이름 그대로)
PERMS = [
    ('perm_album_view', '앨범 보기'),
    ('perm_album_upload', '사진 올리기'),
    ('perm_record_view', '기록 보기'),
    ('perm_allergy_view', '쉬는 재료'),
]
# 친가 · 외가 구분 (FamilyMember.side)
SIDE_CHOICES = [('paternal', '친가'), ('maternal', '외가'), ('other', '그 외')]
# 관계 → 친가 · 외가 자동 정하기 (A07 가입 때 사용, 여기 없는 관계 · 직접 입력은 '그 외')
# 틀리면 A05 에서 부모가 칩으로 고침
RELATION_SIDE = {
    '친할머니': 'paternal', '친할아버지': 'paternal', '고모': 'paternal', '고모부': 'paternal',
    '큰아빠': 'paternal', '큰엄마': 'paternal', '작은아빠': 'paternal', '작은엄마': 'paternal', '삼촌': 'paternal',
    '외할머니': 'maternal', '외할아버지': 'maternal', '이모': 'maternal', '이모부': 'maternal',
    '외삼촌': 'maternal', '외숙모': 'maternal',
}
# 초대 코드 만료 시간 (InviteCode.EXPIRE_CHOICES 와 맞춤)
EXPIRE_OPTIONS = [('1h', '1시간'), ('24h', '24시간'), ('7d', '7일')]


# DB 연결 ⑤ (12/29) — FamilyGroup · InviteCode(해시만) · FamilyMember
FAMILY_MSG_KEY = 'album_family_msg'       # 가족 관리 알림 한 줄 (한 번 보여 주고 지움)
NEW_CODE_KEY = 'album_new_code'           # 방금 만든 코드 원문 (다음 화면에서 한 번만 꺼내 보여 주고 지움)
EXPIRE_HOURS = {'1h': 1, '24h': 24, '7d': 168}
CODE_LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # 헷갈리는 글자(0 · O · 1 · I) 빼고


def new_invite_code():
    """초대 코드 원문 (예) HARU-7K2P-Q9 · 무작위 6글자 · 원문은 저장하지 않음"""
    import secrets
    pick = ''.join(secrets.choice(CODE_LETTERS) for _ in range(6))
    return f'HARU-{pick[:4]}-{pick[4:]}'


def short_time(dt):
    """시각 → 짧은 말 (예) 오늘 09:40 · 어제 · 3일 전 · 12.01 · 없으면 '아직 없음')"""
    from django.utils import timezone
    if not dt:
        return '아직 없음'
    local = timezone.localtime(dt)
    days = (timezone.localdate() - local.date()).days
    if days <= 0:
        return f'오늘 {local:%H:%M}'
    if days == 1:
        return '어제'
    if days < 7:
        return f'{days}일 전'
    return f'{local:%m.%d}'


def family_manage(request):
    """A05 가족 관리 (부모만 · 가족이 열면 404)
    POST: make_code(새 초대 코드) · decide(승인 · 거절) · out(내보내기)
          fetch: member + perm/value(권한 스위치) · member + side(친가 · 외가) → JSON"""
    from django.http import JsonResponse
    from django.utils import timezone
    from .access import album_access, family_group, parent_required
    from .invite_backend import hash_code
    from .models import InviteCode
    acc, go = album_access(request)
    if go:
        return go
    parent_required(acc)
    group = family_group(acc.child)

    if request.method == 'POST':
        is_fetch = request.headers.get('x-requested-with') == 'fetch'
        try:
            fm = group.members.filter(public_id=request.POST.get('member') or request.POST.get('out') or None).first()
        except ValidationError:
            fm = None
        msg = ''
        if 'make_code' in request.POST:                               # ① 새 초대 코드 (전 코드는 막힘)
            hours = EXPIRE_HOURS.get(request.POST.get('expires'), 24)
            raw = new_invite_code()
            until = timezone.now() + timedelta(hours=hours)
            with transaction.atomic():
                group.invite_codes.filter(is_active=True).update(is_active=False)
                InviteCode.objects.create(group=group, code_hash=hash_code(raw), expires_at=until)
            request.session[NEW_CODE_KEY] = {'code': raw, 'until': f'{timezone.localtime(until):%m.%d %H:%M}'}
            return redirect(reverse('album:family') + '?new=1')
        if fm is None:
            if is_fetch:
                return JsonResponse({'ok': False}, status=404)
            return redirect('album:family')
        decide = request.POST.get('decide')
        if decide in ('ok', 'no') and fm.status == 'wait':            # ② 승인 · 거절
            if decide == 'ok':                                        # 승인하면 앨범 보기 · 쉬는 재료 켜짐 (⑤ 안내 문구와 같게)
                fm.status, fm.approved_at = 'ok', timezone.now()
                fm.perm_album_view, fm.perm_allergy_view = True, True
                msg = f'{fm.relation}님을 승인했어요'
            else:
                fm.status = 'no'
                msg = f'{fm.relation}님의 요청을 거절했어요'
            fm.save()
            # ✍ 가족 알림 (이소윤 님 알림 앱): 승인 · 거절 결과
        elif 'out' in request.POST and fm.status == 'ok':             # ③ 내보내기 (기록은 남김)
            fm.status = 'out'
            fm.save(update_fields=['status'])
            msg = f'{fm.relation}님을 내보냈어요'
        elif fm.status == 'ok' and request.POST.get('perm') in dict(PERMS):   # ④ 권한 (PERMS 에 있는 칸만)
            field = request.POST['perm']
            setattr(fm, field, request.POST.get('value') == '1')
            fm.save(update_fields=[field])
            return JsonResponse({'ok': True, 'on': getattr(fm, field)})
        elif fm.status == 'ok' and request.POST.get('side') in dict(SIDE_CHOICES):
            fm.side = request.POST['side']
            fm.save(update_fields=['side'])
            return JsonResponse({'ok': True, 'side': fm.side})
        elif is_fetch:
            return JsonResponse({'ok': False}, status=400)
        if msg:
            request.session[FAMILY_MSG_KEY] = msg
        return redirect('album:family')

    rows = group.members.select_related('member').order_by('joined_at')
    members = []
    for m in rows.filter(status='ok'):
        members.append({
            'id': m.public_id, 'name': m.member.nickname, 'relation': m.relation, 'side': m.side,
            'approved': f'{timezone.localtime(m.approved_at):%m.%d}' if m.approved_at else '',
            'last_seen': short_time(m.last_seen_at),
            'perms': [{'field': f, 'name': n, 'on': getattr(m, f)} for f, n in PERMS],
        })
    pending = [{'id': m.public_id, 'name': m.member.nickname, 'relation': m.relation,
                'requested': short_time(m.joined_at)} for m in rows.filter(status='wait')]

    # ① 초대 코드: 방금 만든 코드는 이번 한 번만 (세션에서 꺼내고 지움 → 새로고침하면 안 보임)
    made = request.session.pop(NEW_CODE_KEY, None) if request.GET.get('new') == '1' else None
    active = group.invite_codes.filter(is_active=True, expires_at__gt=timezone.now()).order_by('-created_at').first()
    share_link = request.build_absolute_uri(reverse('album:join') + '?' + urlencode({'code': made['code']})) if made else ''
    context = {
        'group_name': group.name,
        'members': members,
        'pending': pending,
        'perm_names': [n for _, n in PERMS],
        'side_choices': SIDE_CHOICES,
        'expire_options': EXPIRE_OPTIONS,
        'active_code_until': f'{timezone.localtime(active.expires_at):%m.%d %H:%M}' if active else None,
        'just_made': bool(made),
        'new_code': made['code'] if made else None,
        'new_code_until': made['until'] if made else '',
        'share_link': share_link,
        'share_text': f'[mompa] {group.name} 앨범에 초대해요. 링크를 눌러 주세요 ({made["until"]}까지)' if made else '',
        'message': request.session.pop(FAMILY_MSG_KEY, ''),
    }
    response = render_page(request, 'album/family_manage.html', context)
    response['Cache-Control'] = 'no-store'                            # 코드 원문이 뒤로 가기 캐시에 남지 않게
    return response


# ─────────────────────────────────────────────
# A07 가족 참여  (주소: /album/join/?code=HARU-7K2P-Q9)
# ① 초대장 (맞는 코드일 때만 누가 초대했는지 보여줌)  ② 추천 코드 (링크로 오면 자동 채움)
# ③ 관계 고르기 (친가 · 외가 자동)
# ④ 회원가입 · 로그인은 팀 공통 화면에서 → 끝나면 이 화면으로 돌아와서 승인 요청
# ⑤ 승인 요청 → FamilyMember(status='wait') → A09 승인 대기
# ─────────────────────────────────────────────
# ③ 자주 쓰는 관계 8개 (나머지는 직접 입력)
RELATION_CHIPS = ['외할머니', '외할아버지', '친할머니', '친할아버지', '이모', '고모', '삼촌', '외삼촌']
# 코드 틀림 제한: 5번 틀리면 10분 동안 막음 (세션 기준 · ✍ 배포 때 캐시 + IP 기준으로 바꾸면 더 단단함)
CODE_MAX_TRIES = 5
CODE_LOCK_MINUTES = 10
JOIN_TRIES_KEY = 'album_join_tries'      # {'n': 틀린 횟수, 'until': 막힌 끝 시각(timestamp)}


def join_account_urls(back):
    """회원가입 · 로그인 주소 (팀 화면 · 없으면 혼자 판 시연 가족 계정) · 끝나면 back 으로 돌아옴"""
    from allergy.access import team_url
    q = urlencode({'next': back})
    signup = team_url('member:signup')
    login = team_url('member:login')
    if login == reverse('allergy:dev_login'):                       # 혼자 판: 시연 가족(할머니) 계정
        q = urlencode({'next': back, 'who': 'family'})
    return f'{signup}?{q}', f'{login}?{q}'


def family_join(request):
    import time
    from django.utils import timezone
    from .access import current_member
    from .invite_backend import FamilyInviteBackend, normalize_code
    backend = FamilyInviteBackend()
    me = current_member(request)
    saved = request.session.get('album_join', {})
    code = normalize_code(request.GET.get('code') or saved.get('code', ''))[:20]

    # 틀린 횟수 · 잠금 (세션)
    tries = request.session.get(JOIN_TRIES_KEY, {'n': 0, 'until': 0})
    locked = tries.get('until', 0) > time.time()
    if not locked and tries.get('until'):
        tries = {'n': 0, 'until': 0}

    ic = None if locked or not code else backend._usable(code)
    if locked:
        code_state = 'locked'
    elif not code:
        code_state = 'empty'
    elif ic:
        code_state = 'ok'
    else:
        code_state = 'wrong'
        if request.GET.get('typed') == '1' or request.GET.get('code'):           # 새로 넣은 코드만 셈
            tries['n'] = tries.get('n', 0) + 1
            if tries['n'] >= CODE_MAX_TRIES:
                tries['until'] = time.time() + CODE_LOCK_MINUTES * 60
                code_state = 'locked'
    request.session[JOIN_TRIES_KEY] = tries
    tries_left = max(CODE_MAX_TRIES - tries.get('n', 0), 0)

    from_link = code_state == 'ok' and request.GET.get('typed') != '1'
    back = request.path + '?' + urlencode({'code': code}) if code else request.path
    signup_url, login_url = join_account_urls(back)

    error = ''
    if request.method == 'POST':
        go = request.POST.get('go')
        relation = request.POST.get('relation', '')
        relation_text = request.POST.get('relation_text', '').strip()[:20]
        post_code = normalize_code(request.POST.get('code', ''))[:20]
        # ④ 회원가입 · 로그인 버튼: 고른 관계를 세션에 맡기고 팀 공통 화면으로 보냄
        if go in ('signup', 'login'):
            request.session['album_join'] = {'code': post_code, 'relation': relation, 'relation_text': relation_text}
            return redirect(signup_url if go == 'signup' else login_url)
        if go == 'request':
            name = relation_text if relation == 'direct' else relation
            if me is None:
                return redirect(login_url)
            if locked:                                                # 잠긴 동안은 승인 요청도 코드 확인 안 함 (reviewer 12/30)
                error = f'여러 번 틀려서 {CODE_LOCK_MINUTES}분 동안 입력할 수 없어요. 잠시 뒤 다시 해 주세요.'
            elif not name:
                error = '아이와의 관계를 골라 주세요.'
            elif backend.create_pending(me, post_code, name):
                request.session.pop('album_join', None)
                request.session.pop(JOIN_TRIES_KEY, None)
                return redirect('album:wait')                         # A09 승인 대기 (✍ 부모 알림은 알림 앱 연결 뒤)
            else:
                error = '코드를 다시 확인해 주세요. 내 아이 가족 앨범에는 초대 코드로 들어올 수 없어요.'
                if not backend.is_valid(post_code):                   # 틀린 코드면 POST 도 틀린 횟수에 셈
                    tries['n'] = tries.get('n', 0) + 1
                    if tries['n'] >= CODE_MAX_TRIES:
                        tries['until'] = time.time() + CODE_LOCK_MINUTES * 60
                        code_state, locked = 'locked', True
                    request.session[JOIN_TRIES_KEY] = tries
                    tries_left = max(CODE_MAX_TRIES - tries['n'], 0)
            saved = {'code': post_code, 'relation': relation, 'relation_text': relation_text}

    owner = ic.group.owner if ic else None
    context = {
        'code': code,
        'code_state': code_state,
        'from_link': from_link,
        'tries_left': tries_left,
        'lock_minutes': CODE_LOCK_MINUTES,
        # ① 초대장: 코드가 맞을 때만 (틀린 코드로 남의 가족 이름을 알 수 없게)
        'invite': {
            'from': owner.nickname if owner else '부모',
            'group_name': ic.group.name,
            'until': f'{timezone.localtime(ic.expires_at):%m.%d %H:%M}',
        } if ic else None,
        'relation_chips': RELATION_CHIPS,
        'relation_side': RELATION_SIDE,   # 템플릿에서 json_script 로 JS 에 넘김 (친가 · 외가 안내)
        'picked_relation': saved.get('relation', ''),        # 돌아왔을 때 다시 골라 둠
        'picked_relation_text': saved.get('relation_text', ''),
        'logged_in': me is not None,
        'user_name': me.nickname if me else '',
        'signup_url': signup_url,
        'login_url': login_url,
        'error': error,
    }
    response = render_page(request, 'album/family_join.html', context, show_sidebar=False)
    # 주소에 코드가 있으니, 다른 사이트로 갈 때는 주소(Referer)를 넘기지 않음
    # (우리 사이트 안에서는 넘김 → 'no-referrer' 로 하면 Django CSRF 확인이 막혀서 403)
    response['Referrer-Policy'] = 'same-origin'
    return response


# ─────────────────────────────────────────────
# A09 승인 대기 (가족)  (주소: /album/wait/ — 번호 없이 로그인한 사람 기준으로 찾음)
# ① 승인 대기 상태  ② 알림 안내  ③ 요청 내용  ④ 다시 확인하기 · 요청 취소
# 거절되면 같은 화면에서 안내 (이유는 보여주지 않음) → 새 코드 받아서 A07 로
# 'wait' · 'no' 뿐인 사람이 다른 앨범 화면을 열면 access.album_access 가 이 화면으로 보냄
# ─────────────────────────────────────────────
def family_wait(request):
    from django.utils import timezone
    from .access import current_member
    from .models import FamilyMember
    me = current_member(request)
    if me is None:
        from allergy.access import login_url
        return redirect(f"{login_url()}?{urlencode({'next': request.path})}")
    fm = (FamilyMember.objects.filter(member=me).exclude(status='out')
          .select_related('group__owner', 'group__child').order_by('-joined_at').first())
    if fm is None:
        return redirect('album:join')
    if fm.status == 'ok' and fm.perm_album_view:
        return redirect(reverse('album:home') + '?' + urlencode({'child_id': fm.group.child_id}))

    if request.method == 'POST':
        if request.POST.get('go') == 'cancel' and fm.status == 'wait':
            fm.delete()                                               # 부모 화면의 승인 대기에서도 사라짐
            return redirect('album:join')
        return redirect('album:wait')                                 # 다시 확인하기

    owner = fm.group.owner
    context = {
        'state': {'no': 'no', 'ok': 'off'}.get(fm.status, 'wait'),     # off = 승인됐지만 부모가 '앨범 보기'를 끔
        'req': {
            'from': me.nickname,
            'relation': fm.relation,
            'side_name': dict(SIDE_CHOICES).get(fm.side, '그 외'),
            'to': owner.nickname if owner else '부모',
            'group_name': fm.group.name,
            'sent_at': f'{timezone.localtime(fm.joined_at):%m.%d %H:%M}',
        },
    }
    return render_page(request, 'album/family_wait.html', context, show_sidebar=False)


# DB 연결 ④ (12/29) — Newspaper(아이 + 날짜당 1부) · 부모는 만들기 · 고치기 · 사진 바꾸기 · 보내기 / 가족은 보낸 신문만 읽기
# - 잠 · 수유 · 내일 예보 · 식단 · 그때 오늘 · 연재 칸은 데이터 연결 전까지 숨김 (나은철 님 생활기록 · 알레르기 반응 기록)
# - 외부 AI 에는 글자 기록만 (사진 · 알레르기 · 식단 · 가족 이름 안 보냄) → album/news_draft.py
WEEKDAYS = '월화수목금토일'
DRAFT_SESSION_KEY = 'news_draft'          # 'AI 초안 만들기' 결과 → 글 고치기 화면에 채움 ('글 저장' 전까지만)
SCOPE_NAMES = {'private': '나만 보기', 'paternal': '친가만', 'maternal': '외가만'}
# A06-1 식단을 가릴 때 문구 (알레르기 같은 의료 정보는 드러내지 않음) · 식단 칸은 반응 기록 연결 뒤에 보임
MEAL_LOCK_TEXT = '식단은 부모가 열어 주면 볼 수 있어요'


def news_for(request, public_id):
    """신문 주소 → (신문, AlbumAccess) · 부모 = 내 아이 신문 전부 / 승인된 가족 = 보낸 신문만 · 아니면 404"""
    from .access import AlbumAccess, current_member, family_memberships
    from .models import Newspaper
    me = current_member(request)
    paper = Newspaper.objects.select_related('child', 'photo').filter(public_id=public_id).first()
    if me is None or paper is None:
        raise Http404('신문을 찾을 수 없어요')
    if paper.child.member_id == me.member_id:
        return paper, AlbumAccess(me, paper.child, 'parent')
    fm = next((f for f in family_memberships(me) if f.group.child_id == paper.child_id), None)
    if fm is None or paper.sent_at is None:
        raise Http404('신문을 찾을 수 없어요')                     # 아직 안 보낸 신문 · 다른 집 신문
    return paper, AlbumAccess(me, paper.child, 'family', fm)


def news_papers(acc):
    """이 사람이 볼 수 있는 신문 (날짜순) · 가족은 보낸 신문만"""
    from .models import Newspaper
    qs = Newspaper.objects.filter(child=acc.child)
    return (qs if acc.is_parent else qs.filter(sent_at__isnull=False)).order_by('day')


def news_photo_ok(acc, photo):
    """신문 사진으로 보여 줄 수 있나 (휴지통 · 검사 중 · 가족이 못 보는 사진이면 사진 없이)"""
    from .access import visible_photos
    return photo is not None and visible_photos(acc).filter(pk=photo.pk).exists()


def paper_view(paper, acc):
    """Newspaper → 신문 종이(_paper.html) 가 받는 모양"""
    from django.utils import timezone
    from .models import FirstMoment
    first = FirstMoment.objects.filter(child=paper.child, day=paper.day).order_by('created_at').first()
    url = reverse('album:photo_file', args=[paper.photo.public_id]) if news_photo_ok(acc, paper.photo) else ''
    return {
        'headline': paper.headline,
        'body': [p for p in paper.body.split('\n') if p.strip()],
        'caption': paper.caption if url else '',
        'photo_url': url,
        'first': first.name if first else '',                 # 호외: 첫 순간이 있는 날
        'sent_at': timezone.localtime(paper.sent_at).strftime('%m.%d %H:%M') if paper.sent_at else '',
        'meals': None, 'then': None, 'series': None,          # 데이터 연결 전까지 숨김
    }


def day_count(acc, day):
    """그날 볼 수 있는 사진 수 (휴지통 빼고)"""
    return len(photos_by_day(acc, day, day).get(day, []))


def paper_numbers(acc, day):
    """오늘의 숫자 — 지금은 사진 수만 (수면 · 수유 · 내일 예보는 나은철 님 생활기록 · AI 예측 연결 뒤)
    ✍ 연결 예) {'label': '수면', 'value': '13시간', 'unit': ''} · {'label': '내일 예보', 'value': '오전 10시', 'unit': '쯤 졸림', 'ai': True}"""
    return [{'label': '오늘 사진', 'value': day_count(acc, day), 'unit': '장'}]


def news_records(acc, day):
    """그날 기록(글자만) → AI 초안 재료 · 사진 · 알레르기 · 식단 · 가족 이름은 넣지 않음"""
    from .models import DayMemo, FirstMoment
    from .news_draft import photo_moments
    first = FirstMoment.objects.filter(child=acc.child, day=day).order_by('created_at').first()
    memo = DayMemo.objects.filter(child=acc.child, day=day).values_list('text', flat=True).first()
    photos = [p for p in photos_by_day(acc, day, day).get(day, []) if p.review_status == 'pass']
    rows = [photo_row(p, acc, i) for i, p in enumerate(photos, start=1)]
    return {
        'first': first.name if first else '',
        'first_memo': first.memo if first else '',
        'memo': memo or '',
        'scenes': sorted({r[k] for r in rows for k in ('place_name', 'activity_name')} - {'미분류'}),
        'sleep': '', 'feed': 0,                               # ✍ 나은철 님 생활기록 연결 뒤
        'photo_count': len(rows),
        'photo_moments': photo_moments([p.detail_scores for p in photos]),   # 우리 서버 분석 (글자만)
    }


def news_latest(request):
    """가장 최근 신문으로 · 없으면 앨범 홈 (부모는 홈에서 '오늘 신문 만들기')"""
    from .access import album_access
    acc, go = album_access(request)
    if go:
        return go
    paper = news_papers(acc).last()
    return redirect('album:news', public_id=paper.public_id) if paper else redirect('album:home')


def news_make(request):
    """신문 만들기 (부모 · POST · day=YYYY-MM-DD) → 문장 틀 초안 + 그날 대표 사진(가족 모두 · 통과)으로 1부
    이미 있으면 그 신문으로 · 외부 AI 는 부모가 'AI 초안 만들기'를 누를 때만"""
    from django.utils import timezone
    from .access import album_access, parent_required
    from .models import Newspaper
    from .news_draft import build_facts, clean, template_draft
    acc, go = album_access(request)
    if go:
        return go
    parent_required(acc)
    if request.method != 'POST':
        return redirect('album:home')
    try:
        day = date.fromisoformat(request.POST.get('day', ''))
    except ValueError:
        raise Http404
    photos = photos_by_day(acc, day, day).get(day, [])
    if day > timezone.localdate() or not photos:
        raise Http404('사진이 있는 날만 신문을 만들 수 있어요')
    paper = Newspaper.objects.filter(child=acc.child, day=day).first()
    if paper is None:
        facts = build_facts(news_records(acc, day), acc.child.name)
        draft = clean(template_draft(facts), acc.child.name)
        best = next((p for p in photos if p.photo_group and p.photo_group.best_photo_id == p.photo_id
                     and p.visibility == 'family' and p.review_status == 'pass'), None)
        best = best or next((p for p in photos if p.visibility == 'family' and p.review_status == 'pass'), None)
        paper = Newspaper.objects.create(
            child=acc.child, day=day, headline=draft['headline'][:60], body='\n'.join(draft['body']),
            caption=draft['caption'][:60], photo=best, draft_source='template', created_by=acc.me)
    return redirect('album:news', public_id=paper.public_id)


# ─────────────────────────────────────────────
# A06 ⑧ 월별 신문 모아보기 · PDF  (주소: /album/news/month/2026-12/ · 부모만)
# ① 위 도구 줄(인쇄 안 됨): ‹ 신문으로 · 몇 부 · [PDF로 저장] (브라우저 인쇄 창 → 'PDF로 저장')
# ② 표지 1쪽: 아이 이름 일보 · 몇 월호 · 생후 며칠 ~ 며칠 · 차례 · 이달의 첫 순간
# ③ 신문 1부 = A4 1쪽 (날짜순 · 보낸 신문 + 아직 안 보낸 초안 모두 · 초안은 '초안' 표시)
# - 식단 칸은 넣지 않음 (PDF 는 밖으로 옮겨질 수 있어서 알레르기 · 반응 기록은 빼기)
# - 서버에서 PDF 를 만들지 않고 브라우저 인쇄로 저장 → 설치할 것 없음 · 한글 글꼴 그대로
# ─────────────────────────────────────────────
def news_month(request, ym):
    from .access import album_access
    from .models import FirstMoment
    try:
        y, m = (int(v) for v in ym.split('-'))
        first_day = date(y, m, 1)
    except ValueError:
        raise Http404('달이 올바르지 않아요')
    acc, go = album_access(request)
    if go:
        return go
    if not acc.is_parent:
        raise Http404                                          # 가족은 받은 신문만 (모아보기 · PDF 는 부모)
    rows = list(news_papers(acc).filter(day__year=y, day__month=m).select_related('photo'))
    if not rows:
        raise Http404('이 달은 신문이 없어요')

    birth = acc.child.birth_date
    papers = []
    for page, paper in enumerate(rows, start=2):             # 1쪽은 표지
        papers.append({
            'id': paper.public_id, 'day': paper.day, 'weekday': WEEKDAYS[paper.day.weekday()],
            'issue_no': (paper.day - birth).days,              # 호수 = 생후 일수 (A06 과 같게)
            'news': paper_view(paper, acc), 'page': page,
            'numbers': paper_numbers(acc, paper.day),          # 지난 신문이라 '내일 예보'는 없음
        })
    last = date(y, m, calendar.monthrange(y, m)[1])
    context = {
        'paper_name': f'{acc.child.name} 일보',
        'child_name': acc.child.name,
        'month': first_day,
        'papers': papers,
        'sent_count': sum(1 for p in papers if p['news']['sent_at']),
        'draft_count': sum(1 for p in papers if not p['news']['sent_at']),
        'photo_count': sum(len(v) for v in photos_by_day(acc, first_day, last).values()),   # 휴지통 사진 뺌
        'age_from': (rows[0].day - birth).days + 1,           # 생후 일수 (태어난 날 = 1일)
        'age_to': (rows[-1].day - birth).days + 1,
        'firsts': [{'name': f.name, 'day': f.day} for f in
                   FirstMoment.objects.filter(child=acc.child, day__year=y, day__month=m).order_by('day')],
        'total_pages': len(papers) + 1,
        'back_id': rows[-1].public_id,
    }
    return render_page(request, 'album/news_month.html', context, show_sidebar=False)


# ─────────────────────────────────────────────
# A06 오늘의 신문 (부모) · A06-1 신문 받아보기 (가족)  (주소: /album/news/<UUID>/)
# 같은 주소에서 부모는 고치기 · 사진 바꾸기 · 보내기, 가족은 읽기 전용 (보낸 신문만)
# ─────────────────────────────────────────────
def news_detail(request, public_id):
    from django.utils import timezone
    from .access import family_group
    from .models import FamilyMember
    paper, acc = news_for(request, public_id)
    day = paper.day
    is_family = not acc.is_parent
    edit_mode = request.GET.get('edit') == '1' and not is_family
    draft_key = f'{DRAFT_SESSION_KEY}_{public_id}'

    # 그날 사진 (사진 바꾸기 창: '가족 모두' · 검사 통과 사진만 고를 수 있음 → 가족이 못 보는 사진이 신문에 안 실림)
    photos = day_rows(acc, photos_by_day(acc, day, day).get(day, [])) if acc.is_parent else []
    for p in photos:
        p['is_best'] = paper.photo_id is not None and str(p['public_id']) == str(paper.photo.public_id)
        p['scope'] = '검사 중' if p['review_status'] != 'pass' else SCOPE_NAMES.get(p['visibility'], '')

    if request.method == 'POST':
        if is_family:
            raise Http404                                      # 가족은 고치기 · 보내기 불가
        go = request.POST.get('go')
        if go == 'draft':
            # AI 초안 만들기 → 글 고치기 화면에 채워서 보여 줌 (부모가 고친 뒤 '글 저장')
            draft, source = make_draft(news_records(acc, day), acc.child.name)
            request.session[draft_key] = {**draft, 'source': source}
            return redirect(reverse('album:news', args=[public_id]) + '?edit=1')
        draft = request.session.pop(draft_key, None)
        if go == 'save':
            headline = request.POST.get('headline', '').strip()[:60]
            body = [p.strip() for p in request.POST.get('body', '').replace('\r', '').split('\n') if p.strip()]
            if headline and body:
                paper.headline, paper.body = headline, '\n'.join(body)
                if draft:
                    paper.caption, paper.draft_source = draft.get('caption', '')[:60], draft.get('source', '')
                paper.save()
        elif go == 'photo':
            pick = next((p for p in photos if str(p['public_id']) == request.POST.get('photo') and not p['scope']), None)
            if pick:
                from .models import Photo
                paper.photo = Photo.objects.get(public_id=pick['public_id'])
                paper.save(update_fields=['photo'])
        elif go == 'send':
            # 보내기: 승인된 가족 중 '앨범 보기' 권한이 있는 사람이 받은 신문으로 봄
            # ✍ 알림은 이소윤 님 알림 앱 함수로 (팀 합친 뒤 연결)
            paper.sent_at = timezone.now()
            paper.save(update_fields=['sent_at'])
        return redirect('album:news', public_id=public_id)

    # AI 초안: 글 고치기 화면에서만 채움 · 그만두면(edit 없이 열면) 버림
    if edit_mode:
        draft = request.session.get(draft_key)
    else:
        draft = request.session.pop(draft_key, None) and None
    news = paper_view(paper, acc)
    if draft:
        news = {**news, 'headline': draft['headline'], 'body': draft['body'], 'caption': draft['caption']}

    # ⑧ 지난 · 다음 신문 (날짜 순 · 가족은 보낸 신문만)
    papers = list(news_papers(acc))
    i = next(k for k, p in enumerate(papers) if p.pk == paper.pk)
    prev_p = papers[i - 1] if i > 0 else None
    next_p = papers[i + 1] if i < len(papers) - 1 else None
    sent = [p for p in papers if p.sent_at]
    latest_sent = max(sent, key=lambda p: p.day) if sent else None
    month_list = [{'id': p.public_id, 'day': p.day, 'headline': p.headline,
                   'is_new': p is latest_sent, 'is_now': p.pk == paper.pk}
                  for p in reversed(papers) if (p.day.year, p.day.month) == (day.year, day.month)]
    family_count = FamilyMember.objects.filter(group=family_group(acc.child), status='ok', perm_album_view=True).count()
    owner = acc.child.member

    context = {
        'news': news,
        'paper_name': f'{acc.child.name} 일보',
        'day': day,
        'weekday': WEEKDAYS[day.weekday()],
        'issue_no': (day - acc.child.birth_date).days,         # 호수 = 생후 일수
        'numbers': paper_numbers(acc, day),
        'photos': photos,
        'prev': {'id': prev_p.public_id, 'day': prev_p.day, 'headline': prev_p.headline} if prev_p else None,
        'next': {'id': next_p.public_id, 'day': next_p.day} if next_p else None,
        'month_list': month_list,
        'edit_mode': edit_mode,
        'family_count': family_count,                         # 승인된 가족 수 (보내기 확인 창 · 함께 받은 가족)
        'news_id': public_id,
        # A06-1 (가족 화면)
        'is_family': is_family,
        'keep_q': '',
        'sender': owner.nickname if owner else '부모',
        'can_see_meals': not is_family or (acc.membership and acc.membership.perm_allergy_view),
        'meal_lock_text': MEAL_LOCK_TEXT,
        # AI 초안 (글 고치기 화면 위 안내 띠: 'ai' = AI 가 씀 · 'template' = 문장 틀로 씀)
        'draft_source': draft['source'] if draft else '',
    }
    return render_page(request, 'album/news_detail.html', context)
