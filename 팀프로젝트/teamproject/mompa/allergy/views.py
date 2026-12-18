from django.conf import settings
from django.shortcuts import render, redirect
from django.http import Http404
from collections import Counter
from datetime import date
from functools import lru_cache
from itertools import zip_longest
from pathlib import Path
import csv
import logging
import math
import re
import uuid

logger = logging.getLogger(__name__)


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
# (12/18 확인: 질병관리청 아나필락시스 자료(대한소아알레르기호흡기학회 개발자료) 4계통 기준 · docs/claude/symptom_seed.csv)
EMERGENCY_SIGNS = ['숨쉬기 힘들어하거나 쌕쌕거려요', '입술이 파래지거나 축 처져요', '피부 · 숨 · 배 증상이 두 가지 이상 함께 나타나요']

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
    manuals = set(post.getlist('manual'))          # B04 에서 직접 입력한 줄 번호 (표시만)
    for i, (name, value, klass) in enumerate(zip(names, values, klasses)):
        name, value = name.strip(), value.strip()
        row = {'name': name, 'value': value, 'klass': klass, 'unsure': str(i) in unsures,
               'manual': str(i) in manuals, 'error': ''}
        class_ok = klass.isdigit() and 0 <= int(klass) <= 6
        try:
            if value == '' and class_ok:
                row['klass'] = int(klass)            # 수치 없이 Class 만 있는 줄 (B04 직접 입력)
            else:
                number = float(value)
                if number < 0 or not math.isfinite(number):
                    raise ValueError
                row['klass'] = int(klass) if class_ok else value_to_class(number)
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
    result = find_result(request, public_id)
    if result is None:
        raise Http404('결과를 찾을 수 없어요')     # 없는 결과 · 내 아이 것이 아닌 결과 (모델 연결 후 child__member=request.user 로 거름)
    items = result['items']
    errors = []

    if request.method == 'POST':
        items, errors = check_result_items(request.POST)
        if not errors:
            # 예시 단계: 확인 · 저장했으니 B04 에서 세션에 담아 둔 직접 입력 줄은 지움
            store = request.session.get(MANUAL_SESSION_KEY, {})
            if store.pop(str(public_id), None) is not None:
                request.session[MANUAL_SESSION_KEY] = store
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


# ─────────────────────────────────────────────
# B04 직접 입력  (주소: /allergy/manual/  ·  /allergy/manual/?to=<결과 UUID>)
# - 입구 두 곳이 같은 화면: B02 '직접 입력 ›'(새 검사) · B03 '+ 빠진 재료 추가 ›'(?to= 그 결과에 줄 더하기)
# ① 검사 종류 칩 · 검사 날짜 (새 검사일 때만 · 미래 날짜 안 됨)
# ② 재료 고르기: 자주 검사하는 26가지 칩(allergen_seed.csv) + 다른 재료 찾기(결과지_항목사전_v2.csv · json_script → JS)
#    목록에 없는 재료는 이름칸에 그대로 적어도 됨
# ③ 줄마다 재료 · 수치(kU/L) · Class — 둘 중 하나만 있어도 됨, 수치가 있으면 Class 자동 (value_to_class · JS 같은 규칙)
# ④ 저장 → B03 확인 화면 (다시 봐 주세요 · 새 양성 → 쉬는 재료? 흐름 그대로)
# - 지금은 모델이 없어 세션(allergy_manual)에 담아 둠: {결과 UUID: {'new', 'day', 'kind', 'items'}}
#   새 검사는 새 UUID 를 만들고, ?to= 는 그 결과 UUID 에 줄을 더함 → B03 이 세션 값을 합쳐 보여 줌
# - JS 가 꺼져 있어도 기본 빈 줄 + '고른 재료 표에 넣기' 버튼으로 입력 가능 (서버 검사가 기준)
# (모델 연결 후: TestResult(public_id, child, day, kind) + TestItem(name, value, klass, source='manual'))
# ─────────────────────────────────────────────
MANUAL_SESSION_KEY = 'allergy_manual'
MANUAL_BLANK_ROWS = 3          # JS 없이도 바로 적을 수 있는 빈 줄 수
MANUAL_MAX_ROWS = 40
NAME_MAX = 20                  # B03 표 이름칸과 같은 길이
TEST_KINDS = [('blood', '혈액 (특이 IgE)'), ('mast', 'MAST'), ('skin', '피부 단자'), ('etc', '기타')]
TEST_KIND_TITLES = {'blood': '혈액 검사', 'mast': 'MAST 검사', 'skin': '피부 단자 검사', 'etc': '기타 검사'}

# 재료 목록 CSV (docs/claude/ · 프로젝트 밖) — settings.ALLERGY_DATA_DIR 로 바꿀 수 있음
# BASE_DIR = .../팀프로젝트/teamproject/mompa → 세 단계 위가 저장소 루트
ALLERGY_DATA_DIR = Path(getattr(settings, 'ALLERGY_DATA_DIR', Path(settings.BASE_DIR).parents[2] / 'docs' / 'claude'))
SEED_CSV = 'allergen_seed.csv'
ITEM_CSV = '결과지_항목사전_v2.csv'


@lru_cache(maxsize=None)
def read_csv_rows(filename):
    """CSV 를 한 번만 읽어 캐시 · 파일이 없거나 깨져도 화면은 빈 목록으로 (자유 입력은 됨)"""
    try:
        with open(ALLERGY_DATA_DIR / filename, encoding='utf-8-sig', newline='') as f:
            return tuple(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        logger.warning('알레르기 CSV 를 못 읽었어요: %s (%s)', filename, e)
        return ()


SEED_DISPLAY = {'알류': '달걀(알류)'}   # 공식 표시 이름이 낯선 재료 → 부모가 알아보기 쉬운 이름 + 공식 이름


@lru_cache(maxsize=None)
def seed_allergens():
    """칩으로 보여 줄 재료 26가지 → ((이름, 다른 이름 목록), ...)"""
    out = []
    for r in read_csv_rows(SEED_CSV):
        name = (r.get('name_ko') or '').strip()
        name = SEED_DISPLAY.get(name, name)
        if name:
            out.append((name, tuple(s.strip() for s in (r.get('synonyms') or '').split('|') if s.strip())))
    return tuple(out)


@lru_cache(maxsize=None)
def search_items():
    """다른 재료 찾기 목록 (JS 로 거름) → [{'n': 이름, 'g': 묶음, 'a': 다른 이름}]
    - 총 IgE 는 Class 규칙이 달라서 뺌 · 이름이 겹치는 '성분' 항목은 코드를 붙여 구분"""
    rows = [r for r in read_csv_rows(ITEM_CSV)
            if (r.get('name_ko') or '').strip() and (r.get('group') or '').strip() != 'IgE']
    counts = Counter(r['name_ko'].strip() for r in rows)
    items, seen = [], set()
    for name, synonyms in seed_allergens():               # 칩 재료도 다른 이름(계란 → 알류)으로 찾게
        items.append({'n': name, 'g': '자주 검사하는 재료', 'a': ' '.join(synonyms)})
        seen.add(name)
    for r in rows:
        name, code = r['name_ko'].strip(), (r.get('code') or '').strip()
        label = f'{name} ({code})' if counts[name] > 1 and code else name
        if label in seen or len(label) > NAME_MAX:
            continue
        seen.add(label)
        items.append({'n': label, 'g': (r.get('group') or '').strip(), 'a': ''})
    return tuple(items)


def name_key(name):
    """같은 재료인지 볼 때: 띄어쓰기 · 대소문자 무시"""
    return re.sub(r'\s+', '', name).lower()


def find_result(request, public_id):
    """결과 UUID → 화면에 쓸 결과 (예시 결과 + 세션의 직접 입력 줄 합침) · 없으면 None
    (모델 연결 후: TestResult.objects.filter(public_id=..., child__member=request.user))"""
    manual = request.session.get(MANUAL_SESSION_KEY, {}).get(str(public_id))
    if public_id == EXAMPLE_RESULT_ID:
        result = dict(EXAMPLE_RESULT, items=[dict(it) for it in EXAMPLE_RESULT['items']])
    elif manual and manual.get('new'):
        result = {
            'day': date.fromisoformat(manual['day']),
            'kind': TEST_KIND_TITLES.get(manual.get('kind'), '기타 검사'),
            'pages': 0,
            'manual': True,          # 결과지 없이 직접 입력한 검사 (가린 사본 · 읽기 단계 없음)
            'items': [],
        }
    else:
        return None
    if manual:
        result['items'] += [dict(it, unsure=False, manual=True) for it in manual.get('items', [])]
    return result


def parse_target(request):
    """?to=<결과 UUID> → (UUID, 결과) · 없으면 (None, None) · 틀린 값 · 모르는 결과면 404"""
    raw = request.GET.get('to', '').strip()
    if not raw:
        return None, None
    try:
        target_id = uuid.UUID(raw)
    except ValueError:
        raise Http404('결과를 찾을 수 없어요')
    result = find_result(request, target_id)
    if result is None:
        raise Http404('결과를 찾을 수 없어요')
    return target_id, result


def blank_row():
    return {'name': '', 'value': '', 'klass': '', 'error': ''}


def pad_rows(rows):
    """입력한 줄 뒤에 빈 줄을 붙임 (JS 없이도 더 적을 수 있게)"""
    rows = rows[:MANUAL_MAX_ROWS]
    return rows + [blank_row() for _ in range(max(1, MANUAL_BLANK_ROWS - len(rows)))]


def check_manual_rows(post, existing_names=(), require=True):
    """B04 POST 의 줄들 → (화면용 줄, 저장할 줄, 안내 문구)
    - 완전히 빈 줄은 건너뜀 · 칩으로 골랐는데 표에 없는 재료는 줄로 붙여 줌
    - require=False: '고른 재료 표에 넣기'(JS 없을 때) → 줄만 만들고 오류는 안 냄"""
    rows, items, errors = [], [], []
    seen = {}
    existing = {name_key(n) for n in existing_names}
    triples = zip_longest(post.getlist('name'), post.getlist('value'), post.getlist('klass'), fillvalue='')
    raw = [(n.strip(), v.strip(), k.strip()) for n, v, k in triples]
    in_table = {name_key(n) for n, _, _ in raw if n}
    raw += [(p.strip(), '', '') for p in post.getlist('pick') if p.strip() and name_key(p) not in in_table]

    for name, value, klass in raw:
        if not (name or value or klass):
            continue
        if len(rows) >= MANUAL_MAX_ROWS:
            errors.append(f'한 번에 {MANUAL_MAX_ROWS}줄까지 넣을 수 있어요')
            break
        row = {'name': name[:NAME_MAX], 'value': value, 'klass': klass, 'error': ''}
        rows.append(row)
        if not require:
            continue
        label = name or f'{len(rows)}번째 줄'
        number = None
        if value:
            try:
                number = float(value)
                if number < 0 or not math.isfinite(number):
                    raise ValueError
            except ValueError:
                number = None
                row['error'] = '수치는 0 이상 숫자로 적어 주세요 (예: 0.41)'
        if klass and not (klass.isdigit() and 0 <= int(klass) <= 6):
            row['error'] = 'Class 는 0 ~ 6 중에서 골라 주세요'
        if not name:
            row['error'] = '재료 이름을 적어 주세요'
        elif len(name) > NAME_MAX:
            row['error'] = f'재료 이름은 {NAME_MAX}자까지 적을 수 있어요'
        elif not value and not klass:
            row['error'] = '수치나 Class 중 하나는 적어 주세요'
        elif name_key(name) in existing:
            row['error'] = '이미 결과에 있는 재료예요 · 확인 화면 표에서 고쳐 주세요'
        elif name_key(name) in seen:
            row['error'] = f'같은 재료가 {seen[name_key(name)]}번째 줄에도 있어요'
        if name:
            seen.setdefault(name_key(name), len(rows))
        if row['error']:
            errors.append(f'{label}: {row["error"]}')
            continue
        items.append({
            'name': name,
            'value': value,
            'klass': int(klass) if klass else value_to_class(number),
        })

    if require and not rows:
        errors.append('재료를 하나 이상 넣어 주세요')
    return rows, items, errors


def result_manual(request):
    target_id, target = parse_target(request)
    today = date.today()
    form = {'kind': TEST_KINDS[0][0], 'day': today.isoformat()}
    rows = pad_rows([])
    errors = []

    if request.method == 'POST':
        existing = [it['name'] for it in target['items']] if target else []
        if not target:
            form = {'kind': request.POST.get('kind', ''), 'day': request.POST.get('day', '').strip()}
        building = request.POST.get('do') == 'rows'          # JS 없이 칩으로 고른 재료를 표에 넣기만
        filled, items, errors = check_manual_rows(request.POST, existing, require=not building)
        rows = pad_rows(filled)

        day = None
        if not target and not building:
            if form['kind'] not in dict(TEST_KINDS):
                errors.insert(0, '검사 종류를 골라 주세요')
            try:
                day = date.fromisoformat(form['day'])
                if day > today:
                    errors.insert(0, '검사 날짜는 오늘이나 지난 날로 골라 주세요')
            except ValueError:
                errors.insert(0, '검사 날짜를 골라 주세요')

        if not building and not errors:
            store = request.session.get(MANUAL_SESSION_KEY, {})
            if target:
                entry = store.setdefault(str(target_id), {'new': False, 'items': []})
                entry['items'] = entry.get('items', []) + items
                result_id = target_id
            else:
                result_id = uuid.uuid4()
                store[str(result_id)] = {'new': True, 'day': day.isoformat(), 'kind': form['kind'], 'items': items}
            request.session[MANUAL_SESSION_KEY] = store
            return redirect('allergy:result', public_id=result_id)

    picked = {name_key(r['name']) for r in rows if r['name']}
    context = {
        'target_id': target_id,
        'target': target,
        'form': form,
        'today': today,
        'kinds': TEST_KINDS,
        'seed': [{'name': n, 'on': name_key(n) in picked} for n, _ in seed_allergens()],
        'search_items': list(search_items()),
        'existing_names': [it['name'] for it in target['items']] if target else [],
        'rows': rows,
        'errors': errors,
        'class_scale': CLASS_SCALE,
        'class_ranges': CLASS_RANGES,
        'class_ranges_js': [[c, low, high] for c, low, high, _ in CLASS_RANGES],
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/result_manual.html', context)


# ─────────────────────────────────────────────
# B05 반응 기록 · 응급 안내  (주소: /allergy/reaction/)
# ① 무엇을 먹었나요: 직접 적기 + 전에 적은 재료 · 쉬는 재료 칩, '처음 먹어 본 음식'
# ② 언제였나요: 먹은 시각 · 반응 시각 (방금 / 30분 전 / 1시간 전 빠른 칩)
# ③ 어떤 증상인가요: 응급 증상(빨간 칸)을 누르면 저장 전에 바로 큰 119 안내 (JS) · JS 없으면 저장 누를 때 서버가 안내
# ④ 사진 1장 · 메모 (선택, 부모만 · 우리 서버에만)   ⑤ 저장 → B01 (이 재료를 쉬는 재료에 넣을지 한 번 물음)
# - 응급 여부는 증상 목록에 정해 둔 표시로만 (AI 가 판단하지 않음)
# - 증상 목록: docs/claude/symptom_seed.csv 에 등록 (질병관리청 아나필락시스 자료 4계통: 피부 · 점막 / 호흡기 / 심혈관 · 신경 / 소화기,
#   출처: 대한소아알레르기호흡기학회 개발자료) + 아기 행동(참고: AAP · Mass General)
#   공식 용어(official)는 B06 진료 요약용, 화면에는 부모가 눈으로 볼 수 있는 표현(label)
# - 119 규칙 (정해 둔 규칙 · AI 판단 아님)
#   ① 위험 증상(severe=1: 호흡곤란 · 쌕쌕거림 · 청색증 · 실신) 하나만 골라도
#   ② 4계통 중 2계통 이상을 같이 골라도 (질병관리청 기준 '2가지 이상') · 아기 행동 · 기타는 세지 않음
# (모델 연결 후: Reaction(child, allergen, food_name, is_new_food, ate_at, occurred_at, photo, memo) + ReactionSymptom,
#  Symptom(name, is_emergency, sort_order) 은 fixture 로, 권한은 child__member=request.user)
# ─────────────────────────────────────────────
SYMPTOM_CSV = 'symptom_seed.csv'
COUNT_GROUPS = {'skin', 'resp', 'circ', 'gut'}   # ② 계통 수에 세는 묶음 (baby · etc 는 안 셈)
GROUP_ORDER = ['skin', 'resp', 'gut', 'baby', 'etc']   # 화면에서 묶어 보여 줄 순서 (위험 증상은 맨 위 따로)
# CSV 를 못 읽을 때 안전망: 위험 증상만이라도 (응급 안내가 빠지면 안 되므로)
SYMPTOMS_FALLBACK = [
    {'code': 'breath', 'group': 'resp', 'group_name': '호흡기', 'official': '호흡곤란', 'label': '숨쉬기 힘들어해요', 'severe': True},
    {'code': 'wheeze', 'group': 'resp', 'group_name': '호흡기', 'official': '쌕쌕거림', 'label': '쌕쌕거리거나 목이 쉰 소리를 내요', 'severe': True},
    {'code': 'cyan', 'group': 'circ', 'group_name': '심혈관 · 신경', 'official': '청색증', 'label': '입술 · 얼굴이 파래져요', 'severe': True},
    {'code': 'limp', 'group': 'circ', 'group_name': '심혈관 · 신경', 'official': '실신', 'label': '축 처지거나 깨워도 잘 안 깨요', 'severe': True},
    {'code': 'etc', 'group': 'etc', 'group_name': '기타', 'official': '기타', 'label': '기타', 'severe': False},
]


@lru_cache(maxsize=None)
def symptom_list():
    """증상 목록 (symptom_seed.csv · sort 순) → [{'code', 'group', 'group_name', 'official', 'label', 'severe', 'count'}]
    — 나중에 Symptom 테이블 fixture 로 옮길 자리
    - 칸이 비거나 깨진 줄은 건너뜀 · 같은 code 는 처음 것만
    - 안전망: 위험 증상 4개(SYMPTOMS_FALLBACK)는 CSV 가 어떻든 늘 위험 증상으로 들어감"""
    out, seen = [], set()
    for r in read_csv_rows(SYMPTOM_CSV):
        get = lambda k: (r.get(k) or '').strip()
        code, label = get('code'), get('label')
        if not code or not label or code in seen:
            continue
        try:
            sort = int(get('sort') or 0)
        except ValueError:
            sort = 0
        seen.add(code)
        out.append({'code': code, 'group': get('group') or 'etc', 'group_name': get('group_name') or '기타',
                    'official': get('official') or label, 'label': label,
                    'severe': get('severe').lower() in ('1', 'true', 'y', 'yes'), 'sort': sort})
    by_code = {x['code']: x for x in out}
    for i, fb in enumerate(f for f in SYMPTOMS_FALLBACK if f['severe']):
        if fb['code'] in by_code:                     # 있으면 위험 · 계통을 고정
            by_code[fb['code']].update(severe=True, group=fb['group'], group_name=fb['group_name'])
        else:                                         # 빠졌으면 채워 넣음
            logger.warning('증상 CSV 에 위험 증상이 빠져 기본값으로 채워요: %s', fb['code'])
            out.append(dict(fb, sort=i - 100))
    if not any(x['code'] == 'etc' for x in out):
        out.append(dict(SYMPTOMS_FALLBACK[-1], sort=999))
    for x in out:
        x['count'] = x['group'] in COUNT_GROUPS       # ② 계통 수에 세는지 (서버 · JS 같은 값)
    return sorted(out, key=lambda x: x['sort'])


def group_label(names):
    """계통 이름 목록 → '피부 · 점막 + 소화기 증상이 함께 있어요' (JS 와 같은 모양)"""
    return ' + '.join(names) + ' 증상이 함께 있어요'


def emergency_names(codes):
    """고른 증상 코드 → 119 안내에 보여 줄 이유 목록 (① 위험 증상 + ② 2계통 이상)"""
    codes = set(codes)
    picked = [s for s in symptom_list() if s['code'] in codes]
    names = [s['label'] for s in picked if s['severe']]
    groups = list(dict.fromkeys(s['group_name'] for s in picked if s['count']))
    if len(groups) >= 2:
        names.append(group_label(groups))
    return names


EXAMPLE_PAST_FOODS = ['땅콩', '밀']             # 전에 반응 기록에 적은 재료 (reaction.food_name 자리)
REACTION_PHOTO_MB = 10
REACTION_PHOTO_TYPES = ('image/jpeg', 'image/png', 'image/heic', 'image/heif')
FOOD_MAX = 50                                   # reaction.food_name CharField(50) 과 같게
MEMO_MAX = 200
QUICK_TIMES = [('0', '방금'), ('30', '30분 전'), ('60', '1시간 전')]


def parse_local_dt(text):
    """<input type=datetime-local> 값 → datetime (없거나 틀리면 None)"""
    from datetime import datetime
    try:
        return datetime.strptime(text.strip(), '%Y-%m-%dT%H:%M')
    except ValueError:
        return None


def check_reaction(post, files, now):
    """POST 로 온 반응 기록 검사 → (정리한 값, 안내 문구 목록)"""
    codes = {s['code'] for s in symptom_list()}
    picks = [p.strip() for p in post.getlist('pick') if p.strip()]
    food = post.get('food', '').strip()
    foods = ([food] if food else []) + [p for p in picks if p != food]
    data = {
        'food': food,
        'picks': picks,
        'foods': foods,
        'is_new': post.get('is_new') == '1',
        'ate_at': post.get('ate_at', ''),
        'occurred_at': post.get('occurred_at', ''),
        'symptoms': [s for s in post.getlist('symptom') if s in codes],
        'memo': post.get('memo', '').strip(),
    }
    errors = []
    if not foods:
        errors.append('먹은 음식을 적거나 골라 주세요')
    if len(food) > FOOD_MAX:
        errors.append(f'먹은 음식은 {FOOD_MAX}자까지 적어 주세요')
    ate, occurred = parse_local_dt(data['ate_at']), parse_local_dt(data['occurred_at'])
    if not occurred:
        errors.append('반응이 나타난 시각을 넣어 주세요')
    elif occurred > now:
        errors.append('반응 시각이 지금보다 뒤예요')
    if ate and ate > now:
        errors.append('먹은 시각이 지금보다 뒤예요')
    if ate and occurred and ate > occurred:
        errors.append('먹은 시각이 반응 시각보다 뒤예요')
    if not data['symptoms']:
        errors.append('증상을 하나 이상 골라 주세요')
    if len(data['memo']) > MEMO_MAX:
        errors.append(f'메모는 {MEMO_MAX}자까지 적어 주세요')
    photo = files.get('photo')
    if photo:
        if photo.content_type not in REACTION_PHOTO_TYPES:
            errors.append('사진은 JPG · PNG · HEIC 만 올릴 수 있어요')
        if photo.size > REACTION_PHOTO_MB * 1024 * 1024:
            errors.append(f'사진은 {REACTION_PHOTO_MB}MB 까지 올릴 수 있어요')
    return data, errors


def symptom_groups(chosen):
    """위험 증상이 아닌 증상을 계통별로 묶음 → [{'name': '피부 · 점막', 'count': True, 'items': [...]}]"""
    groups = {}
    for sym in symptom_list():
        if not sym['severe']:
            g = groups.setdefault(sym['group'], {'name': sym['group_name'], 'count': sym['group'] in COUNT_GROUPS, 'items': []})
            g['items'].append(dict(sym, on=sym['code'] in chosen))
    return [groups[g] for g in GROUP_ORDER if g in groups] + [v for k, v in groups.items() if k not in GROUP_ORDER]


def reaction_new(request):
    from datetime import datetime, timedelta
    from django.utils import timezone
    now = timezone.localtime().replace(tzinfo=None, second=0, microsecond=0)   # 서버 시간대(Asia/Seoul) 기준 · datetime-local 값과 비교
    fmt = '%Y-%m-%dT%H:%M'
    data = {'food': '', 'picks': [], 'is_new': False, 'symptoms': [], 'memo': '',
            'ate_at': (now - timedelta(minutes=30)).strftime(fmt), 'occurred_at': now.strftime(fmt)}
    errors, show_em = [], []

    if request.method == 'POST':
        data, errors = check_reaction(request.POST, request.FILES, now)
        chosen_em = emergency_names(data['symptoms'])
        # JS 없이 응급 증상을 골라 저장한 경우 → 저장보다 먼저 119 안내 (JS 가 이미 보여 줬으면 seen_em=1)
        if chosen_em and request.POST.get('seen_em') != '1':
            show_em = chosen_em
        elif not errors:
            # (모델 연결 후) Reaction + ReactionSymptom 저장 · 사진은 EXIF 지운 사본만 우리 서버에 (부모만)
            excluded = {f['name'] for f in EXAMPLE_EXCLUDED}
            request.session['allergy_saved'] = {
                'kind': 'reaction',
                'day': datetime.strptime(data['occurred_at'], fmt).strftime('%m.%d'),
                'food': ', '.join(data['foods']),
                'ask': [f for f in data['foods'] if f not in excluded],   # 아직 쉬는 재료가 아닌 것만 물어봄
            }
            url = redirect('allergy:home')['Location']
            return redirect(url + ('#add-ask' if request.session['allergy_saved']['ask'] else ''))

    excluded_names = [f['name'] for f in EXAMPLE_EXCLUDED]
    chips = list(dict.fromkeys(EXAMPLE_PAST_FOODS + excluded_names))
    context = {
        'form': data,
        'errors': errors,
        'food_chips': [{'name': n, 'on': n in data['picks']} for n in chips],
        'symptoms_em': [dict(sym, on=sym['code'] in data['symptoms']) for sym in symptom_list() if sym['severe']],
        'symptom_groups': symptom_groups(data['symptoms']),
        'show_em': show_em,
        'quick_times': QUICK_TIMES,
        'now': now.strftime(fmt),
        'food_max': FOOD_MAX,
        'memo_max': MEMO_MAX,
        'photo_mb': REACTION_PHOTO_MB,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/reaction_new.html', context)


# ─────────────────────────────────────────────
# B06 진료 갈 때 보여주기  (주소: /allergy/clinic/)
# - 검사 결과 · 쉬는 재료 · 반응 기록(사진 · 메모)을 한 장으로 모아 보여 줌 → 브라우저 인쇄 / PDF 저장
# - 새 테이블 없음: 이미 있는 기록을 모아서 보여 주기만 함 (보는 사람: 부모만 · 외부 공유 링크 없음)
# - 기간(?period=3|6|all)은 서버에서 거름, 넣을 항목 칩은 CSS(:has)로 숨김 → 인쇄에도 그대로 반영
# - '물어볼 것' 칸은 저장하지 않음 (인쇄에만 나옴)
# - 기록만 나열하고 "피하세요" 같은 지침은 쓰지 않음
# (모델 연결 후: TestResult · Reaction(+ReactionSymptom) · ExcludedFood 를 child 로 조회, 권한은 부모만)
# ─────────────────────────────────────────────
EXAMPLE_CHILD = {'name': '하루', 'birth': date(2026, 9, 16)}   # 아이 정보 (children 앱 · 이소윤 담당 자리)

# 예시 반응 기록 (reaction 표 자리) · photo: static 안 예시 그림 경로 (실제 아기 사진 아님, 'AI 생성 · 예시' 표시)
#   그림 파일이 아직 없으면 화면에 '예시 사진' 빈 칸이 대신 나옴
EXAMPLE_REACTIONS = [
    {'ate_at': '2026-12-18T10:50', 'occurred_at': '2026-12-18T11:20', 'food': '땅콩버터 빵',
     'symptoms': ['rash', 'swell', 'vomit'], 'memo': '처음 먹어 봄. 30분쯤 뒤 입 주변이 빨개지고 한 번 토함',
     'photo': 'allergy/examples/reaction_rash_1.webp'},
    {'ate_at': '2026-12-13T17:50', 'occurred_at': '2026-12-13T18:05', 'food': '땅콩',
     'symptoms': ['rash'], 'memo': '소량, 1시간 안에 가라앉음',
     'photo': 'allergy/examples/reaction_rash_2.webp'},
    {'ate_at': '2026-12-02T08:40', 'occurred_at': '2026-12-02T09:40', 'food': '밀가루 죽',
     'symptoms': ['cough'], 'memo': '', 'photo': ''},
]
CLINIC_PERIODS = [('3', '3개월'), ('6', '6개월'), ('all', '전체')]
CLINIC_PERIOD_DEFAULT = '6'
CLINIC_REACTION_MAX = 10              # 반응 기록은 최근 10개까지 (넘으면 '외 N건')
CLINIC_PARTS = [('test', '검사 결과'), ('excluded', '쉬는 재료'), ('reaction', '반응 기록'),
                ('photo', '반응 사진'), ('memo', '메모')]


def months_before(day, months):
    """day 에서 months 달 전 날짜 (달 끝이 짧으면 그 달 마지막 날)"""
    import calendar
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    m += 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def after_text(ate, occurred):
    """먹은 시각 → 반응 시각 사이를 '30분 뒤' · '1시간 10분 뒤' 처럼"""
    if not ate or not occurred:
        return '—'
    minutes = int((occurred - ate).total_seconds() // 60)
    h, m = divmod(minutes, 60)
    return (f'{h}시간 ' if h else '') + (f'{m}분 ' if m or not h else '') + '뒤'


def clinic_summary(request):
    from django.contrib.staticfiles import finders
    from django.utils import timezone
    today = timezone.localdate()

    period = request.GET.get('period', CLINIC_PERIOD_DEFAULT)
    if period not in dict(CLINIC_PERIODS):
        period = CLINIC_PERIOD_DEFAULT
    since = None if period == 'all' else months_before(today, int(period))
    # 넣을 항목: 처음 열면 모두 켜짐, 기간 칩으로 다시 불러오면 고른 값 유지
    parts = set(request.GET.getlist('inc')) if 'period' in request.GET else set(dict(CLINIC_PARTS))

    # 검사 결과 (가장 최근 1건 · 기간 안일 때만)
    test = None
    if since is None or EXAMPLE_RESULT['day'] >= since:
        items = EXAMPLE_RESULT['items']
        test = {'day': EXAMPLE_RESULT['day'], 'kind': EXAMPLE_RESULT['kind'], 'items': items,
                'positive': sum(1 for it in items if it['klass'] >= POSITIVE_FROM)}

    # 쉬는 재료 (기간과 상관없이 지금 쉬고 있는 것 모두)
    reason_names = dict(REASONS)
    excluded = [dict(f, reason_name=reason_names[f['reason']]) for f in EXAMPLE_EXCLUDED]

    # 반응 기록 (기간 안 · 최근 순 · 10개까지)
    names = {sym['code']: (sym['label'], sym['severe']) for sym in symptom_list()}
    rows = []
    for r in EXAMPLE_REACTIONS:
        occurred, ate = parse_local_dt(r['occurred_at']), parse_local_dt(r['ate_at'])
        if since and occurred.date() < since:
            continue
        photo_ok = bool(r['photo']) and finders.find(r['photo']) is not None   # 예시 그림 파일이 실제로 있는지
        rows.append({
            'occurred': occurred, 'food': r['food'], 'memo': r['memo'],
            'symptoms': [names[c][0] for c in r['symptoms'] if c in names],
            'emergency': bool(emergency_names(r['symptoms'])),   # B05 와 같은 119 규칙
            'after': after_text(ate, occurred),
            'has_photo': bool(r['photo']), 'photo': r['photo'] if photo_ok else '',
        })
    rows.sort(key=lambda x: x['occurred'], reverse=True)

    context = {
        'child': dict(EXAMPLE_CHILD, days=(today - EXAMPLE_CHILD['birth']).days),
        'today': today, 'since': since,
        'periods': CLINIC_PERIODS, 'period': period,
        'parts': [{'code': c, 'name': n, 'on': c in parts} for c, n in CLINIC_PARTS],
        'test': test, 'positive_from': POSITIVE_FROM,
        'excluded': excluded,
        'reactions': rows[:CLINIC_REACTION_MAX],
        'reaction_more': max(0, len(rows) - CLINIC_REACTION_MAX),
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/clinic_summary.html', context, show_sidebar=False)
