from django.urls import path
from . import views          # 같은 폴더(album)의 views.py

# 앱 이름표: 템플릿에서 {% url 'album:home' %} 처럼 주소를 만들 때 씀
app_name = 'album'

# 앞부분 'album/' 은 babyproject/urls.py 에서 이미 붙여 줌
# 그래서 여기 '' 는 → /album/ 이 됨
urlpatterns = [
    path('', views.album_home, name='home'),   # A01 앨범 홈  →  /album/
    # 다음 화면은 이렇게 추가
    # path('upload/', views.photo_upload, name='upload'),   # A02 사진 담기 → /album/upload/
]
