from django.urls import path
from . import access, views          # 같은 폴더(allergy)의 views.py

# 앱 이름표: 템플릿에서 {% url 'allergy:home' %} 처럼 주소를 만들 때 씀
app_name = 'allergy'

# 앞부분 'allergy/' 는 mompa/urls.py 에서 붙여 줌
urlpatterns = [
    path('dev-login/', access.dev_login, name='dev_login'),   # 혼자 판 전용 시연 계정 들어가기 (DEBUG 만 · 팀에 합칠 때 지우기 · 12/29)
    path('', views.allergy_home, name='home'),   # B01 알레르기 홈 → /allergy/
    path('upload/', views.result_upload, name='upload'),   # B02 결과지 올리기 → /allergy/upload/
    path('result/<uuid:public_id>/', views.result_check, name='result'),   # B03 읽은 결과 확인 → /allergy/result/<UUID>/
    path('result/<uuid:public_id>/status/', views.result_status, name='result_status'),   # B03 읽는 중 → 상태 묻기 (JSON · 12/22)
    path('result/<uuid:public_id>/masked/', views.result_masked, name='result_masked'),   # 가린 사본 (부모만 · 12/28)
    path('manual/', views.result_manual, name='manual'),   # B04 직접 입력 → /allergy/manual/ · 빠진 재료 추가는 ?to=<결과 UUID>
    path('reaction/', views.reaction_new, name='reaction'),   # B05 반응 기록 · 응급 안내 → /allergy/reaction/
    path('reaction/<uuid:public_id>/photo/', views.reaction_photo, name='reaction_photo'),   # 반응 사진 (부모만 · 12/28)
    path('clinic/', views.clinic_summary, name='clinic'),   # B06 진료 갈 때 보여주기 → /allergy/clinic/ · 기간 ?period=3|6|all
    path('tests/', views.test_list, name='tests'),   # 검사 기록 목록 → /allergy/tests/
    path('reactions/', views.reaction_list, name='reactions'),   # 반응 기록 목록 → /allergy/reactions/ · 재료 ?food=땅콩
    path('excluded/', views.excluded_edit, name='excluded'),   # 쉬는 재료 고치기 → /allergy/excluded/
]
