from django.shortcuts import render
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
