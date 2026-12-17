from django.shortcuts import render, redirect
from datetime import date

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
    }
    return render(request, 'allergy/allergy_home.html', context)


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
            return redirect('allergy:upload')   # 지금은 B03 이 없어서 같은 화면으로

    context = {
        'errors': errors,
        'max_files': UPLOAD_MAX_FILES,
        'max_mb': UPLOAD_MAX_MB,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render(request, 'allergy/result_upload.html', context)
