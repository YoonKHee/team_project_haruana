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
- 방법 A (12/24): 사진 전체 대신 '아기 부분'(가장 좋은 얼굴 상자를 몸 쪽으로 넓힘)만 보기
     → 같은 방 · 다른 옷 사진이 덜 섞임 · 옷 색 히스토그램(HSV · 고전 머신러닝 특징)도 섞을 수 있음
     특징 종류(--feature): full(사진 전체 CNN) · crop(아기 부분 CNN) · color(옷 색) · crop+color(둘을 섞음)
- 비교용 KMeans(k 를 미리 정함) 도 있음 → 발표에서 '평균 연결을 고른 이유' 비교
- 모두 로컬 계산 · MobileNetV2 가중치(14MB)는 처음 쓸 때 PC 에 자동으로 받음 (torch 캐시 · git 에 안 들어감)
- torch · scikit-learn 이 없으면: CNN 특징 없이 ①만으로 묶음 (사이트는 그대로 돌아감)
"""
from functools import lru_cache

import numpy as np

from . import quality

THRESH = 0.08       # 평균 연결 기준 (12/24 직접 실험: 옷 색 0.08 → 정답 짝 30/45 · 틀림 0)
EPS = 0.25          # 비교용 DBSCAN 기준
TIME_GAP = 10 * 60  # 초 · 이보다 떨어져 찍으면 다른 덩어리 (✏)
W_FACE, W_SHARP, W_BRIGHT = 0.5, 0.3, 0.2   # 베스트 컷 점수 가중치 (✏ 실험해서 고치기 · 합 1)
CLOSE = 0.05        # 1 · 2등 점수 차가 이보다 작으면 '비슷함' (✏)
GOOD_BRIGHT = 140   # 가장 보기 좋은 밝기 (0~255)
DEFAULT_FEATURE = 'color'   # 기본 특징 (12/24 PC 실험: 옷 색 0.08 → 정답 짝 30/45 · 틀림 0 · CNN 은 비교용)
W_COLOR = 0.5       # crop+color 에서 옷 색 거리 비율 (나머지는 CNN) (✏ 실험해서 고치기)
# 자르는 범위 = (얼굴 위쪽에서 시작 위치, 얼굴 아래로 몇 배, 양옆 몇 배) · 얼굴 높이 · 너비 기준
BODY_BOX = (-0.5, 4.0, 1.5)      # CNN 용 '아기 부분' (얼굴 위 0.5배부터 아래 4배 · 양옆 1.5배)
CLOTHES_BOX = (1.0, 2.5, 0.75)   # 옷 색 용 '옷 부분' (얼굴 1배 아래부터 2.5배 · 양옆 0.75배)
# 12/24 실험 (AI 42장 · 옷 색만): 넓게(-0.5, 4, 1.5) 0.06 → 정답 29 · 틀림 44 / 옷 부분(1, 2.5, 0.75) 0.08 → 정답 30 · 틀림 3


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


# ── 방법 A: 아기 부분 · 옷 색 ──────────────────
def baby_crop(img, face, box=BODY_BOX):
    """얼굴 상자(face['box'])를 기준으로 box 범위를 자른 사진 · 얼굴이 없으면 사진 전체"""
    if not face:
        return img
    H, W = img.shape[:2]
    x, y, w, h = face['box']
    start, down, side = box
    x0, x1 = max(0, int(x - side * w)), min(W, int(x + w + side * w))
    y0, y1 = max(0, int(y + start * h)), min(H, int(y + h + down * h))
    return img[y0:y1, x0:x1] if x1 - x0 > 8 and y1 - y0 > 8 else img


def color_feat(img):
    """옷 색 히스토그램 (HSV 색상 12 × 채도 3 × 밝기 3 = 108칸) → 제곱근 (두 사진의 곱의 합 = 바타차리야 계수)"""
    import cv2
    small = cv2.resize(img, (128, 128), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [12, 3, 3], [0, 180, 0, 256, 0, 256]).ravel()
    return np.sqrt(hist / (hist.sum() + 1e-9))


def make_features(img, face, kinds):
    """kinds(--feature 목록)에 필요한 특징만 계산 → {'full': …, 'crop': …, 'color': …}"""
    need = set('+'.join(kinds).split('+'))
    out = {}
    if 'full' in need:
        out['full'] = embed(img)
    if 'crop' in need:
        out['crop'] = embed(baby_crop(img, face, BODY_BOX))
    if 'color' in need:   # 얼굴이 없으면(뒷모습 등) 옷 위치를 모름 → 옷 색 안 씀 (사진 전체 색은 방 색이라 틀리게 묶임 · 12/24 실험)
        out['color'] = color_feat(baby_crop(img, face, CLOTHES_BOX)) if face else None
        # ※ crop+color 처럼 섞어 쓸 때도 얼굴 없는 사진은 2차 묶기에서 빠지고 dHash 로만 묶임 (의도)
    return out


def use_feature(items, kind):
    """items 의 'feats'(make_features 결과)에서 kind 를 골라 'feat'/'color' 칸에 넣은 새 목록"""
    parts = kind.split('+')
    cnn = next((p for p in parts if p in ('full', 'crop')), None)
    return [dict(i, feat=i['feats'].get(cnn) if cnn else None,
                 color=i['feats'].get('color') if 'color' in parts else None) for i in items]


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
    use_cnn = any(it.get('feat') is not None for it in items)
    use_col = any(it.get('color') is not None for it in items)
    idx = [i for i in range(n) if (not use_cnn or items[i].get('feat') is not None)
           and (not use_col or items[i].get('color') is not None) and (use_cnn or use_col)]
    if len(idx) > 1:                                       # ② CNN 특징 · 옷 색
        try:
            from sklearn.cluster import DBSCAN, AgglomerativeClustering
        except ImportError:
            DBSCAN = None
        if DBSCAN is not None:
            D = np.zeros((len(idx), len(idx)))
            if use_cnn:
                X = np.stack([items[i]['feat'] for i in idx])
                D += np.clip(1 - X @ X.T, 0, 2) * (1 - W_COLOR if use_col else 1)     # 코사인 거리
            if use_col:
                C = np.stack([items[i]['color'] for i in idx])
                D += np.clip(1 - C @ C.T, 0, 1) * (W_COLOR if use_cnn else 1)        # 1 - 바타차리야 계수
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
def pick_best(members, weights=None):
    """members: [{'key', 'face_score', 'sharpness', 'brightness'(, 'detail')}] (한 묶음)
    → {'best': key, 'scores': {key: 점수}, 'close': bool}
    12/24: 'detail'(세부 기준 10개 · album/ml/detail.py)이 있으면 그것으로 고름 · 없으면 예전 3기준
    weights: 부모가 고른 순간의 가중치 (detail.weights_for(group.bestcut_moments)) · None 이면 기본"""
    if any(m.get('detail') for m in members):      # 묶음 전체가 얼굴 없음({})이면 예전 3기준으로 (reviewer 12/24)
        from . import detail
        return detail.pick(members, weights)
    top_sharp = max((m['sharpness'] for m in members), default=0) or 1.0
    scores = {}
    for m in members:
        bright = max(0.0, 1 - abs(m['brightness'] - GOOD_BRIGHT) / GOOD_BRIGHT)
        scores[m['key']] = round(W_FACE * m['face_score'] + W_SHARP * m['sharpness'] / top_sharp
                                 + W_BRIGHT * bright, 3)
    order = sorted(scores, key=lambda k: -scores[k])
    close = len(order) > 1 and scores[order[0]] - scores[order[1]] < CLOSE
    return {'best': order[0], 'scores': scores, 'close': close}
