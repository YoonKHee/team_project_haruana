from django.urls import path
from . import views

app_name = 'album'

urlpatterns = [
    path('', views.album_home, name='home'),   # A01 앨범 홈  →  /album/
]
