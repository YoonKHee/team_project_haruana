from django.apps import AppConfig


class AlbumConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'   # 통합(임시 · 12/28): Django 5.2 기본값(AutoField) 대신 · 6.1 에서 만든 표와 같게
    name = 'album'
