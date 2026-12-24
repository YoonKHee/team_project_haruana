"""얼굴 검출 · 얼굴 점수 (ML 2단계 · 12/24 · 코드: Claude / 점수 가중치 · 기준: 직접 실험으로 정하기)

- '어디에 얼굴이 있나'만 찾음 (누구인지 알아보는 얼굴 인식 아님 · 얼굴 정보는 저장 안 하고 점수만 Photo.face_score)
- 모두 로컬 계산 (사진이 서버 밖으로 안 나감)

검출기 (있는 것 중 앞에서부터 씀 · 모델 파일은 `python manage.py ml_models` 로 받음 · git 에 안 넣음)
  1) YuNet  (딥러닝 CNN · 0.2MB · BSD-3 · 만든 사람 Shiqi Yu · OpenCV FaceDetectorYN 으로 읽음 · OpenCV 4.8 · 5 모두)
  2) Haar Cascade (고전 머신러닝 AdaBoost · OpenCV 4 에 들어 있음 · 파일 받을 필요 없음 · 옆얼굴 · 아기 얼굴에 약함)
     ※ OpenCV 5 에는 Haar 가 빠짐 → YuNet 파일이 없으면 'none' (얼굴 점수 0 · 얼굴 없음 판정은 안 함)

얼굴 점수 (0~1 · 베스트 컷에 씀 · 화면엔 안 보임)
  = 얼굴마다 확신도 × (크기 W_SIZE + 얼굴 부분 선명도 W_SHARP + 가운데 W_CENTER) → 가장 높은 얼굴 하나
"""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from . import quality

MODEL_DIR = Path(__file__).resolve().parent / 'models'
YUNET = MODEL_DIR / 'yunet_s_640_640.onnx'

DETECT_SIDE = 640      # 검출 전에 긴 변을 이 크기로 (빠르게)
MIN_CONF = 0.6         # 이보다 확신이 낮으면 얼굴로 안 셈 (✏ 실험해서 고치기)
W_SIZE, W_SHARP, W_CENTER = 0.4, 0.4, 0.2   # 점수 가중치 (✏ 실험해서 고치기 · 합 1)
SIZE_FULL = 0.12       # 얼굴이 사진 넓이의 12% 이상이면 크기 점수 만점
SHARP_FULL = 300.0     # 얼굴 부분 선명도가 이 이상이면 선명도 만점

try:   # OpenCV 5 가 사진마다 찍는 '[ WARN ] setPreferableTarget …' 줄 끄기 (동작과 상관없는 알림)
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass


@lru_cache(maxsize=1)
def _yunet_bytes():
    # 파일을 bytes 로 읽어서 넘김 (Windows 에서 OpenCV 가 한글 경로('팀프로젝트')를 못 여는 문제 피하기 · 12/24)
    return np.frombuffer(YUNET.read_bytes(), np.uint8)


@lru_cache(maxsize=1)
def _haar():
    return cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')


def detector_name():
    """지금 쓰는 검출기 이름"""
    if YUNET.exists() and hasattr(cv2, 'FaceDetectorYN'):
        return 'yunet'
    return 'haar' if hasattr(cv2, 'CascadeClassifier') else 'none'


def _small(img):
    h, w = img.shape[:2]
    k = min(1.0, DETECT_SIDE / max(h, w))
    if k < 1:
        img = cv2.resize(img, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
    return img, k


def find_faces(img, use=None):
    """사진(BGR) → 얼굴 목록 [{'box': (x, y, w, h), 'conf': 0~1, 'marks': 눈코입 5점(YuNet 만)}] (원래 사진 좌표 · 큰 얼굴 먼저)"""
    use = use or detector_name()
    small, k = _small(img)
    sh, sw = small.shape[:2]
    found = []
    if use == 'yunet':
        det = cv2.FaceDetectorYN.create('onnx', _yunet_bytes(), np.empty(0, np.uint8), (sw, sh), MIN_CONF, 0.3, 50)
        _, rows = det.detect(small)
        for r in (rows if rows is not None else []):
            found.append(((r[0], r[1], r[2], r[3]), float(r[-1]), r[4:14]))   # r[4:14] = 눈 2 · 코 · 입꼬리 2 (x, y)
    elif use == 'haar':
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        for (x, y, w, h) in _haar().detectMultiScale(gray, 1.1, 5, minSize=(40, 40)):
            found.append(((x, y, w, h), 0.8, None))   # Haar 는 확신도 · 눈코입 점이 없어서 고정값 · None
    faces = []
    H, W = img.shape[:2]
    for (x, y, w, h), conf, marks in found:
        x, y, w, h = (max(0, int(round(v / k))) for v in (x, y, w, h))
        w, h = min(w, W - x), min(h, H - y)
        if w > 4 and h > 4:
            f = {'box': (x, y, w, h), 'conf': round(conf, 3)}
            if marks is not None:     # 원래 사진 좌표로 [(x, y) × 5]: 오른눈 · 왼눈 · 코 · 입 오른쪽 · 입 왼쪽
                f['marks'] = [(float(marks[i]) / k, float(marks[i + 1]) / k) for i in range(0, 10, 2)]
            faces.append(f)
    return sorted(faces, key=lambda f: -f['box'][2] * f['box'][3])


def _one(img, f):
    """얼굴 하나의 점수"""
    H, W = img.shape[:2]
    x, y, w, h = f['box']
    size = min(1.0, (w * h) / (W * H) / SIZE_FULL)
    crop = cv2.resize(img[y:y + h, x:x + w], (128, 128), interpolation=cv2.INTER_AREA)
    sharp = min(1.0, quality.sharpness(crop) / SHARP_FULL)
    cx, cy = x + w / 2, y + h / 2
    center = 1.0 - min(1.0, np.hypot(cx - W / 2, cy - H / 2) / np.hypot(W / 2, H / 2))
    return f['conf'] * (W_SIZE * size + W_SHARP * sharp + W_CENTER * center)


def face_score(img, faces=None):
    """얼굴 점수 0~1 (얼굴 없으면 0) · 얼굴이 여러 개면 점수가 가장 높은 얼굴 하나 (12/24 결정)"""
    faces = find_faces(img) if faces is None else faces
    if not faces:
        return 0.0
    return round(max(_one(img, f) for f in faces), 3)


def best_face(img, faces):
    """점수가 가장 높은 얼굴 (없으면 None) · 베스트 컷 · 아기 부분 자르기에 씀"""
    return max(faces, key=lambda f: _one(img, f)) if faces else None


def analyze(img):
    """한 번에: {'detector', 'faces': 수, 'face_score', 'no_face', 'best': 가장 좋은 얼굴 또는 None, 'list': 얼굴 목록}"""
    faces = find_faces(img)
    use = detector_name()
    return {'detector': use, 'faces': len(faces), 'best': best_face(img, faces), 'list': faces,
            'face_score': face_score(img, faces), 'no_face': use != 'none' and not faces}   # 검출기가 없으면 '얼굴 없음'으로 거르지 않음
