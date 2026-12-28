"""ML 모델 파일 받기 (12/24 · 한 번만 · album/ml/models/ 에 저장 · git 에 안 들어감)

    python manage.py ml_models

- YuNet 얼굴 검출 (0.2MB · BSD-3 · github.com/ShiqiYu/libfacedetection.train)
- 이미 있으면 건너뜀 · 못 받아도 사이트는 돌아감 (Haar 로 대체)
"""
import hashlib
import urllib.request

from django.core.management.base import BaseCommand

from album.ml import faces

FILES = [
    # (저장할 곳, 주소, SHA-256 · 받은 파일이 이 값과 다르면 저장 안 함)
    (faces.YUNET, 'https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/master/onnx/yunet_s_640_640.onnx',
     '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
]


class Command(BaseCommand):
    help = 'ML 모델 파일 받기 (얼굴 검출 · album/ml/models/)'

    def handle(self, **_):
        faces.MODEL_DIR.mkdir(parents=True, exist_ok=True)
        for path, url, sha in FILES:
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
                self.stdout.write(f'있음   {path.name}')
                continue
            try:
                data = urllib.request.urlopen(url, timeout=60).read()
                if hashlib.sha256(data).hexdigest() != sha:     # 바뀐 파일 · LFS 안내 글자 · 중간에 끊김
                    raise ValueError('받은 파일이 기대한 파일과 달라요 (저장 안 함)')
                tmp = path.with_suffix('.part')
                tmp.write_bytes(data)
                tmp.replace(path)                                  # 다 받은 뒤에만 바꿔 넣기
                self.stdout.write(self.style.SUCCESS(f'받음   {path.name} ({len(data) // 1024} KB)'))
            except Exception as e:
                self.stdout.write(self.style.WARNING(f'못 받음 {path.name}: {e}'))
        self.stdout.write(f'지금 쓰는 얼굴 검출기: {faces.detector_name()}')
