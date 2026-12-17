# render: 템플릿(html)에 데이터를 채워서 완성된 화면으로 돌려주는 함수
from django.shortcuts import render


# ─────────────────────────────────────────────
# A01 앨범 홈  (주소: /album/)
#
# 화면이 뜨는 순서
#   1) 브라우저가 /album/ 요청
#   2) babyproject/urls.py 가 'album/' 을 보고 album/urls.py 로 넘김
#   3) album/urls.py 가 '' (나머지 주소 없음) 을 보고 이 함수를 부름
#   4) 이 함수가 context(데이터)를 템플릿에 넘겨서 화면 완성
#
# 지금은 모델이 없어서 예시 데이터로 화면 모양만 확인
# (Photo · PhotoGroup 모델을 만든 뒤 DB에서 꺼내 오도록 바꿈)
# ─────────────────────────────────────────────
def album_home(request):     # request: 브라우저가 보낸 요청 정보 (로그인한 사람 등)

    # context: 템플릿에 넘길 데이터 묶음 (딕셔너리)
    # 템플릿에서는 {{ best.date }} 처럼 '이름.키' 로 꺼내 씀
    context = {
        # ① 오늘의 베스트 컷 3장 (비슷한 사진 묶음마다 1장)
        # group_size: 그 묶음에 들어 있는 사진 수 / image_url이 없으면 빈 사진 자리
        'best_cuts': [
            {'time': '09:12', 'scene': '식사', 'group_size': 5, 'image_url': None},
            {'time': '13:40', 'scene': '놀이', 'group_size': 8, 'image_url': None},
            {'time': '16:25', 'scene': '외출', 'group_size': 4, 'image_url': None},
        ],
        # ③ 첫 순간 도장 (없는 날은 None → 도장이 안 보임)
        'first_moment': {'name': '첫 뒤집기', 'date': '12.07'},
        # ④ 오늘 숫자
        'stats': {'photos': 12, 'firsts': 1, 'family': 4},
        # ⑤ 이번 달 필름
        'month': 12,
        'month_total': 55,
        'month_days': 10,
        'film': [
            {'date': '12.01', 'count': 3, 'image_url': None, 'is_today': False},
            {'date': '12.02', 'count': 5, 'image_url': None, 'is_today': False},
            {'date': '12.05', 'count': 9, 'image_url': None, 'is_today': False},
            {'date': '12.07', 'count': 12, 'image_url': None, 'is_today': True},
            {'date': '12.09', 'count': 3, 'image_url': None, 'is_today': False},
            {'date': '12.10', 'count': 7, 'image_url': None, 'is_today': False},
        ],
        # ⑥ 자동 정리 메모
        'summary': '이번 달은 집에서 놀이하는 사진이 21장으로 제일 많았어요. 확인할 1장은 나만 보기로 뒀어요.',
        # ⑦ 메뉴 탭 (soft=True면 연한 초록 배경)
        'tabs': [
            {'name': '사진 담기', 'desc': '여러 장 한 번에', 'icon': '+', 'soft': False, 'url': 'album:upload'},
            {'name': '달력', 'desc': '개월별로 보기', 'icon': '▦', 'soft': True},
            {'name': '장면별', 'desc': '장소 · 활동', 'icon': '◇', 'soft': False},
            {'name': '첫 순간', 'desc': '모아 보기', 'icon': '☆', 'soft': False},
            {'name': '가족 공유', 'desc': '초대 · 권한', 'icon': '♡', 'soft': True},
            {'name': '휴지통', 'desc': '7일 보관', 'icon': '✕', 'soft': False},
        ],
    }
    # 템플릿 파일 위치: album/templates/ 아래의 album/album_home.html
    # (브라우저 주소가 아니라, 장고가 찾는 '파일 경로')
    return render(request, 'album/album_home.html', context)


# ─────────────────────────────────────────────
# A02 사진 담기  (주소: /album/upload/)
# 지금은 예시 데이터로 화면 모양만 확인
# (실제 업로드 저장은 Photo 모델 연결 후 POST 처리로 추가)
# ─────────────────────────────────────────────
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
        'need_consent': True,    # 사진 검사 동의 전이면 True → 동의 카드가 보임
    }
    return render(request, 'album/photo_upload.html', context)


# ─────────────────────────────────────────────
# A08 확인이 필요한 사진  (주소: /album/review/)
# 부모만 볼 수 있음 (권한 검사는 모델 연결 후 추가)
# 지금은 예시 데이터로 화면 모양만 확인
# ─────────────────────────────────────────────

# 멈춘 이유: DB(review_reason)에는 짧은 코드, 화면에는 쉬운 말
REVIEW_REASONS = {
    'no_face': ('아이가 보이지 않아요',
                '사진에서 아이 얼굴을 찾지 못했어요. 풍경이나 물건 사진이면 그대로 공유해도 괜찮아요.'),
    'exposure': ('노출이 있어 보여요',
                 '목욕이나 기저귀 사진일 수 있어요. 가족에게 보이기 전에 한 번 확인해 주세요.'),
    'blurry': ('사진이 너무 흐려요',
               '흔들린 사진 같아요. 비슷한 사진이 더 있다면 지워도 좋아요.'),
}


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
    return render(request, 'album/photo_review.html', context)
