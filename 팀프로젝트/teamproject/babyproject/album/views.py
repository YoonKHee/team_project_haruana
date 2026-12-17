# render: 템플릿(html)에 데이터를 채워서 완성된 화면으로 돌려주는 함수
from django.shortcuts import render

import calendar             # 달력 칸 만들기 (파이썬 기본 모듈)
from datetime import date, timedelta   # 날짜 계산 · 하루씩 더하기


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
            {'name': '달력', 'desc': '개월별로 보기', 'icon': '▦', 'soft': True, 'url': 'album:calendar'},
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


# ─────────────────────────────────────────────
# A03 앨범 달력  (주소: /album/calendar/?ym=2026-12)
# - 달력 칸은 파이썬 기본 모듈 calendar 로 만듦 (라이브러리 필요 없음)
# - 개월 라벨은 아이 생년월일 기준
# 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: 내 아이 사진만 → child__member=request.user,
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
    return render(request, 'album/album_calendar.html', context)
