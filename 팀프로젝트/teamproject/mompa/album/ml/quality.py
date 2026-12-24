"""사진 품질 · 지문 (ML 1단계 · 12/24 · 코드: Claude / 기준값: 직접 실험으로 정하기)

쓰는 곳
  - 올릴 때: file_hash → 완전히 같은 파일 막기 ("이미 있는 사진이에요") · Photo.file_hash
  - 올린 뒤: dhash → 거의 같은 사진 1차 비교 (같은 날끼리) · Photo.dhash
             sharpness → 베스트 컷 점수 · 흐린 사진 거르기 · Photo.sharpness
             brightness → 너무 어두운 사진 (업로드 검사 참고)
  - 모두 로컬 계산 (OpenCV · 사진이 밖으로 안 나감)

원리 (발표용 한 줄)
  - 선명도 = 라플라시안 분산: 경계(글자 · 눈썹)가 또렷하면 2차 미분 값이 크게 흔들림 → 분산이 큼 / 흐리면 작음
  - dHash = 8×9 로 줄인 흑백에서 옆 칸보다 밝은지(1/0) 64개 → 16자리 지문 · 두 지문의 다른 비트 수(해밍 거리)가 작으면 비슷한 사진
  - 크기를 512 로 맞춘 뒤 계산 → 큰 사진 · 작은 사진도 같은 기준
"""
import hashlib
import io

import cv2
import numpy as np

SIDE = 512            # 계산 전에 긴 변을 이 크기로 맞춤
BLUR_LIMIT = 60.0     # 선명도가 이보다 작으면 '흐림' (✏ ml_check 로 실험해서 고치기)
DARK_LIMIT = 40.0     # 밝기(0~255 평균)가 이보다 작으면 '어두움' (✏ 실험해서 고치기)
SIMILAR_LIMIT = 10    # dHash 해밍 거리가 이 이하면 '거의 같은 사진' (64비트 중 · ✏ 실험해서 고치기)


def load(src):
    """파일 경로 · bytes · 업로드 파일 → BGR 이미지 (휴대폰 사진 회전(EXIF) 바로잡음) · 못 읽으면 None"""
    from PIL import Image, ImageOps
    try:
        if isinstance(src, (bytes, bytearray)):
            src = io.BytesIO(src)
        elif hasattr(src, 'read') and hasattr(src, 'seek'):
            src.seek(0)
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert('RGB')
            return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def file_hash(data):
    """파일 bytes → SHA-256 (64자) · 한 픽셀만 달라도 다른 값 → '완전히 같은 파일' 막기용"""
    return hashlib.sha256(data).hexdigest()


def _gray(img, side=SIDE):
    """긴 변을 side 로 줄인 흑백 (이미 작으면 그대로)"""
    h, w = img.shape[:2]
    k = side / max(h, w)
    if k < 1:
        img = cv2.resize(img, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def dhash(img, size=8):
    """사진 지문 (16자리 16진수) · 크기 · 밝기를 조금 바꿔도 거의 같은 값"""
    g = cv2.resize(_gray(img), (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).flatten()                 # 오른쪽 칸이 더 밝은가 → 64개 True/False
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return f'{value:0{size * size // 4}x}'


def hamming(a, b):
    """두 지문에서 다른 비트 수 (0 = 같음 · 64 = 정반대)"""
    return bin(int(a, 16) ^ int(b, 16)).count('1')


def is_similar(a, b, limit=SIMILAR_LIMIT):
    return hamming(a, b) <= limit


def sharpness(img):
    """선명도 (라플라시안 분산 · 클수록 선명)"""
    return float(cv2.Laplacian(_gray(img), cv2.CV_64F).var())


def brightness(img):
    """밝기 (흑백 평균 0~255)"""
    return float(_gray(img).mean())


def quality(img):
    """한 번에: {'sharpness', 'brightness', 'blurry', 'dark', 'dhash'}"""
    s, b = sharpness(img), brightness(img)
    return {'sharpness': round(s, 1), 'brightness': round(b, 1),
            'blurry': s < BLUR_LIMIT, 'dark': b < DARK_LIMIT, 'dhash': dhash(img)}


def taken_at(src):
    """사진 EXIF 의 찍은 시간 (datetime) · 없으면 None (AI 생성 사진 · 스크린샷 등)"""
    from datetime import datetime
    from PIL import Image
    try:
        if isinstance(src, (bytes, bytearray)):
            src = io.BytesIO(src)
        elif hasattr(src, 'read') and hasattr(src, 'seek'):
            src.seek(0)
        with Image.open(src) as im:
            ex = im.getexif()
            raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)      # DateTimeOriginal → DateTime
        return datetime.strptime(str(raw).strip(), '%Y:%m:%d %H:%M:%S') if raw else None
    except Exception:
        return None
