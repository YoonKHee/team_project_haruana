"""비슷한 사진 묶기 · 베스트 컷 (ML 3단계 · 12/24 · 코드: Claude / EPS · 가중치: 직접 실험으로 정하기)

흐름
  ⓪ 찍은 시간으로 나누기: 앞 사진과 TIME_GAP(10분) 넘게 떨어지면 다른 덩어리 (시간 없는 사진은 한 덩어리)
  ① dHash 거리 ≤ quality.SIMILAR_LIMIT → 바로 같은 묶음 (연사 · 거의 같은 사진 · 거리 0 으로 둠)
  ② CNN 특징(사전학습 MobileNetV2 · 1280개 숫자)의 코사인 거리로 묶기 (구도가 조금 다른 같은 장면)
     - 기본 'average': 계층 군집(평균 연결) · 묶음 안 모든 사진의 평균 거리 ≤ THRESH 일 때만 합침 → 사슬 안 생김
     - 비교 'dbscan' : min_samples=1 이라 A≈B, B≈C 면 A·B·C 가 한 묶음(사슬) → 비슷한 방 사진이 다 이어짐
       (12/24 PC 실험: eps 0.25 → 42장 중 37장이 한 묶음 · 0.15 → 다른 아기가 섞임 · 0.10 → CNN 효과 없음)
  ③ 묶음마다 점수 = 얼굴 W_FACE + 선명도 W_SHARP (묶음 안 1등 대비) + 밝기 W_BRIGHT → 1등이 베스트 컷
     1 · 2등 차이가 CLOSE 보다 작으면 close=True (나중에 LLM 선정 이유 후보 · 7단계)
- 비교용 KMeans(k 를 미리 정함) 도 있음 → 발표에서 '평균 연결을 고른 이유' 비교
- 모두 로컬 계산 · MobileNetV2 가중치(14MB)는 처음 쓸 때 PC 에 자동으로 받음 (torch 캐시 · git 에 안 들어감)
- torch · scikit-learn 이 없으면: CNN 특징 없이 ①만으로 묶음 (사이트는 그대로 돌아감)
"""
from functools import lru_cache

import numpy as np

from . import quality

THRESH = 0.20       # 평균 연결 기준 (코사인 거리 · 0 = 같음 · 작을수록 깐깐) (✏ ml_check --sweep 으로 정하기)
EPS = 0.25          # 비교용 DBSCAN 기준
TIME_GAP = 10 * 60  # 초 · 이보다 떨어져 찍으면 다른 덩어리 (✏)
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
def split_by_time(items, gap=TIME_GAP):
    """찍은 시간('taken_at' datetime · 없으면 None)으로 덩어리 나누기 → [[item, …], …]"""
    timed = sorted((i for i in items if i.get('taken_at')), key=lambda i: i['taken_at'])
    parts, cur = [], []
    for it in timed:
        if cur and (it['taken_at'] - cur[-1]['taken_at']).total_seconds() > gap:
            parts.append(cur)
            cur = []
        cur.append(it)
    if cur:
        parts.append(cur)
    untimed = [i for i in items if not i.get('taken_at')]
    return parts + ([untimed] if untimed else [])


def _group_part(items, method, thresh, eps, similar):
    n = len(items)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    near = {(i, j) for i in range(n) for j in range(i + 1, n)
            if quality.hamming(items[i]['dhash'], items[j]['dhash']) <= similar}
    for i, j in near:                                      # ① dHash
        parent[find(i)] = find(j)
    idx = [i for i in range(n) if items[i].get('feat') is not None]
    if len(idx) > 1:                                       # ② CNN 특징
        try:
            from sklearn.cluster import DBSCAN, AgglomerativeClustering
        except ImportError:
            DBSCAN = None
        if DBSCAN is not None:
            X = np.stack([items[i]['feat'] for i in idx])
            D = np.clip(1 - X @ X.T, 0, 2)                 # 코사인 거리
            for a, i in enumerate(idx):
                for b, j in enumerate(idx):
                    if (min(i, j), max(i, j)) in near:
                        D[a, b] = 0                        # 지문이 같으면 거리 0
            np.fill_diagonal(D, 0)
            if method == 'dbscan':
                labels = DBSCAN(eps=eps, min_samples=1, metric='precomputed').fit_predict(D)
            else:
                labels = AgglomerativeClustering(n_clusters=None, metric='precomputed', linkage='average',
                                                 distance_threshold=thresh).fit_predict(D)
            first = {}
            for i, lab in zip(idx, labels):
                if lab in first:
                    parent[find(i)] = find(first[lab])
                else:
                    first[lab] = i
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(items[i]['key'])
    return list(groups.values())


def group_photos(items, method='average', thresh=THRESH, eps=EPS, similar=quality.SIMILAR_LIMIT, gap=TIME_GAP):
    """items: [{'key', 'dhash', 'feat'(1280 숫자 또는 None), 'taken_at'(선택)}] → 묶음 목록 [[key, …], …] (큰 묶음 먼저)"""
    out = []
    for part in split_by_time(items, gap):
        out += _group_part(part, method, thresh, eps, similar)
    return sorted(out, key=lambda g: (-len(g), g[0]))


def pair_score(groups, answer):
    """정답 묶음과 비교 (짝 단위) → {'right': 맞게 묶은 짝, 'total': 정답 짝, 'wrong': 틀리게 묶은 짝}"""
    def pairs(gs):
        return {tuple(sorted((a, b))) for g in gs for i, a in enumerate(g) for b in g[i + 1:]}
    got, want = pairs(groups), pairs(answer)
    return {'right': len(got & want), 'total': len(want), 'wrong': len(got - want)}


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
