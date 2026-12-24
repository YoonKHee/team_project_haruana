"""베스트 컷 세부 기준 10개 (12/24 · 코드: Claude / 가중치 W: 직접 실험으로 정하기)

큰 그림
  묶음 안에서 '더 잘 나온 사진'을 10가지 기준으로 나눠 보고, 1 · 2등의 가장 큰 차이로 이유 한 줄을 만듦
  → 사진을 밖으로 보내지 않음 (모두 우리 서버 · GPT 선정 이유를 대신함 · 12/24 사용자 결정)

기준 (모두 0~1 · 가장 좋은 얼굴 하나 기준)
  face_sharp  얼굴 부분 선명도 (배경이 흐린 건 상관없게)
  face_bright 얼굴 밝기 (역광 · 너무 어두움 · 하얗게 날림)
  face_size   얼굴 크기 (사진 넓이 대비)
  frontal     정면인지 (YuNet 눈 2 · 코 점: 두 눈 가운데와 코가 가까울수록 정면)
  not_cut     얼굴이 사진 가장자리에 잘리지 않았는지
  eyes_open   눈을 떴는지 (CLIP 제로샷 · 얼굴 부분 · PC 에서만)
  smile       웃는 표정인지 (CLIP 제로샷 · 얼굴 부분 · PC 에서만)
  calm        울지 않는지 (CLIP · 웃음은 '웃음 대 울음+무표정'이라 무표정과 울음을 구별 못 해서 추가 · 12/24)
  face_clear  손 · 장난감 · 젖병이 얼굴을 가리지 않았는지 (CLIP · 12/24)
  look_cam    카메라를 보는지 (CLIP · 정면은 고개 방향, 이건 눈길 · 12/24)
  못 구한 기준(얼굴 없음 · CLIP 없음 · 눈코입 점 없음)은 빼고, 남은 기준의 가중치로 다시 나눔
"""
import numpy as np

from . import faces, quality

W = {'face_sharp': 0.20, 'eyes_open': 0.15, 'frontal': 0.10, 'smile': 0.10,   # ✏ 직접 실험으로 정하기 (--wdetail)
     'face_bright': 0.05, 'face_size': 0.05, 'not_cut': 0.05,
     'calm': 0.15, 'face_clear': 0.10, 'look_cam': 0.05}          # 12/24 추가 3개 (합 1 · 있는 기준만 다시 나눔)
GOOD_BRIGHT = 140   # 얼굴이 가장 보기 좋은 밝기 (0~255 · ✏)
FRONTAL_LIMIT = 0.5  # 코가 두 눈 가운데에서 눈 사이 거리의 이만큼 벗어나면 정면 점수 0 (✏)
EDGE = 2            # 얼굴 상자가 가장자리에서 이 픽셀 안이면 '잘림'
CLOSE = 0.05        # 1 · 2등 차이가 이보다 작으면 '비슷함' (bestcut.CLOSE 와 같게)
SAME = 0.02         # 이유를 만들 만한 차이가 이보다 작으면 '고르게 잘 나왔어요'

TEXT = {
    'face_sharp': '얼굴이 흔들림 없이 또렷해요',
    'face_bright': '얼굴이 알맞게 밝아요',
    'face_size': '얼굴이 크게 잘 보여요',
    'frontal': '정면을 보고 있어요',
    'not_cut': '얼굴이 잘리지 않았어요',
    'eyes_open': '눈을 뜨고 있어요',
    'smile': '웃는 표정이에요',
    'calm': '울지 않고 편안한 표정이에요',
    'face_clear': '얼굴이 가려지지 않았어요',
    'look_cam': '카메라를 보고 있어요',
}
EVEN_TEXT = '비슷한 사진 중 가장 고르게 잘 나왔어요'


def _frontal(face):
    m = face.get('marks')
    if not m:
        return None
    (rx, ry), (lx, ly), (nx, ny) = m[0], m[1], m[2]
    eye = np.hypot(lx - rx, ly - ry)
    if eye < 1:
        return None
    off = abs(nx - (rx + lx) / 2) / eye
    return round(max(0.0, 1 - off / FRONTAL_LIMIT), 3)


def scores(img, face, use_clip=True):
    """사진(BGR) + 가장 좋은 얼굴 → {기준: 0~1} (얼굴이 없으면 {})"""
    if not face:
        return {}
    H, W_ = img.shape[:2]
    x, y, w, h = face['box']
    import cv2
    crop = cv2.resize(img[y:y + h, x:x + w], (128, 128), interpolation=cv2.INTER_AREA)
    out = {
        'face_sharp': round(min(1.0, quality.sharpness(crop) / faces.SHARP_FULL), 3),
        'face_bright': round(max(0.0, 1 - abs(quality.brightness(crop) - GOOD_BRIGHT) / GOOD_BRIGHT), 3),
        'face_size': round(min(1.0, (w * h) / (W_ * H) / faces.SIZE_FULL), 3),
        'not_cut': 0.0 if (x <= EDGE or y <= EDGE or x + w >= W_ - EDGE or y + h >= H - EDGE) else 1.0,
    }
    fr = _frontal(face)
    if fr is not None:
        out['frontal'] = fr
    if use_clip:
        from . import scene
        pad = int(0.3 * max(w, h))      # 얼굴보다 조금 넓게 (눈 · 입이 잘 보이게)
        big = img[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        out.update(scene.traits(big))
    return out


def total(d, weights=None):
    """세부 점수 → 하나의 점수 0~1 (있는 기준만 · 가중치 다시 나눔)"""
    weights = weights or W
    keys = [k for k in d if k in weights]
    if not keys:
        return 0.0
    return round(sum(weights[k] * d[k] for k in keys) / sum(weights[k] for k in keys), 3)


def pick(members, weights=None):
    """members: [{'key', 'detail': {...}}] → {'best', 'scores', 'close'} (bestcut.pick_best 와 같은 모양)"""
    sc = {m['key']: total(m.get('detail') or {}, weights) for m in members}
    order = sorted(sc, key=lambda k: -sc[k])
    close = len(order) > 1 and sc[order[0]] - sc[order[1]] < CLOSE
    return {'best': order[0], 'scores': sc, 'close': close}


def reason(best, second, weights=None):
    """1등 · 2등 세부 점수 → 이유 한 줄 (둘 다 가진 기준 중 '가중치 × 차이'가 가장 큰 것) · 못 만들면 None"""
    weights = weights or W
    common = [k for k in best if k in second and k in weights]
    if not common:
        return None
    gain = {k: weights[k] * (best[k] - second[k]) for k in common}
    k = max(gain, key=gain.get)
    return TEXT[k] if gain[k] >= SAME else EVEN_TEXT
