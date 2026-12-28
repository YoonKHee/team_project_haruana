import os
import sys
import threading

from django.apps import AppConfig


def _is_web_server():
    """웹 서버로 켜질 때만 True (test · migrate · shell · makemigrations 같은 명령에서는 False)
    - runserver: 자동 재시작이 켜져 있으면 감시용 · 실제 서버 2개가 뜸 → 실제 서버(RUN_MAIN=true)만 · --noreload 면 하나뿐
    - gunicorn · uwsgi 같은 실서버: manage.py 를 거치지 않음"""
    argv = sys.argv
    if len(argv) > 1 and argv[1] == 'runserver':
        return os.environ.get('RUN_MAIN') == 'true' or '--noreload' in argv
    prog = os.path.basename(argv[0]) if argv else ''
    return any(name in prog for name in ('gunicorn', 'uwsgi', 'daphne', 'uvicorn'))


class AllergyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'   # 통합(임시 · 12/28): Django 5.2 기본값(AutoField) 대신 · 6.1 에서 만든 표와 같게
    name = 'allergy'

    def ready(self):
        # 12/23 첫 읽기 30초 없애기: 서버가 켜질 때 결과지 OCR 모델(EasyOCR · hybrid2)을 뒤에서 미리 불러 둠
        #   - 전: 첫 결과지를 올릴 때 불러와서 그 한 장만 30초 더 걸림 (발표 시연에서 멈춘 것처럼 보임)
        #   - 뒤(스레드)에서 → 서버는 바로 켜짐 · 불러오는 중에 올리면 ocr_reader 의 잠금을 기다렸다가 이어서 읽음
        #   - OCR 이 설치 안 된 컴퓨터는 아무 일도 없음 (_load 가 조용히 실패를 기억)
        #   - 끄기: 환경 변수 MOMPA_OCR_PRELOAD=0 (메모리가 부족한 PC) · 결과지는 여전히 우리 서버에서만 읽음
        if os.environ.get('MOMPA_OCR_PRELOAD', '1') == '0' or not _is_web_server():
            return
        from . import ocr_reader
        threading.Thread(target=ocr_reader._load, name='ocr-preload', daemon=True).start()
