# render: 템플릿(html)에 데이터를 채워서 완성된 화면으로 돌려주는 함수
from django.shortcuts import render, redirect
from django.conf import settings   # ALBUM_REASON_GPT (베스트 컷 이유 GPT 켜기 · 기본 꺼짐)
from django.urls import reverse   # 이름으로 주소 만들기 (초대 링크)
from django.http import Http404, FileResponse   # 없는 페이지(404) 알리기 · 파일 내려주기 (A04 저장)
from django.contrib.staticfiles import finders   # static 폴더 안 파일 찾기 (예시 저장 그림)

import calendar             # 달력 칸 만들기 (파이썬 기본 모듈)
import uuid                 # 예시 사진 주소용 UUID (실제는 Photo.public_id)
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
#       + 가족은 FamilyMember(status='approved', perm_album_view=True) 일 때만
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
    return render(request, template, {**BASE_CONTEXT, **sidebar_child(request), **base, **context})


def sidebar_child(request):
    """통합(임시 · 12/28): 오른쪽 아이 프로필 칸 (이소윤 님 base.html 이 children · child 를 씀)
    로그인 회원의 아이 목록 + 고른 아이 (home 과 같은 child.utils.get_selected_child) · 비로그인이면 빈 값"""
    member_id = request.session.get('session_id')
    if not member_id:
        return {}
    from child.utils import get_selected_child
    try:
        children, child = get_selected_child(request, member_id)
    except Http404:
        return {}
    from django.utils import timezone
    age_days = (timezone.localdate() - child.birth_date).days if child else None   # '생후 N일' (home 과 같은 계산)
    return {'children': children, 'child': child, 'age_days': age_days}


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
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) child = get_child(request) · today = timezone.localdate()  (지금 today 는 예시로 12/7 고정)
#   2) 오늘 베스트 컷: pg = PhotoGroup.objects.filter(child=child, group_date=today)
#          .annotate(n=Count('photos')).order_by('-n').select_related('best_photo').first()  ← 사진이 가장 많은 묶음
#      group = pg.photos.filter(deleted_at=None) 
#   3) 다른 컷 POST (부모만 · is_parent 아니면 403)
#      바꾸기:   chosen = group.get(public_id=request.POST['photo']) → pg.best_photo = chosen
#               pg.is_user_pick = True → pg.save(update_fields=['best_photo', 'is_user_pick'])
#      되돌리기: pg.is_user_pick = False → 베스트 컷 다시 계산 (ML 함수) → save()
#   4) 숫자: 오늘 사진 = visible_photos(...).filter(taken_at__date=today).count()
#           보는 가족 = FamilyMember.objects.filter(group__child=child, status='approved').count()
#   5) 정리할 사진 = Photo.objects.filter(child=child, review_status='flagged', deleted_at=None).count() (부모만)
#   6) 필름: 이번 달 PhotoGroup 의 best_photo 를 날짜별 1장씩 (6칸 + 나머지 '+N')
#   7) 첫 순간 도장 · 신문 카드: FirstMoment · Newspaper.objects.filter(child=child, day=today).first() → 없으면 None
#      (가족이면 sent_at 있는 신문만 · Newspaper 칸은 docs/claude/DB_관계도_1221.md)
def album_home(request):     # request: 브라우저가 보낸 요청 정보 (로그인한 사람 등)

    # 오늘의 신문 미리보기 (예시: 12/7 신문 → 실제는 Newspaper 모델에서 오늘 것)
    today = date(2026, 12, 7)

    # ①② 오늘의 베스트 컷 묶음 (다른 컷으로 바꾸기 창 #swap-best 에서 씀)
    photos = day_photos(request, today, EXAMPLE_PHOTOS.get((today.year, today.month), {}).get(today.day, 0))
    if not photos:
        # 예시 화면이 깨지지 않게: 그날 사진을 모두 휴지통에 보냈으면 휴지통 전 사진으로 보여 줌
        # (실제는 오늘 사진이 없으면 best=None → 카드 대신 '오늘 사진을 올려 보세요' 안내)
        photos = example_day_photos(today, EXAMPLE_PHOTOS.get((today.year, today.month), {}).get(today.day, 1), best_pick(request, today))
    best_photo, group = best_group(photos)
    if request.method == 'POST':
        # 'pick' = 고른 사진으로 바꾸기 · 'reset' = AI 가 고른 사진으로 되돌리기 (부모만 · 모델 연결 후 권한 확인)
        if request.POST.get('action') == 'reset':
            set_best_pick(request, today, None)
        else:
            chosen = next((p for p in group if str(p['public_id']) == request.POST.get('photo')), None)
            if chosen:                                   # 같은 묶음 사진만 받음 (다른 묶음 · 틀린 값은 무시)
                set_best_pick(request, today, chosen['no'])
        return redirect('album:home')
    news = EXAMPLE_NEWS.get(today)
    news_card = None
    if news:
        news_card = {
            'public_id': news_id(today),
            'extra': news.get('first'),                     # 호외 (첫 순간이 있는 날만)
            'paper_name': f'{EXAMPLE_CHILD_NAME}일보',
            'date': f'{today:%Y.%m.%d} {WEEKDAYS[today.weekday()]}',
            'issue_no': (today - EXAMPLE_BIRTH).days,       # 호수 = 생후 일수
            'headline': news['headline'],
            'lead': news['body'][0],
            'sent': bool(news.get('sent_at')),
        }

    # context: 템플릿에 넘길 데이터 묶음 (딕셔너리)
    # 템플릿에서는 {{ best.time }} 처럼 '이름.키' 로 꺼내 씀
    context = {
        # ①② 오늘의 베스트 컷 (오늘 사진을 비슷한 것끼리 묶고 그중 제일 잘 나온 한 장)
        # group_size: 그 묶음 사진 수 / image_url이 없으면 빈 사진 자리
        # group: 같이 묶인 사진 (창에서 고름) · is_user_pick: 부모가 직접 고른 사진인지
        'best': {'date': f'{today:%m.%d}', 'place': '거실에서' if best_photo['place'] == 'home' else '밖에서', 'time': best_photo['time'],
                 'activity_name': best_photo['activity_name'], 'group_size': len(group), 'image_url': None,
                 'is_user_pick': not best_photo['is_ai_best']},
        'best_group': group,
        # ③ 첫 순간 도장 (없는 날은 None → 도장이 안 보임)
        'first_moment': {'name': '첫 뒤집기', 'date': '12.07'},
        # ④ 오늘 숫자
        'stats': {'photos': 12, 'firsts': 1, 'family': 4},
        # ⑤ 오늘의 신문 미리보기 (신문이 없는 날은 None → 카드 안 보임)
        'news': news_card,
        # ⑥ 정리할 사진 (A08 확인이 필요한 사진으로)
        'cleanup': {'total': 4, 'scene': 3, 'check': 1},
        # ⑦ 이번 달 필름 (iso: A03-1 날짜별 보기 주소 · 6칸까지 보이고 나머지는 +N)
        'month': 12,
        'month_total': 55,
        'month_days': 10,
        'film': [
            {'date': '12.01', 'iso': '2026-12-01', 'image_url': None},
            {'date': '12.02', 'iso': '2026-12-02', 'image_url': None},
            {'date': '12.05', 'iso': '2026-12-05', 'image_url': None},
            {'date': '12.07', 'iso': '2026-12-07', 'image_url': None},
            {'date': '12.09', 'iso': '2026-12-09', 'image_url': None},
            {'date': '12.10', 'iso': '2026-12-10', 'image_url': None},
        ],
        'film_more': 49,      # 필름에 안 보인 나머지 사진 수 (55 - 6)
        # ⑧ 앨범 메뉴 (폴더 탭 · color: 탭 색 · icon: album/_icon.html 선 아이콘 이름)
        'tabs': [
            {'name': '달력', 'desc': '개월별로 보기', 'icon': 'calendar', 'color': 'blue', 'url': 'album:calendar'},
            {'name': '장면별', 'desc': '장소 · 활동', 'icon': 'scene', 'color': 'green', 'url': 'album:scenes'},
            {'name': '첫 순간', 'desc': '모아 보기', 'icon': 'first', 'color': 'pink', 'url': 'album:firsts'},
            {'name': '가족 공유', 'desc': '초대 · 권한', 'icon': 'family', 'color': 'purple', 'url': 'album:family'},
            {'name': '휴지통', 'desc': '30일 보관', 'icon': 'trash', 'color': 'peach', 'url': 'album:trash'},
        ],
    }
    # 템플릿 파일 위치: album/templates/ 아래의 album/album_home.html
    return render_page(request, 'album/album_home.html', context)


# ─────────────────────────────────────────────
# A02 사진 담기  (주소: /album/upload/)
# 지금은 예시 데이터로 화면 모양만 확인
# (실제 업로드 저장은 Photo 모델 연결 후 POST 처리로 추가)
# ─────────────────────────────────────────────
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 권한: 부모 또는 perm_album_upload=True 인 가족만 (아니면 403)
#   2) POST: files = request.FILES.getlist('photos') → 형식(jpg · png · heic) · 장당 10MB 검사
#      (heic 는 pillow-heif 를 설치해야 읽힘 · requirements-ai.txt · 없으면 heic 는 받지 않기)
#   3) 사진마다
#      - file_hash(SHA-256) 가 이미 있으면 건너뛰고 '이미 있는 사진이에요' (12/21 중복 사진 규칙)
#      - EXIF 촬영일 → taken_at (없으면 None) · GPS 지운 사본만 저장 · 512px thumbnail
#      - Photo.objects.create(child=child, uploader=me, image=…, visibility=고른 범위,
#                             review_status='checking', file_hash=…, dhash=…)
#        가족이 올리면 visibility = 그 가족의 side (paternal / maternal) 로 자동
#   4) 뒤에서 (백그라운드) · 함수는 album/ml/pipeline.py (12/24 · DB 는 안 건드림 → 아래 저장 코드는 직접)
#      예시 (사진 한 장 올릴 때 · 요청 안에서)
#        from django.core.files.base import ContentFile
#        from django.utils import timezone
#        from album.ml import pipeline
#        data = f.read()
#        got = pipeline.prepare(data)
#        if got is None: 실패 목록에 넣고 continue                 # 못 읽는 파일 → '사진을 읽지 못했어요'
#        if Photo.objects.filter(child=child, file_hash=got['file_hash'], deleted_at=None).exists(): continue   # 이미 있는 사진
#        photo = Photo(child=child, uploader=me, visibility=…, review_status='checking',
#                      file_hash=got['file_hash'], dhash=got['dhash'],
#                      taken_at=timezone.make_aware(got['taken_at']) if got['taken_at'] else None)
#        photo.image.save(f'{photo.public_id}.jpg', ContentFile(got['image_bytes']), save=False)     # GPS 지운 사본
#        photo.thumbnail.save(f'{photo.public_id}.jpg', ContentFile(got['thumb_bytes']), save=False)
#        photo.save()
#      예시 (뒤에서 · 사진마다 1~2초)
#        r = pipeline.inspect(photo.image.read())
#        photo.review_status, photo.review_reason = r['review_status'], r['review_reason']   # 목욕 → flagged · exposure → A08
#        photo.face_score, photo.sharpness = r['face_score'], r['sharpness']
#        photo.save(update_fields=['review_status', 'review_reason', 'face_score', 'sharpness'])
#        if r['scene']:
#            PhotoTag.objects.update_or_create(photo=photo, kind='activity', is_auto=True,       # 다시 검사해도 한 줄
#                                              defaults={'code': r['scene'], 'confidence': r['scene_conf']})
#      예시 (뒤에서 · 그날 사진을 다시 묶기 · 아이 + 날짜마다)
#        day = timezone.localtime(photo.shown_date()).date()            # DB 시간은 UTC → 한국 날짜로 (아니면 0~9시 사진이 전날로)
#        ps = [p for p in Photo.objects.filter(child=child, deleted_at=None)
#              if timezone.localtime(p.shown_date()).date() == day]
#        from album.ml import detail
#        w = detail.weights_for(AlbumSetting.of_child(child).bestcut_moments or None)   # 부모가 고른 순간 (A03-1 · 없으면 기본)
#        groups = pipeline.group_day([{'key': str(p.public_id), 'data': p.image.path, 'taken_at': p.taken_at} for p in ps], weights=w)
#        for k, s in ((k, s) for g in groups for k, s in g['scores'].items()):     # 세부 점수 저장 → 기준을 바꿔도 사진을 다시 안 읽음
#            Photo.objects.filter(public_id=k).update(detail_scores=s['detail'])
#        by_key = {str(p.public_id): p for p in ps}
#        → 부모가 직접 고른 묶음(is_user_pick=True)은 그대로 둠: 그 묶음 사진은 다시 묶지 않고 빼기
#          (새 사진이 그 묶음과 같은 묶음으로 나오면 → 그 PhotoGroup 에 photo_group 만 연결 · best_photo 는 그대로)
#        → 그날 자동 묶음(is_user_pick=False)은 지우고 groups 로 새로 만들기
#            PhotoGroup.objects.filter(child=child, group_date=day, is_user_pick=False).delete()   # 사진의 photo_group 은 SET_NULL
#            for g in groups:
#                pg = PhotoGroup.objects.create(child=child, group_date=day, best_photo=by_key[g['best']])
#                Photo.objects.filter(public_id__in=g['keys']).update(photo_group=pg)
#                if g['close']:     # 1 · 2등이 비슷 → 선정 이유 (7단계 · album/ml/reason.py)
#                    from album.ml import reason
#                    consent = AlbumSetting.of_child(child).ai_photo_consent        # 12/24 models.py 에 칸 있음
#                    one = lambda k: dict(g['scores'][k], key=k, data=by_key[k].image.path,
#                                         review_status=by_key[k].review_status,    # 꼭 넣기: 통과한 사진만 · 목욕(exposure)은
#                                         review_reason=by_key[k].review_reason)    #   동의해도 밖으로 안 보냄 (reason.can_send)
#                    r = reason.best_reason(one(g['best']), one(g['second']), consent=consent, weights=g['weights'])   # 동의 없으면 밖으로 안 보냄
#                    pg.best_photo = by_key[r['best']]; pg.best_reason = r['reason']; pg.save()
#      뒤에서 돌리는 방법: 처음엔 threading.Thread(target=…, daemon=True).start() 로 간단히 (서버가 꺼지면 멈춤)
#                         → 남은 'checking' 사진은 관리 명령으로 다시 돌리기 (설계 미정)
#   5) need_consent: AlbumSetting.of_child(child).ai_photo_consent_at is None  (한 번도 안 고른 부모만 · 거절도 다시 안 물음)
#      저장은 photo_consent 의 ✍ (그룹 주인 · 부모만)
#   6) 진행 상태(states)는 실제로는 브라우저 JS 가 올리면서 바꿈 (지금 예시 값)
def photo_upload(request):

    # 사진별 상태 예시: done(완료) · uploading(올리는 중) · wait(대기) · fail(실패)
    states = ['done'] * 8 + ['uploading', 'uploading', 'fail', 'wait']
    items = [{'state': s} for s in states]

    # 숫자 계산 (리스트에서 상태별 개수 세기)
    total = len(items)
    done_count = states.count('done')
    fail_count = states.count('fail')

    context = {
        'items': items,
        'total': total,
        'done_count': done_count,
        'fail_count': fail_count,
        'percent': done_count * 100 // total,   # 진행 막대 길이 (%)
        # 베스트 컷 이유 AI 동의를 아직 안 골랐으면 True → 동의 카드 (지금은 세션 임시 저장 · photo_consent)
        # 12/24: GPT 선정 이유는 기본 꺼짐 (settings.ALBUM_REASON_GPT) → 꺼져 있으면 동의 카드도 안 보임
        'need_consent': getattr(settings, 'ALBUM_REASON_GPT', False) and 'ai_photo_consent' not in request.session,
        'is_parent': True,       # 부모만 공개 범위 칩이 보임 (가족은 자기 그룹으로 자동)
        'sides': SIDES,
        # 다 올린 뒤 갈 날짜별 보기 (예시: 사진 있는 가장 최근 날 → 실제는 오늘)
        'done_day': max(date(y, m, d) for (y, m), days in EXAMPLE_PHOTOS.items()
                        for d in days if date(y, m, d) <= date.today()).isoformat(),
    }
    return render_page(request, 'album/photo_upload.html', context)


# ─────────────────────────────────────────────
# A02 베스트 컷 이유 AI 동의 (주소: /album/upload/consent/ · POST 만)
# 동의 카드의 '좋아요' / '괜찮아요' → 저장 → 사진 담기로 돌아감
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 그룹 주인(부모)만: group = child.family_group · if group.owner != member: 403
#   2) 세션 대신 DB 에 저장 (12/24 models.py 에 칸 넣음):
#        group.ai_photo_consent = (choice == 'yes')
#        group.ai_photo_consent_at = timezone.now()            # 동의 · 거절한 때 (거절도 '물어봤음' 기록)
#        group.save(update_fields=['ai_photo_consent', 'ai_photo_consent_at'])
#   3) photo_upload 의 need_consent → group.ai_photo_consent_at is None (한 번도 안 고름)
#   4) 사진 올릴 때 reason.best_reason(..., consent=group.ai_photo_consent)
def photo_consent(request):
    if request.method == 'POST':
        choice = request.POST.get('consent')
        if choice in ('yes', 'no'):
            request.session['ai_photo_consent'] = (choice == 'yes')     # 지금은 화면 확인용 임시 저장
    return redirect('album:upload')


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


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 (is_parent 아니면 403)
#   2) items = Photo.objects.filter(child=child, review_status='flagged', deleted_at=None).order_by('-uploaded_at')
#      reason = photo.review_reason (REVIEW_REASONS 의 키: no_face · exposure · blurry)
#   3) 버튼 POST (사진 public_id 로 찾기)
#      공유하기  → review_status='pass'
#      나만 보기 → visibility='private', review_status='pass'
#      지우기    → deleted_at=timezone.now(), deleted_by=me  (휴지통 30일)
#   4) '나중에'(later) 칸은 지금 모델에 없음 → 필요하면 Photo 에 칸 추가 (설계 미정)
def photo_review(request):
    # 걸린 사진 예시 3장 (later=True: 전에 '나중에'를 누른 사진)
    photos = [
        {'reason': 'exposure', 'date': '12.07 19:05', 'uploader': '서아 엄마', 'later': False},
        {'reason': 'no_face', 'date': '12.07 16:20', 'uploader': '외할머니', 'later': True},
        {'reason': 'blurry', 'date': '12.06 10:41', 'uploader': '서아 아빠', 'later': False},
    ]

    # 코드 → 쉬운 말 붙이기
    for p in photos:
        p['reason_title'], p['reason_text'] = REVIEW_REASONS[p['reason']]

    # 주소의 ?n=2 처럼 몇 번째 사진을 볼지 (없거나 잘못되면 1번)
    try:
        current_no = int(request.GET.get('n', 1))
    except ValueError:
        current_no = 1
    if not 1 <= current_no <= len(photos):
        current_no = 1

    context = {
        'items': photos,
        'current_no': current_no,
        'current': photos[current_no - 1],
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
# 예시: 아이 생년월일
EXAMPLE_BIRTH = date(2026, 8, 25)

# 예시 사진 데이터: {(연, 월): {일: 장수}}
EXAMPLE_PHOTOS = {
    (2026, 11): {3: 4, 8: 6, 12: 2, 18: 7, 22: 3, 29: 5},
    (2026, 12): {1: 3, 2: 5, 5: 9, 7: 12, 9: 3, 10: 7, 13: 4, 15: 6, 16: 2},
}
# 예시 첫 순간: {(연, 월, 일): 이름}
EXAMPLE_FIRSTS = {
    (2026, 11, 18): '첫 옹알이',
    (2026, 12, 7): '첫 뒤집기',
    (2026, 12, 15): '첫 소리 내 웃기',
}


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


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) birth = child.birth_date (children 앱 칸 이름 확인)  ← EXAMPLE_BIRTH 자리
#   2) 날짜별 장수 (EXAMPLE_PHOTOS 자리, 모양 {(연, 월): {일: 장수}} 그대로 만들면 아래 코드는 안 바꿔도 됨)
#      rows = visible_photos(me, child)
#             .annotate(d=TruncDate(Coalesce('taken_at', 'uploaded_at')))
#             .values('d').annotate(n=Count('photo_id'))
#      for r in rows: photos.setdefault((r['d'].year, r['d'].month), {})[r['d'].day] = r['n']
#   3) 첫 순간 (EXAMPLE_FIRSTS 자리): 첫 순간 표 (설계 미정)
def album_calendar(request):
    """
    주 단위로 이어지는 달력: 위아래로 넘기면 11월 → 12월 → 1월이 이어서 보임
    - 서버: 태어난 달 ~ 다음 달까지 '주' 목록 + 달마다 요약 데이터를 한 번에 넘김
    - 화면(JS): 지금 보이는 주의 달을 찾아서 위쪽 달 · 요약을 바꿔 끼움
    """
    today = date.today()
    birth = EXAMPLE_BIRTH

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
                'count': EXAMPLE_PHOTOS.get((day.year, day.month), {}).get(day.day, 0),
                'first': EXAMPLE_FIRSTS.get((day.year, day.month, day.day)),   # ④ 첫 순간 도장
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
        photos = EXAMPLE_PHOTOS.get((my, mm), {})
        firsts = [{'date': f'{fm}.{fd:02d}', 'name': name}
                  for (fy, fm, fd), name in sorted(EXAMPLE_FIRSTS.items()) if (fy, fm) == (my, mm)]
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

# 예시 하루 메모 (아이 1명 · 하루 1개)
EXAMPLE_MEMOS = {
    date(2026, 12, 7): '처음으로 혼자 뒤집었어요! 외할머니도 영상 통화로 같이 봤어요.',
}
# 예시: 확인이 필요한 사진 수 (A08 에 있는 사진)
EXAMPLE_REVIEW = {date(2026, 12, 7): 1}


# ✍ 모델 연결 후 이 함수는 지움 → visible_photos(...).filter(taken_at__date=day).order_by('taken_at')
#   화면이 쓰는 키: public_id · time · place/activity(+_name) · uploader · is_mine · is_best · is_ai_best
#   place · activity = 장면 분류 결과 → Photo 에 scene_place · scene_activity 칸 필요 (설계 미정)
#   is_best = (photo == photo.photo_group.best_photo) · is_ai_best 는 is_user_pick=False 일 때의 best_photo
def example_day_photos(day, count, pick=None):
    """그날 예시 사진 만들기 (시간순) — 모델 연결 후 DB 조회로 바꿈
    pick: 부모가 고른 대표 사진 번호 (예) 3 · None 이면 AI 가 고른 사진이 대표)"""
    pattern = [
        ('08:05', 'home', 'meal', '엄마'), ('09:12', 'home', 'meal', '엄마'),
        ('10:30', 'home', 'play', '아빠'), ('11:48', 'home', 'sleep', '엄마'),
        ('13:40', 'home', 'play', '엄마'), ('14:15', 'out', 'etc', '외할머니'),
        ('15:02', 'out', 'play', '엄마'), ('16:25', 'out', 'etc', '아빠'),
        ('17:30', 'home', 'meal', '엄마'), ('18:10', 'home', 'play', '외할머니'),
        ('19:40', 'home', 'etc', '엄마'), ('20:30', 'home', 'sleep', '아빠'),
    ]
    photos = []
    for no, (time, place, act, who) in enumerate(pattern[:count], start=1):
        photos.append({
            # 예시용 고정 UUID (같은 날 · 같은 번호면 항상 같은 값) → 실제는 Photo.public_id
            'public_id': uuid.uuid5(uuid.NAMESPACE_URL, f'haruana-example/{day.isoformat()}/{no}'),
            'no': no, 'time': time,
            'place': place, 'place_name': PLACES[place],
            'activity': act, 'activity_name': ACTIVITIES[act],
            'uploader': who, 'is_mine': who == '엄마',   # 내가 올린 사진엔 이름 표시 안 함
            'is_best': False,       # 지금 대표 (PhotoGroup.best_photo 자리)
            'is_ai_best': False,    # AI 가 고른 사진 (부모가 바꿔도 'AI 추천' 표시는 남김)
        })
    if photos:
        photos[min(4, len(photos) - 1)]['is_ai_best'] = True   # 예시: 5번째를 AI 베스트 컷으로
        chosen = next((p for p in photos if p['no'] == pick), None)
        (chosen or photos[min(4, len(photos) - 1)])['is_best'] = True
    return photos


# ─────────────────────────────────────────────
# 베스트 컷 바꾸기 (A01 '다른 컷으로 바꾸기' 창 · A04 '이 사진을 대표로')
# - 부모가 고른 사진은 PhotoGroup.best_photo + is_user_pick=True (다음 자동 계산에도 그대로)
# - 'AI가 고른 사진으로 되돌리기' → is_user_pick=False 로 다시 AI 가 고름
# - 모델 전까지는 세션에 날짜별 번호로 둠 (예) {'2026-12-07': 3})
# ─────────────────────────────────────────────
BEST_SESSION_KEY = 'album_best'


# ✍ 모델 연결 후 best_pick · set_best_pick · day_photos 는 지움 (세션 대신 PhotoGroup.best_photo · is_user_pick)
def best_pick(request, day):
    """그날 부모가 고른 대표 사진 번호 (없으면 None)"""
    return request.session.get(BEST_SESSION_KEY, {}).get(day.isoformat())


def set_best_pick(request, day, no):
    """그날 대표 사진 번호 저장 (no=None 이면 지워서 AI 사진으로 되돌림)"""
    picks = request.session.get(BEST_SESSION_KEY, {})
    if no is None:
        picks.pop(day.isoformat(), None)
    else:
        picks[day.isoformat()] = no
    request.session[BEST_SESSION_KEY] = picks


def day_photos(request, day, count):
    """그날 사진 + 부모가 고른 대표 반영 (A01 · A03-1 · A04 · A06 · A10 · A11 이 같이 씀)
    휴지통에 있거나 완전히 지운 사진은 빼고 돌려줌 (예) 12장 중 2장 휴지통 → 10장)"""
    photos = example_day_photos(day, count, best_pick(request, day))
    hidden = hidden_ids(request)
    if hidden:
        photos = [p for p in photos if str(p['public_id']) not in hidden]
        # 대표 사진이 휴지통에 가면 → AI 가 고른 사진 → 그것도 없으면 첫 사진이 대표
        if photos and not any(p['is_best'] for p in photos):
            (next((p for p in photos if p['is_ai_best']), photos[0]))['is_best'] = True
    return photos


# ─────────────────────────────────────────────
# A12 휴지통 (세션 임시 저장)
# - 휴지통에 간 사진은 30일 보관 (12/22 결정 · 전에는 7일) → 그동안 다른 화면(홈 · 날짜별 · 장면별 · 상세 · 신문)에서 안 보임
# - 30일이 지나거나 '바로 지우기' → 완전히 지움 (되살릴 수 없음)
# - 세션 모양
#   album_trash: [{'id': 사진 public_id, 'day': '2026-12-05', 'no': 그날 몇 번째, 'deleted': '2026-12-15', 'by': '엄마'}]
#   album_gone : ['사진 public_id', ...]   ← 완전히 지운 사진 (예시 데이터라 실제 파일은 없음)
# ─────────────────────────────────────────────
TRASH_SESSION_KEY = 'album_trash'
GONE_SESSION_KEY = 'album_gone'
TRASH_MSG_KEY = 'album_trash_msg'    # 알림 한 줄 (예) '3장 되살렸어요' · 한 번 보여 주고 지움
TRASH_KEEP_DAYS = 30                 # 보관 일수 (12/22 한 달로 · 예: 12/1 에 지우면 12/31 에 완전히 지워짐) · purge_trash 명령도 이 값을 씀

# 예시 휴지통: (사진 날짜, 그날 몇 번째, 며칠 전에 지웠나, 지운 사람)
#   대표 사진(5번째) · 첫 순간 사진은 일부러 넣지 않음
EXAMPLE_TRASH = [
    (date(2026, 11, 8), 2, 29, '아빠'), (date(2026, 11, 8), 3, 29, '아빠'),   # 12/22 보관 30일 → '내일 지워져요' 예시
    (date(2026, 12, 5), 2, 6, '엄마'), (date(2026, 12, 5), 3, 6, '엄마'), (date(2026, 12, 5), 4, 6, '엄마'),
    (date(2026, 12, 7), 8, 2, '엄마'), (date(2026, 12, 7), 9, 2, '엄마'),
    (date(2026, 12, 2), 1, 1, '아빠'),
    (date(2026, 12, 10), 6, 0, '엄마'),
]


# ✍ 모델 연결 후 trash_rows · trash_save · hidden_ids · trash_add 는 지움
#   → Photo 의 deleted_at(휴지통에 넣은 때) · deleted_by 칸으로
#     휴지통 목록 = Photo.objects.filter(child=child, deleted_at__isnull=False)
#     다른 화면   = visible_photos(...) 안에서 .filter(deleted_at=None) 로 한 번에 빼기
def trash_rows(request):
    """휴지통 목록 (처음이면 예시로 채움) — 날짜는 'YYYY-MM-DD' 글자"""
    rows = request.session.get(TRASH_SESSION_KEY)
    if rows is None:
        today = date.today()
        rows = []
        for day, no, ago, who in EXAMPLE_TRASH:
            if day > today:
                continue
            count = EXAMPLE_PHOTOS[(day.year, day.month)][day.day]
            photo = example_day_photos(day, count)[no - 1]
            rows.append({'id': str(photo['public_id']), 'day': day.isoformat(), 'no': no,
                         'deleted': (today - timedelta(days=ago)).isoformat(), 'by': who})
    return rows


def trash_save(request, rows):
    request.session[TRASH_SESSION_KEY] = rows


def hidden_ids(request):
    """다른 화면에서 뺄 사진 id (휴지통 + 완전히 지운 사진)"""
    return {r['id'] for r in trash_rows(request)} | set(request.session.get(GONE_SESSION_KEY, []))


def trash_add(request, day, photos, by='엄마'):
    """사진을 휴지통으로 (by: 지운 사람 이름 자리 · 실제는 me) → 넣은 장수"""
    rows = trash_rows(request)
    have = {r['id'] for r in rows}
    today = date.today().isoformat()
    added = 0
    for p in photos:
        if str(p['public_id']) not in have:
            rows.append({'id': str(p['public_id']), 'day': day.isoformat(), 'no': p['no'],
                         'deleted': today, 'by': by})
            added += 1
    trash_save(request, rows)
    return added


def best_group(photos):
    """대표 사진과 같이 묶인 사진 (예시: 같은 활동끼리 한 묶음 · 실제는 PhotoGroup)"""
    best = next(p for p in photos if p['is_best'])
    return best, [p for p in photos if p['activity'] == best['activity']]


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 사진 없는 날 404: visible_photos(...).filter(taken_at__date=day).exists() 가 False 면
#   2) photos = 그날 사진 시간순 (example_day_photos 자리 · 위 키 모양 그대로 dict 로 만들거나 템플릿을 모델 칸에 맞춤)
#   3) 이전 · 다음 날: 사진 있는 날만 → .dates('taken_at', 'day') 로 날짜 목록
#   4) 하루 메모 (ALB-008): DayMemo(child, day, text) 표 (12/22 확정) · 부모만 저장 (can_edit_memo = is_parent)
#      DayMemo.objects.update_or_create(child=child, day=day, defaults={'text': text, 'written_by': me})
#      빈 글자로 저장하면 지우기: DayMemo.objects.filter(child=child, day=day).delete()
#   5) 확인 필요 수: Photo.objects.filter(child=child, review_status='flagged', taken_at__date=day).count() (부모만)
#   6) 여러 장 고르기 POST (공개 범위 · 휴지통): 부모만 · 고른 public_id 목록으로 update()
#      휴지통: Photo.objects.filter(child=child, taken_at__date=day, public_id__in=request.POST.getlist('photos'),
#                                   deleted_at=None).update(deleted_at=timezone.now(), deleted_by=me)
#      (가족이 고르면 자기가 올린 사진만: .filter(uploader=me) 더 붙이기)
def album_day(request, day):
    # 주소의 날짜 읽기 (잘못된 날짜면 404)
    try:
        day = date.fromisoformat(day)
    except ValueError:
        raise Http404('날짜가 올바르지 않아요')

    count = EXAMPLE_PHOTOS.get((day.year, day.month), {}).get(day.day, 0)
    if count == 0 or day > date.today():
        raise Http404('이 날은 사진이 없어요')   # 사진 없는 날은 달력에서 누를 수 없음

    birth = EXAMPLE_BIRTH
    photos = day_photos(request, day, count)

    # ⑥ 여러 장 고르기 → '휴지통으로' (부모만 · 그날 사진만 받음 · 틀린 값은 무시)
    if request.method == 'POST' and request.POST.get('trash') == '1':
        picked = set(request.POST.getlist('photos'))
        chosen = [p for p in photos if str(p['public_id']) in picked]
        if chosen:
            n = trash_add(request, day, chosen)
            request.session[TRASH_MSG_KEY] = f'{n}장을 휴지통으로 보냈어요. {TRASH_KEEP_DAYS}일 안에는 되살릴 수 있어요.'
            return redirect('album:trash')
        return redirect(reverse('album:day', args=[day.isoformat()]) + '?select=1')

    # 그날 사진을 모두 휴지통에 보냈으면 → 달력으로
    if not photos:
        return redirect('album:calendar')

    # ① 사진 있는 이전 · 다음 날 (빈 날 · 사진을 모두 휴지통에 보낸 날은 건너뜀)
    photo_days = sorted(
        date(y, m, d)
        for (y, m), days in EXAMPLE_PHOTOS.items()
        for d, n in days.items()
        if date(y, m, d) <= date.today()
        and (date(y, m, d) == day or day_photos(request, date(y, m, d), n))
    )
    idx = photo_days.index(day)
    prev_day = photo_days[idx - 1] if idx > 0 else None
    next_day = photo_days[idx + 1] if idx < len(photo_days) - 1 else None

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

    weekday = '월화수목금토일'[day.weekday()]
    context = {
        'day': day,
        'day_label': f'{day.month}월 {day.day}일 {weekday}요일',
        'day_age': (day - birth).days + 1,           # 그날의 생후 일수 (태어난 날 = 1일 · 통합(임시): 오른쪽 프로필의 age_days 와 이름 겹침 피함)
        'calendar_ym': f'{day.year}-{day.month:02d}',
        'prev_day': prev_day,
        'next_day': next_day,
        'memo': EXAMPLE_MEMOS.get(day, ''),          # ② 하루 메모
        'can_edit_memo': True,                       # 부모만 True (가족은 읽기만)
        'review_count': EXAMPLE_REVIEW.get(day, 0),  # ③ 확인 필요
        'scenes': scenes,
        'scene': scene,
        'photos': shown,
        'total': len(photos),
        'current': current,
        'places': PLACES,
        'activities': ACTIVITIES,
        # 여러 장 고르기: ?select=1 이면 썸네일에 체크박스 + 아래 막대 (부모만)
        'is_parent': True,
        'select_mode': request.GET.get('select') == '1',
        'sides': SIDES,
        **moment_context(request),                   # 베스트 고르는 기준 모달 (부모만)
    }
    return render_page(request, 'album/album_day.html', context)


# ─────────────────────────────────────────────
# A03-1 '베스트 고르는 기준' (보고 싶은 순간 · 12/24)
# - 부모가 13개 중 3개까지, 누른 순서대로 고름 (1번이 가장 중요 · album/ml/moments.py)
# - 안 고르면 웃는 얼굴 + 눈 맞춤 · '기본으로' 누르면 처음 값
# - 지금은 세션에 임시 저장 (화면 확인용)
# ─────────────────────────────────────────────
BEST_MOMENTS_KEY = 'best_moments'


def picked_moments(request):
    """고른 순간 (순서대로) · 없으면 기본값

    ✍ 직접 쓸 부분: 세션 대신 가족 그룹에 저장된 값 읽기
        # 통합(임시 · 12/28): AlbumSetting.bestcut_moments (album/models.py)
        group = AlbumSetting.of_child(child)   # 통합(임시): album.AlbumSetting
        return M.clean(group.bestcut_moments) or list(M.DEFAULT_MOMENTS)
    """
    return M.clean(request.session.get(BEST_MOMENTS_KEY, [])) or list(M.DEFAULT_MOMENTS)


def moment_context(request):
    """모달에 쓸 값: 두 줄 · 칸마다 순서(rank) · 폴라로이드에 붙일 목록"""
    picked = picked_moments(request)
    rows = [{'title': title, 'items': [{'code': c, 'name': M.MOMENTS[c][0], 'sub': M.MOMENTS[c][2],
                                         'rank': picked.index(c) + 1 if c in picked else 0} for c in codes]}
            for title, codes in M.MOMENT_ROWS]
    return {'moment_rows': rows, 'max_moments': M.MAX_MOMENTS,
            'moment_order': ','.join(picked),
            'moment_picked': [{'code': c, 'name': M.MOMENTS[c][0], 'rank': i + 1} for i, c in enumerate(picked)],
            'moment_default': ' · '.join(M.MOMENTS[c][0] for c in M.DEFAULT_MOMENTS)}


def best_moments(request):
    """POST: 고른 순간 저장 → 그 날짜 화면으로 · '기본으로'는 지우기 · GET 은 그냥 돌아감

    ✍ 직접 쓸 부분
      1) 부모만 (그룹 주인 아니면 403)
            if not FamilyGroup.objects.filter(child=child, owner=request.user).exists():
                return HttpResponseForbidden()
      2) 세션 대신 그룹에 저장
            group.bestcut_moments = [] if request.POST.get('reset') else picked
            group.save(update_fields=['bestcut_moments'])
      3) 베스트 다시 고르기 (직접 고른 묶음 is_user_pick 은 빼고 · 사진 많으면 백그라운드로)
            # models.py (직접): Photo.detail_scores = models.JSONField(null=True, blank=True)  ← 올릴 때 detail.scores 저장
            from album.ml import detail
            w = detail.weights_for(group.bestcut_moments or None)
            for g in PhotoGroup.objects.filter(child=child, is_user_pick=False):
                members = [{'key': p.pk, 'detail': p.detail_scores or {}} for p in g.photos.filter(deleted_at=None)]
                if len(members) < 2 or not any(m['detail'] for m in members): continue   # 세부 점수 없는 묶음(예전 사진 · 얼굴 없음)은 그대로 (reviewer)
                r = detail.pick(members, w)
                g.best_photo_id = r['best']; g.save(update_fields=['best_photo'])
                # 선정 이유도 새 가중치로: detail.reason(best, second, r['weights']) → g.best_reason
    """
    try:
        back = reverse('album:day', args=[date.fromisoformat(request.POST.get('day', '')).isoformat()])
    except ValueError:
        back = reverse('album:calendar')       # 날짜가 틀리면 달력으로
    if request.method == 'POST':
        if request.POST.get('reset'):
            request.session.pop(BEST_MOMENTS_KEY, None)
        else:
            checked = [v for v in dict.fromkeys(request.POST.getlist('moment')) if v in M.MOMENTS]   # 체크된 칸이 기준 (reviewer)
            order = [c for c in request.POST.get('order', '').split(',') if c in checked]      # 누른 순서 (화면 JS)
            picked = M.clean(order + [c for c in checked if c not in order])                 # JS 가 없으면 칸 순서
            if picked:
                request.session[BEST_MOMENTS_KEY] = picked
            else:
                request.session.pop(BEST_MOMENTS_KEY, None)         # 하나도 안 고름 → 기본값
    return redirect(back)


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


# ✍ 모델 연결 후 이 함수는 지움 → visible_photos(me, child) 를 그대로 씀
#   날짜 · 시간이 필요하면 .annotate(shown=Coalesce('taken_at', 'uploaded_at')).order_by('-shown')
def example_all_photos(request):
    """예시: 사진 있는 날 전체를 최근 날짜부터 (그날 안에서는 시간순) — 오늘 이후 날짜는 뺌"""
    photos = []
    days = sorted(
        (date(y, m, d), n)
        for (y, m), month in EXAMPLE_PHOTOS.items()
        for d, n in month.items()
        if date(y, m, d) <= date.today()
    )
    for day, count in reversed(days):
        for p in day_photos(request, day, count):
            photos.append({**p, 'day': day})
    return photos


def scene_choice(value, choices):
    """주소의 값이 맞는 코드인지 확인 (예) 'meal' → 'meal' · 'abc' → 'all' · 없음 → None)"""
    if value is None:
        return None
    return value if value in choices else 'all'


# ✍ 직접 쓸 부분 (모델 연결 후)
#   0) models.py 에 PhotoTag 먼저 (작업현황 메모: photo · kind(place/activity/first) · code · is_auto · confidence · edited)
#   1) child = get_child(request) · photos = visible_photos(me, child)
#   2) 거르기:  if place != 'all': photos = photos.filter(tags__kind='place', tags__code=place)
#              if act != 'all':   photos = photos.filter(tags__kind='activity', tags__code=act)
#      (두 번 filter 하면 '외출이면서 식사' 인 사진만 남음 · .distinct() 붙이기)
#   3) 폴더 장수: PhotoTag.objects.filter(photo__in=다른 쪽만 거른 사진, kind='place')
#                 .values('code').annotate(n=Count('photo', distinct=True))   ← 쿼리 2번(장소 · 활동)
#      폴더 최근 날짜: 같은 쿼리에 .annotate(last=Max('photo__taken_at'))
#   4) 30장씩: from django.core.paginator import Paginator
#              page = Paginator(photos.order_by('-taken_at'), SCENE_PAGE_SIZE).get_page(request.GET.get('page'))
#   5) 베스트 표시: is_best = photo.photo_group 의 best_photo 가 이 사진인지
#      (best_ids = set(PhotoGroup.objects.filter(child=child).values_list('best_photo', flat=True)))
def album_scenes(request):
    birth = EXAMPLE_BIRTH
    photos = example_all_photos(request)

    # ① 고른 장소 · 활동 (all = 안 고름)
    place = scene_choice(request.GET.get('place'), PLACES)
    act = scene_choice(request.GET.get('act'), ACTIVITIES)

    def count_in(key, code, rows):
        return sum(1 for p in rows if p[key] == code)

    # 처음 들어옴: 사진이 가장 많은 폴더 하나를 자동으로 (예) 집 41장이 가장 많으면 place=home)
    if place is None and act is None:
        folders = [('place', c, count_in('place', c, photos)) for c in PLACES]
        folders += [('activity', c, count_in('activity', c, photos)) for c in ACTIVITIES]
        kind, code, _ = max(folders, key=lambda f: f[2])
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
FIRSTS_SESSION_KEY = 'album_firsts'     # 세션에 저장하는 첫 순간 목록
FIRSTS_MSG_KEY = 'album_firsts_msg'     # 저장 · 오류 알림 한 줄 (한 번 보여 주고 지움)
FIRST_NAME_MAX = 20                     # 이름 글자 수 (예) '첫 소리 내 웃기' 8자
FIRST_MEMO_MAX = 100                    # 메모 글자 수 (하루 메모와 같게)
# 이름 칩: 누르면 이름 칸에 들어감 (기록용 이름일 뿐 · '몇 개월엔 해야 한다' 같은 기준은 넣지 않음)
FIRST_NAME_CHIPS = ['첫 옹알이', '첫 뒤집기', '첫 소리 내 웃기', '첫 이유식', '첫 외출', '첫 이', '첫 걸음', '첫 말']
# 폴라로이드 기울기 (도) — 카드 순서대로 돌려 씀
FIRST_TILTS = [-1.5, 1.2, -0.8, 1.0, -1.2, 0.8]

# 예시 첫 순간 (photo: 그날 몇 번째 사진인지 · None = 사진 없이 남김)
EXAMPLE_FIRST_MOMENTS = [
    {'day': date(2026, 11, 18), 'name': '첫 옹알이', 'memo': '', 'by': '엄마', 'photo': 5},
    {'day': date(2026, 11, 29), 'name': '첫 외출 산책', 'memo': '동네 공원 한 바퀴', 'by': '외할머니', 'photo': None},
    {'day': date(2026, 12, 7), 'name': '첫 뒤집기',
     'memo': '처음으로 혼자 뒤집었어요! 외할머니도 영상 통화로 같이 봤어요.', 'by': '엄마', 'photo': 5},
    {'day': date(2026, 12, 15), 'name': '첫 소리 내 웃기', 'memo': '아빠가 까꿍 하니까 소리 내서 웃었어요.', 'by': '아빠', 'photo': 5},
]


# ✍ 모델 연결 후 이 함수 3개는 지움 → FirstMoment.objects.filter(child=child).order_by('day')
def firsts_all(request):
    """세션의 첫 순간 목록 (처음이면 예시로 채움) — 날짜는 'YYYY-MM-DD' 글자로 저장"""
    rows = request.session.get(FIRSTS_SESSION_KEY)
    if rows is None:
        rows = []
        for f in EXAMPLE_FIRST_MOMENTS:
            photo = ''
            if f['photo']:
                count = EXAMPLE_PHOTOS[(f['day'].year, f['day'].month)][f['day'].day]
                photo = str(example_day_photos(f['day'], count)[f['photo'] - 1]['public_id'])
            rows.append({
                'id': str(uuid.uuid5(uuid.NAMESPACE_URL, f"haruana-example-first/{f['day']}")),
                'day': f['day'].isoformat(), 'name': f['name'], 'memo': f['memo'],
                'by': f['by'], 'photo': photo,
            })
    return rows


def firsts_save(request, rows):
    request.session[FIRSTS_SESSION_KEY] = sorted(rows, key=lambda r: r['day'])


def recent_photos(request, limit=12):
    """창에서 고를 최근 사진 (예) 12장 · 최근 날짜부터"""
    return example_all_photos(request)[:limit]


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


# ✍ 직접 쓸 부분 (모델 연결 후)
#   0) models.py: 사진 없는 첫 순간도 남기려면 PhotoTag(사진에 붙는 태그) 로는 안 됨 → FirstMoment 표 따로
#        public_id(UUID) · child(FK) · photo(FK, null=True, on_delete=SET_NULL) · name(20) · day(DateField)
#        · memo(100, blank) · created_by(FK member.Member) · created_at
#      (PhotoTag 의 kind 'first' 는 빼거나, 장면 태그만 쓰기)
#   1) child = get_child(request) · birth = child.birth_date · today = timezone.localdate()
#   2) 목록: firsts = FirstMoment.objects.filter(child=child).select_related('photo', 'created_by').order_by('day')
#      사진이 휴지통에 가면 카드엔 사진 없이 보이게: photo.deleted_at 이 있으면 photo 없음으로
#   3) 남기기 · 고치기 · 지우기 POST: 부모만 (가족은 보기만 · is_parent 아니면 403)
#      남기기: photo = visible_photos(...).filter(public_id=request.POST.get('photo')).first()  ← 없으면 None
#              FirstMoment.objects.create(child=child, photo=photo, created_by=me, **값)
#      고치기: fm = get_object_or_404(FirstMoment, public_id=..., child=child) → 값 넣고 save()
#      지우기: fm.delete()  (사진은 그대로 · 첫 순간 표시만 없어짐)
#   4) 신문 호외: 첫 순간이 있는 날의 신문(Newspaper.day == fm.day) 이 있으면 링크
#   5) A03 달력 도장 · A06 호외도 EXAMPLE_FIRSTS 대신 FirstMoment 를 읽게 바꾸기
def album_firsts(request):
    birth = EXAMPLE_BIRTH
    today = date.today()
    rows = firsts_all(request)

    # 남기기 · 고치기 · 지우기 (POST → 저장 → 같은 화면으로 다시 GET)
    if request.method == 'POST':
        action = request.POST.get('action')
        target = request.POST.get('id', '')
        msg = ''
        if action == 'delete':
            before = len(rows)
            rows = [r for r in rows if r['id'] != target]
            msg = '첫 순간을 지웠어요. 사진은 앨범에 그대로 있어요.' if len(rows) < before else ''
        elif action in ('add', 'edit'):
            values, error = check_first(request.POST, birth, today)
            if error:
                request.session[FIRSTS_MSG_KEY] = {'text': error, 'is_error': True}
                # 오류면 그 창을 다시 열어 둠 (예) #add-first · #edit-<id>)
                anchor = '#add-first' if action == 'add' else f'#edit-{target}'
                return redirect(reverse('album:firsts') + anchor)
            if action == 'add':
                photo = request.POST.get('photo', '')
                ok_ids = {str(p['public_id']) for p in recent_photos(request)}
                rows.append({
                    'id': str(uuid.uuid4()), **values, 'by': '엄마',   # 예시: 로그인한 사람 이름 자리
                    'photo': photo if photo in ok_ids else '',       # 목록에 없는 값이면 사진 없이
                })
                msg = f"첫 순간을 남겼어요: {values['name']}"
            else:
                for r in rows:
                    if r['id'] == target:
                        r.update(values)
                        msg = '고쳤어요.'
                if not msg:   # 없는 id (이미 지운 첫 순간 등) → 알림만
                    request.session[FIRSTS_MSG_KEY] = {'text': '찾을 수 없는 첫 순간이에요.', 'is_error': False}
        if msg:
            firsts_save(request, rows)
            request.session[FIRSTS_MSG_KEY] = {'text': msg, 'is_error': False}
        return redirect('album:firsts')

    # ② 성장 자: 0일 ~ 오늘 생후 일수를 0 ~ 100% 로
    total = max((today - birth).days + 1, 1)                      # 오늘 생후 일수 (예) 119
    months = int((total - 1) // 30.4)                              # 지난 개월 수 (예) 3
    ticks = [{'label': f'{m}개월', 'x': round(m * 30.4 / total * 100, 1)} for m in range(months + 1)]

    firsts = []
    hidden = hidden_ids(request)
    last_x, lift = None, False
    for no, r in enumerate(sorted(rows, key=lambda r: r['day']), start=1):
        day = date.fromisoformat(r['day'])
        age = (day - birth).days + 1
        x = round(age / total * 100, 1)
        # 가까운 번호끼리 겹치지 않게 위 · 아래로 엇갈림 (예) 12% 안에 붙어 있으면 번갈아 올림 · 390 화면 기준)
        lift = (not lift) if last_x is not None and x - last_x < 12 else False
        last_x = x
        firsts.append({
            **r, 'no': no, 'date': day, 'age_days': age, 'x': x, 'lift': lift,
            'photo': '' if r['photo'] in hidden else r['photo'],   # 사진이 휴지통에 가면 사진 없이 보임
            'news_id': news_id(day) if day in EXAMPLE_NEWS else None,
        })
    for i, f in enumerate(reversed(firsts)):   # 벽은 최근 것부터
        f['tilt'] = FIRST_TILTS[i % len(FIRST_TILTS)]
    if firsts:
        firsts[-1]['is_new'] = True

    context = {
        'child_name': EXAMPLE_CHILD_NAME,
        'today_age': total,
        'ticks': ticks,
        'pins': firsts,                        # 자: 오래된 것부터
        'wall': list(reversed(firsts)),        # 벽: 최근 것부터
        'recent': recent_photos(request),
        'chips': FIRST_NAME_CHIPS,
        'birth': birth,
        'today': today,
        'name_max': FIRST_NAME_MAX,
        'memo_max': FIRST_MEMO_MAX,
        'message': request.session.pop(FIRSTS_MSG_KEY, None),
        'can_edit': True,                      # 부모만 True (가족은 보기만)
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
def album_trash(request):
    today = date.today()
    rows = trash_rows(request)

    # 보관 일수가 지난 사진 → 완전히 지움으로 옮김 (실제는 관리 명령이 매일 지움)
    keep, gone = [], request.session.get(GONE_SESSION_KEY, [])
    for r in rows:
        if (date.fromisoformat(r['deleted']) + timedelta(days=TRASH_KEEP_DAYS) - today).days <= 0:
            gone.append(r['id'])
        else:
            keep.append(r)
    if len(keep) != len(rows):
        rows = keep
        trash_save(request, rows)
        request.session[GONE_SESSION_KEY] = gone

    # 되살리기 · 바로 지우기 (POST → 저장 → 같은 화면으로 다시 GET)
    if request.method == 'POST':
        action = request.POST.get('action')
        picked = set(request.POST.getlist('photo')) & {r['id'] for r in rows}   # 휴지통에 있는 것만 받음
        if picked and action in ('restore', 'delete'):
            rows = [r for r in rows if r['id'] not in picked]
            trash_save(request, rows)
            if action == 'restore':
                msg = f'{len(picked)}장 되살렸어요. 앨범에 다시 보여요.'
            else:
                request.session[GONE_SESSION_KEY] = gone + sorted(picked)
                msg = f'{len(picked)}장을 완전히 지웠어요.'
            request.session[TRASH_MSG_KEY] = msg
        return redirect('album:trash')

    # 남은 날짜별로 묶기 (적게 남은 것부터) · 묶음 안은 사진 날짜 → 시간순
    groups = {}
    for r in rows:
        day = date.fromisoformat(r['day'])
        count = EXAMPLE_PHOTOS[(day.year, day.month)][day.day]
        photo = example_day_photos(day, count)[r['no'] - 1]
        left = (date.fromisoformat(r['deleted']) + timedelta(days=TRASH_KEEP_DAYS) - today).days
        groups.setdefault(left, []).append({
            'id': r['id'], 'day': day, 'time': photo['time'],
            'by': r['by'], 'is_mine': r['by'] == '엄마',   # 다른 가족이 지운 사진엔 이름 표시
        })
    trash = [{
        'left': left,
        'title': '내일 지워져요' if left == 1 else f'{left}일 남음',
        'is_soon': left == 1,
        'photos': sorted(items, key=lambda p: (p['day'], p['time'])),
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

# 예시 성장 기록 (실제는 팀 공통 growth_measurement 테이블)
EXAMPLE_GROWTH = [
    {'date': date(2026, 11, 16), 'height': 63.1, 'weight': 6.8},
    {'date': date(2026, 11, 30), 'height': 64.8, 'weight': 7.1},
    {'date': date(2026, 12, 14), 'height': 67.4, 'weight': 7.9},
]
# 공개 범위의 친가 · 외가 칩 (그룹은 아이 1명당 1개, 가족마다 side 칸으로 구분)
# 값은 Photo.visibility 코드와 같게: family / paternal / maternal / private
SIDES = [{'code': 'paternal', 'name': '친가'}, {'code': 'maternal', 'name': '외가'}]


# ✍ 모델 연결 후 이 함수는 지움 → get_object_or_404(visible_photos(me, child), public_id=public_id)
def find_example_photo(request, public_id):
    """UUID 로 예시 사진 찾기 → (날짜, 그날 사진 목록, 그 사진). 없으면 None"""
    for (y, m), days in EXAMPLE_PHOTOS.items():
        for d, count in days.items():
            day = date(y, m, d)
            if day > date.today():
                continue
            photos = day_photos(request, day, count)
            for p in photos:
                if p['public_id'] == public_id:
                    return day, photos, p
    return None


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) photo = get_object_or_404(visible_photos(me, child), public_id=public_id)  ← 볼 수 없는 사진도 404
#   2) '이 사진을 대표로' POST (부모만): pg = photo.photo_group
#      pg.best_photo = photo · pg.is_user_pick = True → pg.save(update_fields=['best_photo', 'is_user_pick'])
#   3) 같은 날 앞뒤: 그날 사진을 시간순 list 로 → index 로 prev · next
#   4) 같이 묶인 사진: photo.photo_group.photos.filter(deleted_at=None) · group_best = photo.photo_group.best_photo
#   5) best_reason: PhotoGroup.best_reason (점수 차가 작을 때 비전 API 가 채운 쉬운 말, 없으면 기본 문구)
#   6) 성장: 팀 공통 성장 기록 표 (나은철님) 에서 사진 날짜와 가까운 1개 (30일 넘으면 None)
#   7) 공개 범위 POST (부모만): photo.visibility = 'family' | 'paternal' | 'maternal' | 'private'
#      휴지통 POST (올린 본인 · 부모만): deleted_at=timezone.now(), deleted_by=me
#        예) photo.deleted_at = timezone.now(); photo.deleted_by = me
#            photo.save(update_fields=['deleted_at', 'deleted_by'])
#        그 사진이 묶음 대표(best_photo)였으면 → 대표 다시 계산 (is_user_pick=False)
#   8) can_download · can_trash = (photo.uploader == me) or is_parent
def photo_detail(request, public_id):
    found = find_example_photo(request, public_id)
    if found is None:
        raise Http404('사진을 찾을 수 없어요')
    day, photos, photo = found

    # ⑤ '이 사진을 대표로' (부모만 · 같은 날 사진만) → 세션에 고른 번호 · 앨범 홈 · 달력 · 신문에도 반영
    if request.method == 'POST' and request.POST.get('make_best') == str(photo['public_id']):
        set_best_pick(request, day, photo['no'])
        request.session['album_msg'] = '이 사진을 대표로 바꿨어요. 앨범 홈 · 달력에도 보여요.'
        return redirect('album:photo', public_id=photo['public_id'])

    # ⑥ 휴지통으로 (올린 본인 · 부모만) → 휴지통 화면으로 (30일 안에는 되살릴 수 있음)
    if request.method == 'POST' and request.POST.get('trash') == str(photo['public_id']):
        trash_add(request, day, [photo])
        request.session[TRASH_MSG_KEY] = f'사진 1장을 휴지통으로 보냈어요. {TRASH_KEEP_DAYS}일 안에는 되살릴 수 있어요.'
        return redirect('album:trash')

    # ① 같은 날 이전 · 다음 사진 (촬영 시간순)
    i = photos.index(photo)
    prev_photo = photos[i - 1] if i > 0 else None
    next_photo = photos[i + 1] if i < len(photos) - 1 else None

    # ④ 그 무렵 성장: 사진 날짜와 가장 가까운 기록 1개 (30일 넘게 떨어지면 안 보여줌)
    growth = min(EXAMPLE_GROWTH, key=lambda g: abs((g['date'] - day).days))
    if abs((growth['date'] - day).days) > 30:
        growth = None

    # ⑤ 같이 묶인 사진: 예시로 '같은 활동' 사진을 한 묶음으로 봄
    group = [p for p in photos if p['activity'] == photo['activity']]
    group_best = next((p for p in group if p['is_best']), None) or next((p for p in group if p['is_ai_best']), group[0])

    weekday = '월화수목금토일'[day.weekday()]
    context = {
        'photo': photo,
        'day': day,
        'day_label': f'{day.month}월 {day.day}일 {weekday}요일',
        'day_age': (day - EXAMPLE_BIRTH).days + 1,   # 통합(임시): 오른쪽 프로필의 age_days 와 이름 겹침 피함
        'index': i + 1,
        'total': len(photos),
        'prev_photo': prev_photo,
        'next_photo': next_photo,
        # ② 베스트 컷 이유 (점수 대신 쉬운 말, 대표 사진에만)
        'best_reason': '눈을 뜨고 웃는 얼굴이 제일 또렷해요' if photo['is_best'] else '',
        'growth': growth,
        'group': group,
        'group_best': group_best,
        'message': request.session.pop('album_msg', ''),
        # ⑥ 공개 범위: 가족 모두 / 친가만 / 외가만 / 나만 보기 (family / paternal / maternal / private)
        'visibility': 'family',
        'sides': SIDES,
        'is_parent': True,                         # 대표 바꾸기 · 공개 범위는 부모만
        'can_download': True,                      # 올린 본인 · 부모만 저장 버튼
        'can_trash': True,                         # 올린 본인 · 부모만 휴지통
    }
    return render_page(request, 'album/photo_detail.html', context)


# ─────────────────────────────────────────────
# A04 ⑥ 사진 저장  (주소: /album/photo/<public_id>/download/)
# - 누르면 사진 파일을 폰 · PC 로 내려받음 (외부 링크 공유 대신 파일로 간직)
# - 서버를 거쳐 내려줌 → 볼 수 있는 사람인지 확인 · /media/ 파일 주소는 화면에 안 드러남
# - 파일 이름: 아이 이름_날짜_시간.jpg  (예) 서아_2026-12-07_13-40.jpg
# - 지금은 실제 사진이 없어서 '예시 사진' 그림(static/album/example_download.jpg)을 내려줌
# ─────────────────────────────────────────────
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) photo = get_object_or_404(visible_photos(me, child), public_id=public_id, deleted_at=None)
#      ← 볼 수 없는 사진 · 휴지통 사진은 404
#   2) 권한: can_download = (photo.uploader == me) or is_parent(me, child)
#      (가족 권한에 '사진 저장' 스위치를 따로 둘 거면 FamilyMember.perm_ 칸 추가 · 지금은 설계 미정)
#      아니면 → raise PermissionDenied (403)
#   3) 원본(위치 정보 지운 사진) 내려주기:
#      taken = timezone.localtime(photo.taken_at or photo.uploaded_at)
#      name = f'{child.name}_{taken:%Y-%m-%d_%H-%M}{os.path.splitext(photo.image.name)[1]}'
#      return FileResponse(photo.image.open('rb'), as_attachment=True, filename=name)
#   4) 받은 기록은 남기지 않음 (12/21 결정)
def photo_download(request, public_id):
    found = find_example_photo(request, public_id)   # 없는 사진 · 휴지통 사진 → None
    if found is None:
        raise Http404('사진을 찾을 수 없어요')
    day, photos, photo = found
    can_download = True                              # 예시: 올린 본인 · 부모만 True (A04 화면과 같은 값)
    if not can_download:
        raise Http404   # 실제는 PermissionDenied (403)

    path = finders.find('album/example_download.jpg')   # 예시 그림 (실제는 photo.image)
    if path is None:
        raise Http404('예시 그림이 없어요')
    name = f"{EXAMPLE_CHILD_NAME}_{day.isoformat()}_{photo['time'].replace(':', '-')}.jpg"   # (예) 서아_2026-12-07_13-40.jpg
    return FileResponse(open(path, 'rb'), as_attachment=True, filename=name)


# ─────────────────────────────────────────────
# A05 가족 관리 (부모)  (주소: /album/family/)
# ① 초대 코드 (만료 시간 고르기 · 새로 만들면 이전 코드 막힘 · 원문은 만들 때 한 번만)
# ② 승인 기다리는 가족 (승인 · 거절)
# ③ 함께 보는 가족 (관계 · 친가/외가 · 승인일 · 마지막 방문 · 내보내기)
# ④ 가족별 권한 스위치 (누르면 바로 저장)   ⑤ 권한 기본값 안내
# 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: 부모(그룹 owner)만 들어올 수 있게 막기,
#  코드는 secrets.token_urlsafe 로 만들고 DB에는 해시만 저장)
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


EXAMPLE_GROUP_NAME = '서아네 가족'   # 예시 (실제는 FamilyGroup 이름)


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모(그룹 owner)만: group = get_object_or_404(FamilyGroup, child=child, owner=me)
#   (통합(임시 · 12/28): 가족 표는 family 앱 것 · from family.models import FamilyGroup, FamilyMember, InviteCode)
#   2) members = group.memberships.filter(status='approved').select_related('member', 'album_info')
#      pending = group.memberships.filter(status='pending')
#   3) 승인 POST: status='approved', approved_at=timezone.now(), perm_album_view=True (family 표는 승인 전 권한 False · 켜야 사진 보임)
#      거절: status='rejected' (→ 가족은 A09 에서 거절 안내)
#   4) 권한 스위치 POST: 받은 칸 이름이 PERMS 안에 있을 때만 setattr(fm, 칸이름, True/False)
#      → fm.save(update_fields=[칸이름])  (아무 칸이나 못 바꾸게 PERMS 로 거름)
#   5) 친가 · 외가 칩 POST: info = AlbumMemberInfo.objects.get_or_create(member=fm)[0] → info.side = 'paternal' | 'maternal' | 'other'
#   6) 새 초대 코드: raw = 'HARU-' + secrets.token_urlsafe(...) 모양으로 → group.invite_codes.update(is_active=False)
#      → InviteCode.objects.create(group=group, code_hash=hash_code(raw), is_active=True, expires_at=now + 고른 시간)
#        ← hash_code 는 album/invite_backend.py · family 표 is_active 기본값이 False 라 꼭 True
#      raw 는 이번 화면에서 한 번만 보여 줌 (DB 에는 해시만)
#   7) 내보내기 POST: status='removed' + 권한 4개 False (기록은 남김 · family 표 규칙: 승인 안 된 줄은 권한 False)
def family_manage(request):
    # 예시: 승인된 가족 (public_id 는 FamilyMember.public_id 자리)
    members = [
        {'id': 'm1', 'name': '박○○', 'relation': '외할머니', 'side': 'maternal',
         'approved': '11.02', 'last_seen': '오늘 09:40',
         'perm_album_view': True, 'perm_album_upload': True, 'perm_record_view': True, 'perm_allergy_view': True},
        {'id': 'm2', 'name': '윤○○', 'relation': '친할아버지', 'side': 'paternal',
         'approved': '11.05', 'last_seen': '어제',
         'perm_album_view': True, 'perm_album_upload': False, 'perm_record_view': False, 'perm_allergy_view': False},
        {'id': 'm3', 'name': '윤○○', 'relation': '친할머니', 'side': 'paternal',
         'approved': '11.05', 'last_seen': '3일 전',
         'perm_album_view': True, 'perm_album_upload': True, 'perm_record_view': False, 'perm_allergy_view': True},
        {'id': 'm4', 'name': '김○○', 'relation': '이모', 'side': 'maternal',
         'approved': '12.01', 'last_seen': '12.10',
         'perm_album_view': True, 'perm_album_upload': False, 'perm_record_view': False, 'perm_allergy_view': False},
    ]
    for m in members:
        m['perms'] = [{'field': f, 'name': n, 'on': m[f]} for f, n in PERMS]

    # 예시: 승인 기다리는 가족
    pending = [
        {'id': 'p1', 'name': '박○○', 'relation': '외할아버지', 'requested': '오늘 10:12'},
    ]

    # ① 초대 코드: ?new=1 이면 '방금 만든 코드' 화면 (원문은 이때 한 번만 보임)
    just_made = request.GET.get('new') == '1'
    new_code = 'HARU-7K2P-Q9' if just_made else None   # 예시 코드 (실제는 무작위)
    new_code_until = '12.18 21:00'
    # 초대 링크: 누르면 코드가 채워진 A07 이 열림 (전체 주소 https://…/album/join/?code=…)
    share_link = request.build_absolute_uri(
        reverse('album:join') + '?' + urlencode({'code': new_code})) if just_made else ''
    # 공유창(카톡 · 문자)에 같이 들어갈 문구
    share_text = f'[하루안아] {EXAMPLE_GROUP_NAME} 앨범에 초대해요. 링크를 눌러 주세요 ({new_code_until}까지)'
    context = {
        'group_name': '서아네 가족',
        'members': members,
        'pending': pending,
        'perm_names': [n for _, n in PERMS],
        'side_choices': SIDE_CHOICES,
        'expire_options': EXPIRE_OPTIONS,
        'active_code_until': '12.18 21:00',   # 지금 쓸 수 있는 코드의 만료 시각 (없으면 None)
        'just_made': just_made,
        'new_code': new_code,
        'new_code_until': new_code_until,
        'share_link': share_link,
        'share_text': share_text,
    }
    return render_page(request, 'album/family_manage.html', context)


# ─────────────────────────────────────────────
# A07 가족 참여  (주소: /album/join/?code=HARU-7K2P-Q9)
# ① 초대장 (맞는 코드일 때만 누가 초대했는지 보여줌)  ② 추천 코드 (링크로 오면 자동 채움)
# ③ 관계 고르기 (친가 · 외가 자동)
# ④ 회원가입 · 로그인은 팀 공통 화면에서 → 끝나면 이 화면으로 돌아와서 승인 요청
# ⑤ 승인 요청 (부모에게 알림 → A09 승인 대기)
# 지금은 예시 데이터로 화면 모양만 확인 (?login=1 이면 로그인한 뒤 돌아온 화면)
# (모델 연결 후: 다른 화면으로 가기 전에 코드 · 관계를 세션에 맡겨 두고, 돌아오면 꺼내서 채움
#  → FamilyInviteBackend().is_valid(code) 확인
#  → FamilyInviteBackend().create_pending(me, code, 관계) (pending + 친가/외가는 AlbumMemberInfo) → 부모 알림)
# ─────────────────────────────────────────────
# 팀 공통 회원가입 · 로그인 주소 (12/24 이소윤 님 member 앱 주소 · member/urls.py)
SIGNUP_URL = '/member/signup/'
LOGIN_URL = '/member/login/'
# ③ 자주 쓰는 관계 8개 (나머지는 직접 입력)
RELATION_CHIPS = ['외할머니', '외할아버지', '친할머니', '친할아버지', '이모', '고모', '삼촌', '외삼촌']
# 코드 틀림 제한: 5번 틀리면 10분 동안 막음
CODE_MAX_TRIES = 5

EXAMPLE_VALID_CODE = 'HARU-7K2P-Q9'


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 코드 확인: ic = FamilyInviteBackend()._usable(code)  ← album/invite_backend.py (12/24 · 해시 · 만료 확인까지)
#      → ic 가 있으면 'ok' (invite 의 from · group_name · until 도 ic 에서)
#   2) 틀린 횟수: cache 에 사용자(또는 IP)별 숫자 저장 → 5번이면 10분 막기 (CODE_MAX_TRIES)
#   3) logged_in = me is not None  (지금 ?login=1 예시 자리)
#   4) 승인 요청 POST: 로그인 · 코드 다시 확인 →
#      FamilyInviteBackend().create_pending(me, code, 관계)  ← 회원가입 화면과 같은 함수 (12/24 · 거절 · 내보냄 → 다시 'pending' · 승인된 사람은 그대로) → 부모 알림 (이소윤님 알림 앱)
def family_join(request):
    # 가입 · 로그인 화면에 다녀오는 동안 코드 · 관계를 세션에 맡겨 둠
    saved = request.session.get('album_join', {})
    code = (request.GET.get('code') or saved.get('code', '')).strip().upper()
    tries_left = CODE_MAX_TRIES   # 예시 (실제는 세션 · 캐시에 틀린 횟수 저장)

    # ② 코드 상태: empty(안 넣음) / ok(맞음) / wrong(틀림)
    if not code:
        code_state = 'empty'
    elif code == EXAMPLE_VALID_CODE:
        code_state = 'ok'
    else:
        code_state = 'wrong'
        tries_left -= 1

    # 초대 링크로 들어왔는지: 코드 칸에서 '확인'을 누르면 typed=1 이 붙음 → 없으면 링크(또는 돌아온 화면)
    # 링크로 맞는 코드가 왔으면 코드 칸은 접고 바로 관계 고르기부터
    from_link = code_state == 'ok' and request.GET.get('typed') != '1'

    # 예시: ?login=1 이면 로그인(또는 가입)을 마치고 돌아온 상태 (실제는 me is not None)
    logged_in = request.GET.get('login') == '1'

    # ④ 가입 · 로그인 뒤 돌아올 주소 (next) — 코드를 붙여서 돌아오면 다시 채워짐
    back = request.path + '?' + urlencode({'code': code, 'login': 1})
    signup_url = SIGNUP_URL + '?' + urlencode({'next': back})
    login_url = LOGIN_URL + '?' + urlencode({'next': back})

    if request.method == 'POST':
        go = request.POST.get('go')
        # ④ 회원가입 · 로그인 버튼: 고른 관계를 세션에 맡기고 팀 공통 화면으로 보냄
        if go in ('signup', 'login'):
            request.session['album_join'] = {
                'code': request.POST.get('code', '').strip().upper(),
                'relation': request.POST.get('relation', ''),
                'relation_text': request.POST.get('relation_text', '').strip()[:20],
            }
            return redirect(signup_url if go == 'signup' else login_url)
        # ⑤ 승인 요청 (모델 연결 후: 로그인 확인 → 코드 확인 → FamilyMember(status='pending') 만들기
        #    · 거절됐던 줄이 있으면 새로 만들지 않고 그 줄을 다시 'pending' 으로 (group+member 한 줄 규칙 때문)
        #    → 부모 알림 → 세션의 album_join 지우기)
        if go == 'request':
            request.session.pop('album_join', None)
            return redirect('album:wait')   # A09 승인 대기

    context = {
        'code': code,
        'code_state': code_state,
        'from_link': from_link,
        'tries_left': tries_left,
        # ① 초대장: 코드가 맞을 때만 (틀린 코드로 남의 가족 이름을 알 수 없게)
        'invite': {
            'from': '서아 엄마',
            'group_name': EXAMPLE_GROUP_NAME,
            'until': '12.18 21:00',
        } if code_state == 'ok' else None,
        'relation_chips': RELATION_CHIPS,
        'relation_side': RELATION_SIDE,   # 템플릿에서 json_script 로 JS 에 넘김 (친가 · 외가 안내)
        'picked_relation': saved.get('relation', ''),        # 돌아왔을 때 다시 골라 둠
        'picked_relation_text': saved.get('relation_text', ''),
        'logged_in': logged_in,
        'user_name': '박○○' if logged_in else '',
        'signup_url': signup_url,
        'login_url': login_url,
    }
    response = render_page(request, 'album/family_join.html', context, show_sidebar=False)
    # 주소에 코드가 있으니, 다른 사이트로 갈 때는 주소(Referer)를 넘기지 않음
    # (우리 사이트 안에서는 넘김 → 'no-referrer' 로 하면 Django CSRF 확인이 막혀서 403)
    response['Referrer-Policy'] = 'same-origin'
    return response


# ─────────────────────────────────────────────
# A09 승인 대기 (가족)  (주소: /album/wait/ — 번호 없이 로그인한 사람 기준으로 찾음)
# ① 승인 대기 상태  ② 알림 안내 (큰 글씨)  ③ 요청 내용 (보낸 사람 · 관계 · 받는 사람 · 보낸 시각)
# ④ 다시 확인하기 · 요청 취소 (확인 창)  — 권한 안내는 부모만 보는 A05 에만 둠
# 거절되면 같은 화면에서 안내 (이유는 보여주지 않음) → 새 코드 받아서 A07 로
# 지금은 예시 데이터 (?state=no 이면 거절된 화면)
# (모델 연결 후: FamilyMember.objects.filter(member=me).exclude(status='removed') 의 가장 최근 줄
#  → 'approved' 면 앨범 홈으로 · 없으면 A07 로 · 'pending' 동안 다른 앨범 화면은 이 화면으로 보냄)
# ─────────────────────────────────────────────
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) fm = FamilyMember.objects.filter(member=me).exclude(status='removed').order_by('-joined_at').first()
#      없으면 A07 로 · status='approved' 면 앨범 홈으로 · 'rejected' 면 거절 화면
#      (화면용 state 는 그대로 'no' / 'wait' → state = 'no' if fm.status == 'rejected' else 'wait')
#   2) 요청 취소 POST: status='pending' 인 내 줄만 delete()
def family_wait(request):
    state = 'no' if request.GET.get('state') == 'no' else 'wait'

    if request.method == 'POST':
        go = request.POST.get('go')
        if go == 'cancel':
            # 요청 취소 (모델 연결 후: 내 'wait' 줄 지우기 → 부모 화면의 승인 대기에서도 사라짐)
            return redirect('album:join')
        # 다시 확인하기: 상태를 다시 읽어서 'ok' 면 앨범 홈으로 (지금은 그대로 다시 보여줌)
        return redirect('album:wait')

    relation = '외할머니'
    side = RELATION_SIDE.get(relation, 'other')
    context = {
        'state': state,
        'req': {
            'from': '박○○',                     # 나 (가린 이름)
            'relation': relation,
            'side_name': dict(SIDE_CHOICES)[side],
            'to': '서아 엄마',                   # 그룹을 만든 부모
            'group_name': '서아네 가족',
            'sent_at': '12.17 11:20',           # FamilyMember.joined_at
        },
    }
    return render_page(request, 'album/family_wait.html', context, show_sidebar=False)


# ─────────────────────────────────────────────
# A06 오늘의 신문 (부모) · A06-1 신문 받아보기 (가족)
# (주소: /album/news/<UUID>/ — 같은 주소에서 부모는 고치기 · 보내기, 가족은 읽기 전용 · /album/news/ 는 가장 최근 신문으로)
# ※ 요구사항 정의서에서 '다음 버전 · 선택' 기능 → 지금은 화면 모양만, 기능은 필수 기능 뒤에 붙임
# ① 호외 띠: 첫 순간이 생긴 날만  ② 헤드라인 · 본문 · 오늘의 사진 (AI 초안 → 부모가 고침)
# ③ 오늘의 숫자: 수면 · 수유 (팀 생활기록) · 사진 수 · 내일 예보 (AI 예측)
# ④ 오늘의 식단 (알레르기 앱 reaction · 참고용)  ⑤ 그때 오늘 (1년 · 100일 · 한 달 전, 앞뒤 3일)
# ⑥ 연재 (같은 태그 사진을 날짜순 → '도전기')  ⑦ 아래 고정 버튼  ⑧ 지난 신문 · 월별 모아보기 PDF
# - 데이터가 없는 칸은 숨김
# - AI 초안을 만들 때 외부 AI 에는 글로 된 기록만 보냄 (사진은 보내지 않음)
# - 신문마다 UUID: 여러 가족에 속한 할머니 · 아이가 둘인 부모도 헷갈리지 않고, 알림 링크가 정확히 그 한 부로 감
# (모델 연결 후: Newspaper(public_id, child, day, headline, body, photo, caption, draft_source, sent_at …) — 12/22 확정 · 아이 + 날짜당 1부)
# ─────────────────────────────────────────────
def news_id(day):
    """예시 신문 UUID (같은 날이면 항상 같은 값) → 실제는 Newspaper.public_id"""
    return uuid.uuid5(uuid.NAMESPACE_URL, f'haruana-example-news/{day.isoformat()}')


EXAMPLE_CHILD_NAME = '서아'
# 예시 신문 4부 (날짜 순 · 사진이 있는 날만 신문이 생김)
EXAMPLE_NEWS = {
    date(2026, 12, 1): {
        'headline': '할머니가 오신 날, 서아는 하루 종일 방긋',
        'sent_at': '12.01 20:30',
        'body': ['외할머니가 오신 날, 서아는 낯가림도 없이 할머니 품에서 한참을 웃었다.'],
        'caption': '할머니 품에 안긴 서아 (사진 · 외할머니)',
        'numbers': {'sleep': '13시간 10분', 'feed': 8, 'tomorrow': '오후 1시'},
    },
    date(2026, 12, 5): {
        'headline': '목욕 대소동, 물장구 챔피언 등장',
        'body': ['저녁 목욕 시간, 서아는 두 발로 물을 힘껏 차며 욕실을 물바다로 만들었다.'],
        'caption': '물장구 직후의 서아 (사진 · 아빠)',
        'numbers': {'sleep': '12시간 40분', 'feed': 7, 'tomorrow': '오전 11시'},
    },
    date(2026, 12, 2): {
        'headline': '첫 이유식, 쌀미음 한 숟가락',
        'sent_at': '12.02 21:05',
        'body': ['서아가 처음으로 쌀미음을 먹었다. 첫 숟가락에 얼굴을 찡그렸지만 곧 입을 벌렸다.'],
        'caption': '첫 숟가락을 먹는 서아 (사진 · 엄마)',
        'numbers': {'sleep': '13시간', 'feed': 7, 'tomorrow': '오전 10시'},
        'meals': [{'name': '쌀미음', 'amount': '30 mL', 'new': True, 'reaction': '반응 없음'}],
    },
    date(2026, 12, 7): {
        'first': '첫 뒤집기',
        'headline': '서아, 드디어 혼자 뒤집다',
        'body': [
            '오후 3시 12분, 거실 매트 위에서 서아가 처음으로 혼자 몸을 뒤집었다. '
            '지켜보던 이모는 "숨도 못 쉬고 봤다"고 전했다.',
            '뒤집은 뒤에는 한참 고개를 들고 주변을 둘러봤다. 엄마가 손뼉을 치자 서아는 '
            '다시 한 번 뒤집기를 시도했지만, 이번에는 반쯤 돌다가 웃으며 멈췄다.',
            '오늘은 낮잠도 세 번이나 푹 잤다. 저녁에는 아빠가 퇴근하자마자 '
            '"뒤집기 다시 보여줘"라고 졸랐다는 후문이다.',
        ],
        'caption': '첫 뒤집기 직후의 서아 (사진 · 이모)',
        'numbers': {'sleep': '6시간 20분', 'feed': 7, 'tomorrow': '오전 10시'},
        'meals': [
            {'name': '쌀미음 · 애호박', 'amount': '60 mL', 'new': False, 'reaction': ''},
            {'name': '브로콜리', 'amount': '', 'new': True, 'reaction': '반응 없음'},
            {'name': '보리차', 'amount': '40 mL', 'new': False, 'reaction': ''},
        ],
        'then': {'label': '100일 전', 'day': date(2026, 8, 29),
                 'text': '처음으로 엄마 얼굴을 보고 웃은 날. 그때는 손바닥만 했는데, 오늘은 혼자 뒤집었어요.',
                 'by': '엄마'},
        'series': {'title': '뒤집기 도전기', 'items': [
            {'no': 1, 'day': '12.01', 'text': '옆으로 반쯤 돌기 성공'},
            {'no': 2, 'day': '12.04', 'text': '다리를 넘기다 다시 제자리'},
            {'no': 3, 'day': '12.07', 'text': '드디어 혼자 뒤집기 성공!'},
        ]},
        'sent_at': '12.07 21:10',
    },
}
WEEKDAYS = '월화수목금토일'


def find_example_news(public_id):
    for day in EXAMPLE_NEWS:
        if news_id(day) == public_id:
            return day
    return None


def news_latest(request):
    # 가장 최근 신문으로 (모델 연결 후: 지금 고른 아이의 최신 신문)
    return redirect('album:news', public_id=news_id(max(EXAMPLE_NEWS)))


# ─────────────────────────────────────────────
# A06 ⑧ 월별 신문 모아보기 · PDF  (주소: /album/news/month/2026-12/ · 부모만)
# ① 위 도구 줄(인쇄 안 됨): ‹ 신문으로 · 몇 부 · [PDF로 저장] (브라우저 인쇄 창 → 'PDF로 저장')
# ② 표지 1쪽: 아이 이름 일보 · 몇 월호 · 생후 며칠 ~ 며칠 · 차례 · 이달의 첫 순간
# ③ 신문 1부 = A4 1쪽 (날짜순 · 보낸 신문 + 아직 안 보낸 초안 모두 · 초안은 '초안' 표시)
# - 식단 칸은 넣지 않음 (PDF 는 밖으로 옮겨질 수 있어서 알레르기 · 반응 기록은 빼기)
# - 서버에서 PDF 를 만들지 않고 브라우저 인쇄로 저장 → 설치할 것 없음 · 한글 글꼴 그대로
# ─────────────────────────────────────────────
# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 권한: 부모만 (is_parent(me, child) 아니면 403) · 가족은 A06-1 받은 신문 목록만
#   2) 신문: Newspaper.objects.filter(child=child, day__year=y, day__month=m).order_by('day')
#      (Newspaper 칸: public_id, child, day, headline, body(문단은 \n), photo, caption, draft_source, sent_at · 12/22 확정)
#   3) 사진: paper.photo 가 비었거나 휴지통(deleted_at 있음)이면 사진 없이 (photo-empty 칸)
#   4) 오늘 사진 수: Photo.objects.filter(child=child, taken_at__date=day, deleted_at=None).count()
#   5) 첫 순간: FirstMoment.objects.filter(child=child, day__year=y, day__month=m).order_by('day')
def news_month(request, ym):
    try:
        y, m = (int(v) for v in ym.split('-'))
        first_day = date(y, m, 1)
    except ValueError:
        raise Http404('달이 올바르지 않아요')
    if request.GET.get('as') == 'family':
        raise Http404   # 가족은 못 봄 (실제는 403)

    days = sorted(d for d in EXAMPLE_NEWS if (d.year, d.month) == (y, m))
    if not days:
        raise Http404('이 달은 신문이 없어요')

    birth = EXAMPLE_BIRTH
    papers = []
    for page, d in enumerate(days, start=2):              # 1쪽은 표지
        news = EXAMPLE_NEWS[d]
        count = EXAMPLE_PHOTOS.get((d.year, d.month), {}).get(d.day, 0)
        papers.append({
            'id': news_id(d), 'day': d, 'weekday': WEEKDAYS[d.weekday()],
            'issue_no': (d - birth).days,                  # 호수 = 생후 일수 (A06 과 같게)
            'news': news, 'page': page,
            'numbers': [                                   # 지난 신문이라 '내일 예보'는 뺌
                {'label': '수면', 'value': news['numbers']['sleep'], 'unit': ''},
                {'label': '수유', 'value': news['numbers']['feed'], 'unit': '회'},
                {'label': '오늘 사진', 'value': len(day_photos(request, d, count)), 'unit': '장'},
            ],
        })

    firsts = [{'name': r['name'], 'day': date.fromisoformat(r['day'])}
              for r in firsts_all(request) if r['day'].startswith(f'{y:04d}-{m:02d}')]

    context = {
        'paper_name': f'{EXAMPLE_CHILD_NAME} 일보',
        'child_name': EXAMPLE_CHILD_NAME,
        'month': first_day,
        'papers': papers,
        'sent_count': sum(1 for p in papers if p['news'].get('sent_at')),
        'draft_count': sum(1 for p in papers if not p['news'].get('sent_at')),
        # 표지 '이달의 숫자' 사진 수 (휴지통 사진 뺌) → 모델 연결 후:
        #   Photo.objects.filter(child=child, taken_at__year=y, taken_at__month=m, deleted_at=None).count()
        'photo_count': sum(len(day_photos(request, date(y, m, dd), c))
                           for dd, c in EXAMPLE_PHOTOS.get((y, m), {}).items()),
        'age_from': (days[0] - birth).days + 1,           # 생후 일수 (태어난 날 = 1일)
        'age_to': (days[-1] - birth).days + 1,
        'firsts': sorted(firsts, key=lambda f: f['day']),
        'total_pages': len(papers) + 1,
        'back_id': news_id(days[-1]),
    }
    return render_page(request, 'album/news_month.html', context, show_sidebar=False)


# 예시: 사진 번호별 공개 범위 (나머지는 '가족 모두') → 실제는 Photo.visibility
EXAMPLE_PHOTO_SCOPE = {3: '나만 보기', 8: '나만 보기', 11: '친가만'}
# A06-1 식단을 가릴 때 문구 (알레르기 같은 의료 정보는 드러내지 않음)
MEAL_LOCK_TEXT = '식단은 서아 엄마가 열어 주면 볼 수 있어요'


# ─────────────────────────────────────────────
# A06 AI 초안 ('초안 만들기' 버튼 · album/news_draft.py)
# - 그날 글자 기록만 모아서 넘김 → 외부 AI 가 헤드라인 · 본문 · 사진 설명 초안 (실패하면 문장 틀)
# - 모델 전까지 초안은 세션에: news_draft_<신문 public_id> = {headline, body, caption, source}
# ─────────────────────────────────────────────
DRAFT_SESSION_KEY = 'news_draft'


# ✍ 직접 쓸 부분: EXAMPLE_… 대신 DB 조회
#   first      = FirstMoment.objects.filter(child=child, day=day).first()  → name · memo
#   memo       = DayMemo.objects.filter(child=child, day=day).values_list('text', flat=True).first()
#   photo_count = visible_photos(user, child).filter(taken_at__date=day).count()
#   sleep · feed = 나은철님 생활기록 앱에서 그날 합계 (함수 이름은 나은철님께 확인)
#   ※ 식단 · 알레르기는 넣지 않기 (외부로 안 보냄)
def news_records(request, day, news):
    """그날 기록(글자만) → AI 초안 재료"""
    first = next((f for f in EXAMPLE_FIRST_MOMENTS if f['day'] == day), None)
    count = EXAMPLE_PHOTOS.get((day.year, day.month), {}).get(day.day, 0)
    photos = day_photos(request, day, count)
    return {
        'first': first['name'] if first else news.get('first', ''),
        'first_memo': first['memo'] if first else '',
        'memo': EXAMPLE_MEMOS.get(day, ''),
        'scenes': sorted({p['place_name'] for p in photos} | {p['activity_name'] for p in photos}),
        'sleep': news['numbers']['sleep'],
        'feed': news['numbers']['feed'],
        'photo_count': len(photos),
        # 사진 속 모습 (우리 서버 분석 → 글자 · 사진은 안 보냄 · 12/24) · 지금 예시 값
        # ✍ DB 연결 뒤: news_draft.photo_moments([p.detail_scores for p in 그날 사진(deleted_at=None, review_status='pass')])
        'photo_moments': ['웃는 얼굴', '노는 모습'] if photos else [],
    }


# ✍ 직접 쓸 부분 (다음 버전 · 선택 기능이라 마지막에)
#   1) 신문 찾기: news = get_object_or_404(Newspaper, public_id=public_id, child=child)   (12/22 칸 확정)
#      만들기('신문 만들기'): Newspaper.objects.get_or_create(child=child, day=day, defaults={'created_by': me})
#      잠 · 수유 · 식단은 저장 안 함 → 볼 때마다 생활기록에서 계산 (news_records 와 같은 자리)
#   2) 부모 · 가족 구분: is_family = not is_parent(me, child) (지금 ?as=family 예시)
#      가족은 sent_at 있는 신문만 · 식단은 perm_allergy_view=True 일 때만
#   3) 사진 바꾸기: visibility='family' 인 사진만 받기 · 보내기: perm_album_view=True 가족에게 알림
#   4) AI 초안(go=draft): news_records 를 DB 조회로 바꾸고, 세션 대신 Newspaper 에 저장
#        news = Newspaper.objects.get(public_id=public_id, child=child)
#        news.headline, news.body, news.caption = d['headline'], '\n'.join(d['body']), d['caption']
#        news.draft_source = source; news.save()   # draft_source: 'ai' / 'template' · 초안 = sent_at 비어 있음
#      보내기: news.sent_at = timezone.now(); news.save() → 알림은 이소윤님 알림 앱 함수로
#      ※ 외부 AI 에는 글자 기록만 (사진 · 알레르기 · 식단 · 가족 이름 안 보냄) → album/news_draft.py
def news_detail(request, public_id):
    day = find_example_news(public_id)
    if day is None:
        raise Http404('신문을 찾을 수 없어요')   # 없는 신문 · 내 아이가 아닌 신문
    news = EXAMPLE_NEWS[day]

    # 부모면 A06 (고치기 · 보내기), 가족이면 A06-1 (읽기 전용) — 같은 주소, 같은 신문
    # 예시: ?as=family 이면 가족 화면 (실제는 FamilyGroup.parents / FamilyMember 로 판단)
    is_family = request.GET.get('as') == 'family'
    if is_family and not news.get('sent_at'):
        raise Http404('아직 보내지 않은 신문이에요')   # 가족은 보낸 신문만
    # A06-1 ③ 식단: '쉬는 재료' 권한(perm_allergy_view, 기본 켜짐)이 있는 가족만
    # 예시: ?perm=0 이면 부모가 끈 가족
    can_see_meals = not is_family or request.GET.get('perm') != '0'
    keep_q = '?' + urlencode({k: v for k, v in (('as', 'family'), ('perm', request.GET.get('perm')))
                              if v}) if is_family else ''   # 미리보기용: 신문을 넘겨도 가족 화면 유지

    # ⑧ 지난 · 다음 신문 (날짜 순 · 가족은 보낸 신문만)
    days = sorted(d for d in EXAMPLE_NEWS if not is_family or EXAMPLE_NEWS[d].get('sent_at'))
    i = days.index(day)
    prev_day = days[i - 1] if i > 0 else None
    next_day = days[i + 1] if i < len(days) - 1 else None
    latest_sent = max(d for d in EXAMPLE_NEWS if EXAMPLE_NEWS[d].get('sent_at'))
    month_list = [{'id': news_id(d), 'day': d, 'headline': EXAMPLE_NEWS[d]['headline'],
                   'is_new': d == latest_sent, 'is_now': d == day}
                  for d in reversed(days) if (d.year, d.month) == (day.year, day.month)]

    # 그날 사진 (사진 바꾸기 창: '가족 모두' 사진만 고를 수 있음 → 가족이 못 보는 사진이 신문에 실리지 않게)
    count = EXAMPLE_PHOTOS.get((day.year, day.month), {}).get(day.day, 0)
    photos = day_photos(request, day, count)
    for p in photos:
        p['scope'] = EXAMPLE_PHOTO_SCOPE.get(p['no'], '')

    edit_mode = request.GET.get('edit') == '1' and not is_family
    draft_key = f'{DRAFT_SESSION_KEY}_{public_id}'   # 모델 전 임시: 신문별 AI 초안
    if request.method == 'POST':
        if is_family:
            raise Http404   # 가족은 고치기 · 보내기 불가 (실제는 403)
        go = request.POST.get('go')
        if go == 'draft':
            # AI 초안 만들기 → 글 고치기 화면에 채워서 보여 줌 (부모가 고친 뒤 '글 저장')
            draft, source = make_draft(news_records(request, day, news), EXAMPLE_CHILD_NAME)
            request.session[draft_key] = {**draft, 'source': source}
            return redirect(reverse('album:news', args=[public_id]) + '?edit=1')
        request.session.pop(draft_key, None)   # 저장 · 보내기 하면 초안은 끝
        # 글 저장 · 사진 바꾸기 · 가족에게 보내기 (모델 연결 후 저장)
        # 사진 바꾸기: visibility='family' 사진만 받음
        # 보내기: 승인된 가족 중 '앨범 보기' 권한이 있는 사람에게만 → 알림
        return redirect('album:news', public_id=public_id)

    # AI 초안: 글 고치기 화면에서만 채움 · 그만두면(edit 없이 열면) 버림
    draft = None
    if edit_mode:
        draft = request.session.get(draft_key)
    else:
        request.session.pop(draft_key, None)
    if draft:
        news = {**news, 'headline': draft['headline'], 'body': draft['body'], 'caption': draft['caption']}

    numbers = news['numbers']
    context = {
        'news': news,
        'paper_name': f'{EXAMPLE_CHILD_NAME} 일보',
        'day': day,
        'weekday': WEEKDAYS[day.weekday()],
        'issue_no': (day - EXAMPLE_BIRTH).days,   # 호수 = 생후 일수
        'numbers': [
            {'label': '수면', 'value': numbers['sleep'], 'unit': ''},
            {'label': '수유', 'value': numbers['feed'], 'unit': '회'},
            {'label': '오늘 사진', 'value': len(photos), 'unit': '장'},   # 휴지통 사진은 빼고 셈
            {'label': '내일 예보', 'value': numbers['tomorrow'], 'unit': '쯤 졸림', 'ai': True},
        ],
        'photos': photos,
        'prev': {'id': news_id(prev_day), 'day': prev_day, 'headline': EXAMPLE_NEWS[prev_day]['headline']} if prev_day else None,
        'next': {'id': news_id(next_day), 'day': next_day} if next_day else None,
        'month_list': month_list,
        'edit_mode': edit_mode,
        'family_count': 4,   # 승인된 가족 수 (보내기 확인 창 · 함께 받은 가족)
        'news_id': public_id,
        # A06-1 (가족 화면)
        'is_family': is_family,
        'keep_q': keep_q,
        'sender': '서아 엄마',
        'can_see_meals': can_see_meals,
        'meal_lock_text': MEAL_LOCK_TEXT,
        # AI 초안 (글 고치기 화면 위 안내 띠: 'ai' = AI 가 씀 · 'template' = 문장 틀로 씀)
        'draft_source': draft['source'] if draft else '',
    }
    return render_page(request, 'album/news_detail.html', context)
