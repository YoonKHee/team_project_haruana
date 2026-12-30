from django.urls import path
from . import views          # 같은 폴더(album)의 views.py

# 앱 이름표: 템플릿에서 {% url 'album:home' %} 처럼 주소를 만들 때 씀
app_name = 'album'

# 앞부분 'album/' 은 mompa/urls.py 에서 이미 붙여 줌
# 그래서 여기 '' 는 → /album/ 이 됨
urlpatterns = [
    path('', views.album_home, name='home'),   # A01 앨범 홈  →  /album/
    path('upload/', views.photo_upload, name='upload'),   # A02 사진 담기 → /album/upload/
    path('upload/consent/', views.photo_consent, name='photo_consent'),   # A02 베스트 컷 이유 AI 동의 (POST) → 사진 담기로
    path('review/', views.photo_review, name='review'),   # A08 확인이 필요한 사진 → /album/review/
    path('calendar/', views.album_calendar, name='calendar'),   # A03 앨범 달력 → /album/calendar/
    path('day/<str:day>/', views.album_day, name='day'),   # A03-1 날짜별 보기 → /album/day/2026-12-07/
    path('best-moments/', views.best_moments, name='best_moments'),   # A03-1 베스트 고르는 기준 저장 (POST) → 그 날짜로
    path('scenes/', views.album_scenes, name='scenes'),   # A10 장면별 → /album/scenes/?place=out&act=meal
    path('firsts/', views.album_firsts, name='firsts'),   # A11 첫 순간 → /album/firsts/
    path('trash/', views.album_trash, name='trash'),   # A12 휴지통 → /album/trash/
    path('photo/<uuid:public_id>/', views.photo_detail, name='photo'),   # A04 사진 상세 → /album/photo/<UUID>/
    path('photo/<uuid:public_id>/file/', views.photo_file, name='photo_file'),   # 사진 파일 (권한 확인 · 512px 는 ?size=thumb · 12/29)
    path('photo/<uuid:public_id>/download/', views.photo_download, name='photo_download'),   # A04 사진 저장 → 파일 내려받기
    path('family/', views.family_manage, name='family'),   # A05 가족 관리 (부모) → /album/family/
    path('join/', views.family_join, name='join'),   # A07 가족 참여 (가입) → /album/join/?code=...
    path('wait/', views.family_wait, name='wait'),   # A09 승인 대기 (가족) → /album/wait/
    path('news/', views.news_latest, name='news_latest'),   # A06 가장 최근 신문으로 → /album/news/
    path('news/make/', views.news_make, name='news_make'),   # A06 신문 만들기 (부모 · POST day=YYYY-MM-DD)
    path('news/month/<str:ym>/', views.news_month, name='news_month'),   # A06 월별 신문 모아보기 · PDF → /album/news/month/2026-12/
    path('news/<uuid:public_id>/', views.news_detail, name='news'),   # A06 오늘의 신문 → /album/news/<UUID>/
]
