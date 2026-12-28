
from django.urls import include, path
from django.conf.urls.static import static
from . import views

app_name='record'

urlpatterns = [
    # 통합(임시 · 12/28): 육아 기록 대시보드 (나은철 님 홈 기록 화면)
    path('', views.dashboard, name='dashboard'),
    # 기록 입력 화면
    path('sleep_data/', views.sleep_data,name='sleep_data'),
    path('feeding_data/', views.feeding_data,name='feeding_data'),
    # 수면 직접 입력 저장
    path('sleep_save/', views.sleep_save,name='sleep_save'),
    # 실시간 수면 시작
    path('sleep_timer_start/', views.sleep_timer_start,name='sleep_timer_start'),
    # 실시간 수면 종료
    path('sleep_timer_end/', views.sleep_timer_end,name='sleep_timer_end'),
    # 현재 수면 상태 조회
    path('sleep_timer_state/', views.sleep_timer_state,name='sleep_timer_state'),
    # 수유 직접 입력 저장
    path('feeding_save/', views.feeding_save,name='feeding_save'),
#---------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------
    # 실시간 수유 시작
    path('feeding_timer_start/', views.feeding_timer_start,name='feeding_timer_start'),     #요청 방식 POST
    # 실시간 수유 종료
    path('feeding_timer_end/', views.feeding_timer_end,name='feeding_timer_end'),           #요청 방식 POST
    # 실시간 수유 상태 조회
    path('feeding_timer_state/', views.feeding_timer_state,name='feeding_timer_state'),     #요청 방식 GET
    # 실시간 수유 최종 저장
    path('feeding_timer_complete/', views.feeding_timer_complete,name='feeding_timer_complete'),    #요청 방식 POST
    # 실시간 수유 기록 삭제
    path('feeding_timer_discard/', views.feeding_timer_discard,name='feeding_timer_discard'),       #요청 방식 POST
#---------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------
    # 기저귀 직접 입력 저장
    path('diaper_save/', views.diaper_save, name='diaper_save'),
#---------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------
    # 행동기록 페이지
    path('record_list/', views.record_list, name='record_list'),
]


