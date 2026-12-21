from django.shortcuts import render, redirect
from django.http import Http404
from datetime import date
import uuid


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
# B01 알레르기 홈  (주소: /allergy/)
# ① 결과지 올리기 (제목 옆 · 사진 · PDF · 직접 입력)   ② 반응 기록하기 (가장 크게)
# ③ 최근 검사 · 반응 한 줄씩 (자세히는 B03 결과 · 반응 기록 목록)
# ④ 쉬는 재료: 재료마다 이유 · 시작일, 추가는 작은 창 (#add-food)
# ⑤ 진료 갈 때 보여주기 (B06) · Class 보는 법 (0~6)
# ⑥ 참고용 문구   ⑦ 119 응급 안내 (모든 알레르기 화면 아래 띠) · 가족에게는 (미리보기 창 #family-view)
# - 화면을 조각(_xxx.html)으로 나눠 둠 → 나중에 다른 화면에 AJAX 로 끼워 넣을 때 조각만 돌려주면 됨
# - 응급 안내는 정해진 규칙(119)으로만, AI 가 판단하지 않음
# - 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: TestResult · Reaction · ExcludedFood(reason, start_date) 조회, 권한은 child__member=request.user)
# ─────────────────────────────────────────────

# 쉬는 재료 이유 (ExcludedFood.reason 자리)
REASONS = [('test', '검사 양성'), ('reaction', '반응 있음'), ('etc', '기타')]

# Class 0~6 (검사지 기준 안내일 뿐 판단 아님)
CLASS_SCALE = [0, 1, 2, 3, 4, 5, 6]

# 응급 증상 (규칙 기반 · 하나라도 해당하면 119)
EMERGENCY_SIGNS = ['숨쉬기 힘들어해요', '입술이나 얼굴이 부어요', '축 처지고 반응이 없어요']

# 예시 데이터
EXAMPLE_RECENT_TEST = {'day': date(2026, 11, 20), 'kind': '혈액 검사', 'positive': 2}
EXAMPLE_RECENT_REACTION = {'day': date(2026, 12, 13), 'food': '땅콩', 'symptom': '입 주변 발진'}
EXAMPLE_EXCLUDED = [
    {'name': '달걀흰자', 'reason': 'test', 'detail': 'Class 3', 'start': date(2026, 11, 20)},
    {'name': '우유', 'reason': 'test', 'detail': 'Class 2', 'start': date(2026, 11, 20)},
    {'name': '땅콩', 'reason': 'reaction', 'detail': '입 주변 발진', 'start': date(2026, 12, 13)},
]


def allergy_home(request):
    if request.method == 'POST':
        # 쉬는 재료 추가 (#add-food · B03 저장 후 #add-ask) → (모델 연결 후) ExcludedFood 저장
        return redirect('allergy:home')
    reason_names = dict(REASONS)
    excluded = [dict(f, reason_name=reason_names[f['reason']]) for f in EXAMPLE_EXCLUDED]
    context = {
        'recent_test': EXAMPLE_RECENT_TEST,
        'recent_reaction': EXAMPLE_RECENT_REACTION,
        'excluded': excluded,
        'reasons': REASONS,
        'class_scale': CLASS_SCALE,
        'emergency_signs': EMERGENCY_SIGNS,
        'today': date.today(),
        'parent_name': '서아 엄마',
        # B03 에서 저장하고 돌아왔을 때 (한 번만 보여 주고 지움)
        'saved': request.session.pop('allergy_saved', None),
    }
    return render_page(request, 'allergy/allergy_home.html', context)


# ─────────────────────────────────────────────
# B02 결과지 올리기  (주소: /allergy/upload/)
# ① 올리는 방법: 찍기(휴대폰 카메라 앱) · 사진 고르기 · PDF 올리기
# ② 촬영 가이드: 네 모서리 틀 (실제로 반듯하게 펴는 건 서버 OpenCV · B03 읽기 단계)
# ③ 밝기 안내: 브라우저에서 바로 계산해서 어두우면 다시 찍게 (allergy_upload.js)
# ④ 촬영 팁 3개   ⑤ 개인정보 안내   + 아래 빈 곳에 '결과지 없이 직접 입력' (B04)
# - 원본은 저장하지 않음: 메모리에서만 읽고 → 위치정보(EXIF) 지우기 → 이름 · 생년월일 · 등록번호 가린 사본만 저장
# - 글자 읽기(OCR)는 우리 서버 안에서 (결과지를 외부 클라우드로 보내지 않음)
# - 화면의 결과지 그림은 예시 · 실제 결과지는 가린 샘플만 테스트에 쓰고 git 에 넣지 않음
# ─────────────────────────────────────────────
UPLOAD_MAX_FILES = 3                       # 결과지가 2~3쪽인 경우까지
UPLOAD_MAX_MB = 10                         # 한 장에 10MB 까지
UPLOAD_TYPES = ('image/jpeg', 'image/png', 'application/pdf')


def check_upload_files(files):
    """올린 파일 검사 → 문제 있으면 안내 문구 목록 (브라우저 검사와 같은 규칙을 서버에서도 한 번 더)"""
    errors = []
    if not files:
        errors.append('결과지 사진이나 PDF를 골라 주세요')
    if len(files) > UPLOAD_MAX_FILES:
        errors.append(f'한 번에 {UPLOAD_MAX_FILES}장까지 올릴 수 있어요')
    for f in files:
        if f.content_type not in UPLOAD_TYPES:
            errors.append(f'{f.name}: JPG · PNG · PDF 만 올릴 수 있어요')
        if f.size > UPLOAD_MAX_MB * 1024 * 1024:
            errors.append(f'{f.name}: {UPLOAD_MAX_MB}MB 보다 커요')
    return errors


def result_upload(request):
    errors = []
    if request.method == 'POST':
        files = request.FILES.getlist('files')
        errors = check_upload_files(files)
        if not errors:
            # (모델 · OCR 연결 후) 파일을 디스크에 저장하지 않고 메모리에서:
            #   EXIF 지우기 → 모서리 찾아 펴기(OpenCV) → 글자 읽기(서버 OCR) → 개인정보 가리기
            #   → 가린 사본만 저장 → B03 읽은 결과 확인으로 이동
            return redirect('allergy:result', public_id=EXAMPLE_RESULT_ID)   # 지금은 예시 결과로

    context = {
        'errors': errors,
        'max_files': UPLOAD_MAX_FILES,
        'max_mb': UPLOAD_MAX_MB,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/result_upload.html', context)


# ─────────────────────────────────────────────
# B03 읽은 결과 확인  (주소: /allergy/result/<UUID>/)
# ① 읽기 단계: 글자 읽기 → 개인정보 가리기 → 항목 찾기 → 확인하기
# ② 가린 사본: 작게 보여 주고 누르면 크게 (#masked-view) · 원본은 저장 안 함
# ③ 읽은 결과: 재료 · 수치(kU/L) · Class 표 → 숫자를 누르면 그 자리에서 고침, 수치를 고치면 Class 자동 계산
# ④ 다시 봐 주세요: 흐릿하게 읽힌 줄 표시 (부모가 결과지와 비교)
# ⑤ 빠진 재료 추가 (B04 직접 입력)   ⑥ 확인했어요 · 저장 → B01 (새 양성 재료가 있으면 쉬는 재료에 추가할지 한 번 물음)
# - 부모가 확인한 값만 저장 (OCR 값을 그대로 저장하지 않음)
# - 결과지 글자는 우리 서버 안에서만 읽음 (외부 AI · 클라우드로 보내지 않음)
# (모델 연결 후: TestResult(public_id, child, day, kind, masked_image) + TestItem(name, value, unit, klass, checked))
# ─────────────────────────────────────────────
# Class 기준 (ImmunoCAP 등 많이 쓰는 기준 · kU/L) — 검사 기기마다 조금 다를 수 있어 참고용
CLASS_RANGES = [
    (0, None, 0.35, '0.35 미만'),
    (1, 0.35, 0.7, '0.35 ~ 0.7'),
    (2, 0.7, 3.5, '0.7 ~ 3.5'),
    (3, 3.5, 17.5, '3.5 ~ 17.5'),
    (4, 17.5, 50, '17.5 ~ 50'),
    (5, 50, 100, '50 ~ 100'),
    (6, 100, None, '100 이상'),
]
POSITIVE_FROM = 2          # Class 2 이상이면 '쉬는 재료에 추가할까요?' 를 물어봄 (판단이 아니라 안내)
READ_STEPS = ['글자 읽기', '개인정보 가리기', '항목 찾기', '확인하기']


def value_to_class(value):
    """수치(kU/L) → Class (위 기준표 그대로 · JS 와 같은 규칙)"""
    for klass, low, high, _ in CLASS_RANGES:
        if (low is None or value >= low) and (high is None or value < high):
            return klass
    return 0


# 예시 결과 1건 (실제는 B02 에서 올린 결과지마다 하나씩 생김)
EXAMPLE_RESULT_ID = uuid.uuid5(uuid.NAMESPACE_URL, 'haruana-example-allergy-result/2026-11-20')
EXAMPLE_RESULT = {
    'day': date(2026, 11, 20),
    'kind': '혈액 검사',
    'pages': 1,
    # unsure=True: 흐릿하게 읽혀서 부모가 꼭 봐야 하는 줄
    'items': [
        {'name': '달걀흰자', 'value': '5.12', 'klass': 3, 'unsure': False},
        {'name': '우유', 'value': '1.88', 'klass': 2, 'unsure': False},
        {'name': '대두', 'value': '0.41', 'klass': 1, 'unsure': False},
        {'name': '밀', 'value': '0.32', 'klass': 0, 'unsure': True},
        {'name': '땅콩', 'value': '0.20', 'klass': 0, 'unsure': False},
    ],
}


def check_result_items(post):
    """POST 로 온 줄들을 읽고 검사 → (줄 목록, 안내 문구 목록)"""
    items, errors = [], []
    names = post.getlist('name')
    values = post.getlist('value')
    klasses = post.getlist('klass')
    unsures = set(post.getlist('unsure'))          # 아직 '다시 봐 주세요' 인 줄 번호
    for i, (name, value, klass) in enumerate(zip(names, values, klasses)):
        name, value = name.strip(), value.strip()
        row = {'name': name, 'value': value, 'klass': klass, 'unsure': str(i) in unsures, 'error': ''}
        try:
            number = float(value)
            if number < 0:
                raise ValueError
            row['klass'] = int(klass) if klass.isdigit() and 0 <= int(klass) <= 6 else value_to_class(number)
        except ValueError:
            row['error'] = '숫자로 적어 주세요 (예: 0.41)'
            errors.append(f'{name or str(i + 1) + "번째 줄"}: 수치를 숫자로 적어 주세요')
        if not name:
            row['error'] = '재료 이름을 적어 주세요'
            errors.append(f'{i + 1}번째 줄: 재료 이름이 비어 있어요')
        items.append(row)
    if not items:
        errors.append('저장할 결과가 없어요')
    return items, errors


def result_check(request, public_id):
    if public_id != EXAMPLE_RESULT_ID:
        raise Http404('결과를 찾을 수 없어요')     # 없는 결과 · 내 아이 것이 아닌 결과 (모델 연결 후 child__member=request.user 로 거름)
    result = EXAMPLE_RESULT
    items = [dict(it) for it in result['items']]
    errors = []

    if request.method == 'POST':
        items, errors = check_result_items(request.POST)
        if not errors:
            # (모델 연결 후) TestItem 저장 · checked=True
            # 새 양성 재료 = Class 2 이상인데 아직 쉬는 재료에 없는 것 → B01 에서 추가할지 물어봄
            already = {f['name'] for f in EXAMPLE_EXCLUDED}
            new_positive = [it['name'] for it in items if it['klass'] >= POSITIVE_FROM and it['name'] not in already]
            request.session['allergy_saved'] = {
                'day': result['day'].strftime('%m.%d'),
                'count': len(items),
                'ask': new_positive,
            }
            url = redirect('allergy:home')['Location']
            return redirect(url + ('#add-ask' if new_positive else ''))

    # 이번 결과 한눈에 (Class 2 이상 · 이미 쉬는 재료 · 새 후보) — JS 도 같은 규칙으로 바로 다시 계산
    excluded_names = [f['name'] for f in EXAMPLE_EXCLUDED]
    positive = [it['name'] for it in items if isinstance(it['klass'], int) and it['klass'] >= POSITIVE_FROM]
    glance = {
        'positive': positive,
        'already': [n for n in positive if n in excluded_names],
        'new': [n for n in positive if n not in excluded_names],
        'excluded': excluded_names,
    }

    context = {
        'result': result,
        'public_id': public_id,
        'glance': glance,
        'items': items,
        'errors': errors,
        'unsure_count': sum(1 for it in items if it['unsure']),
        'steps': READ_STEPS,
        'class_ranges': CLASS_RANGES,
        'class_ranges_js': [[c, low, high] for c, low, high, _ in CLASS_RANGES],   # JS 자동 계산용 (같은 기준)
        'class_numbers': CLASS_SCALE,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/result_check.html', context)
