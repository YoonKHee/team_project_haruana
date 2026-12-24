"""비슷한 사진 묶기 · 베스트 컷 (ML 3단계 · 12/24 · 코드: Claude / EPS · 가중치: 직접 실험으로 정하기)

흐름 (같은 날 사진끼리)
  ① dHash 거리 ≤ quality.SIMILAR_LIMIT → 바로 같은 묶음 (연사 · 거의 같은 사진)
  ② CNN 특징(사전학습 MobileNetV2 · 1280개 숫자)의 코사인 거리로 DBSCAN → 구도가 조금 다른 같은 장면도 묶음
     (DBSCAN: 묶음 수를 미리 안 정해도 됨 · min_samples=1 → 혼자인 사진도 한 묶음)
  ③ 묶음마다 점수 = 얼굴 W_FACE + 선명도 W_SHARP (묶음 안 1등 대비) + 밝기 W_BRIGHT → 1등이 베스트 컷
     1 · 2등 차이가 CLOSE 보다 작으면 close=True (나중에 LLM 선정 이유 후보 · 7단계)
- 비교용 KMeans(k 를 미리 정함) 도 있음 → 발표에서 'DBSCAN 을 고른 이유' 비교
- 모두 로컬 계산 · MobileNetV2 가중치(14MB)는 처음 쓸 때 PC 에 자동으로 받음 (torch 캐시 · git 에 안 들어감)
- torch · scikit-learn 이 없으면: CNN 특징 없이 ①만으로 묶음 (사이트는 그대로 돌아감)
"""
from functools import lru_cache

import numpy as np

from . import quality

EPS = 0.25          # DBSCAN 코사인 거리 기준 (0 = 같음 · 작을수록 깐깐) (✏ 실험해서 고치기)
W_FACE, W_SHARP, W_BRIGHT = 0.5, 0.3, 0.2   # 베스트 컷 점수 가중치 (✏ 실험해서 고치기 · 합 1)
CLOSE = 0.05        # 1 · 2등 점수 차가 이보다 작으면 '비슷함' (✏)
GOOD_BRIGHT = 140   # 가장 보기 좋은 밝기 (0~255)


# ── ② CNN 특징 ───────────────────────────────
@lru_cache(maxsize=1)
def _cnn():
    """MobileNetV2 (ImageNet 사전학습) 의 특징 부분만 · 없으면 None"""
    try:
        import torch
        from torchvision import models
        net = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.IMAGENET1K_V1)
        net.eval()
        return torch, net.features
    except Exception:
        return None


def cnn_available():
    return _cnn() is not None


def embed(img):
    """사진(BGR) → 1280개 숫자 (길이 1로 맞춤 · 코사인 거리 계산용) · 모델이 없으면 None"""
    got = _cnn()
    if got is None:
        return None
    import cv2
    torch, features = got
    x = cv2.resize(img, (224, 224), interpolation=cv2.INTER_AREA)[:, :, ::-1] / 255.0   # BGR → RGB · 0~1
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]                              # ImageNet 평균 · 표준편차
    t = torch.tensor(x.transpose(2, 0, 1)[None], dtype=torch.float32)
    with torch.no_grad():
        v = features(t).mean(dim=(2, 3))[0].numpy()        # 전역 평균 풀링 → 1280
    return v / (np.linalg.norm(v) + 1e-9)


# ── 묶기 ─────────────────────────────────────
def group_photos(items, eps=EPS, similar=quality.SIMILAR_LIMIT):
    """items: [{'key', 'dhash', 'feat'(1280 숫자 또는 None)}] → 묶음 목록 [[key, …], …] (큰 묶음 먼저)"""
    n = len(items)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j):
        parent[find(i)] = find(j)

    for i in range(n):                                     # ① dHash
        for j in range(i + 1, n):
            if quality.hamming(items[i]['dhash'], items[j]['dhash']) <= similar:
                join(i, j)
    idx = [i for i in range(n) if items[i].get('feat') is not None]
    if len(idx) > 1:                                       # ② DBSCAN (CNN 특징이 있을 때)
        try:
            from sklearn.cluster import DBSCAN
            labels = DBSCAN(eps=eps, min_samples=1, metric='cosine').fit_predict(
                np.stack([items[i]['feat'] for i in idx]))
            first = {}
            for i, lab in zip(idx, labels):
                if lab in first:
                    join(i, first[lab])
                else:
                    first[lab] = i
        except ImportError:
            pass
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(items[i]['key'])
    return sorted(groups.values(), key=lambda g: (-len(g), g[0]))


def kmeans_groups(items, k):
    """비교용: CNN 특징을 KMeans 로 k 묶음 (k 를 미리 정해야 함) · 특징이 없으면 []"""
    idx = [i for i in range(len(items)) if items[i].get('feat') is not None]
    if len(idx) < k:
        return []
    from sklearn.cluster import KMeans
    labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(np.stack([items[i]['feat'] for i in idx]))
    out = {}
    for i, lab in zip(idx, labels):
        out.setdefault(lab, []).append(items[i]['key'])
    return sorted(out.values(), key=lambda g: (-len(g), g[0]))


# ── ③ 베스트 컷 ───────────────────────────────
def pick_best(members):
    """members: [{'key', 'face_score', 'sharpness', 'brightness'}] (한 묶음)
    → {'best': key, 'scores': {key: 점수}, 'close': bool}"""
    top_sharp = max((m['sharpness'] for m in members), default=0) or 1.0
    scores = {}
    for m in members:
        bright = max(0.0, 1 - abs(m['brightness'] - GOOD_BRIGHT) / GOOD_BRIGHT)
        scores[m['key']] = round(W_FACE * m['face_score'] + W_SHARP * m['sharpness'] / top_sharp
                                 + W_BRIGHT * bright, 3)
    order = sorted(scores, key=lambda k: -scores[k])
    close = len(order) > 1 and scores[order[0]] - scores[order[1]] < CLOSE
    return {'best': order[0], 'scores': scores, 'close': close}
