"""장면 분류 (ML 4단계 · 12/24 · 코드: Claude / 문장 · MIN_CONF: 직접 실험으로 정하기)

CLIP 제로샷: 사진과 문장을 같은 공간(숫자 512개)에 놓는 딥러닝 모델 → 사진이 장면 문장 중 어디에 가장 가까운지
- 학습 없음 (사진으로 모델을 고치지 않음 → '노출 사진으로 학습 금지' 규칙에 안 걸림 · 목욕 사진은 시험에만)
- 사진이 없는 장면(놀이 · 집 안)도 문장만 쓰면 됨
- 모델: open_clip ViT-B-32 (laion2b_s34b_b79k · 약 600MB · 처음 쓸 때 PC 에 자동으로 받음 · git 에 안 들어감)
  라이선스: open_clip 코드 MIT · 가중치 MIT (LAION 모델 카드에 '연구용 · 실제 서비스 전 충분히 시험' 주의가 있음 → 발표 · 시연용, 판단은 참고용)
- 모두 로컬 계산 (사진은 밖으로 안 나감)
- open_clip_torch 가 없거나 모델을 못 받으면 available() = False → 장면 없이 사이트는 그대로 돌아감
"""
import logging
from functools import lru_cache

import numpy as np

MODEL_NAME, PRETRAINED = 'ViT-B-32', 'laion2b_s34b_b79k'
MIN_CONF = 0.4      # 가장 높은 확률이 이보다 낮으면 '분류 안 함' (✏ ml_scene --conf 로 정하기)
SLEEP_FIRST = 0.3   # 잠 확률이 2등 안 + 이 이상이면 '잠' (카시트 · 식탁 의자에서 자는 사진 · 12/24 PC 실험) (✏)

# 장면 → (화면 이름, 문장들) · 문장 여러 개의 평균을 씀 (한 문장보다 안정적) · ✏ 문장을 바꿔 가며 실험
SCENES = {
    'bath':  ('목욕', ['a photo of a baby taking a bath', 'a baby in a bathtub with water and bubbles']),
    'meal':  ('식사', ['a photo of a baby eating food', 'a baby sitting in a high chair with a bowl and spoon','a baby drinking milk from a bottle']),
    'out':   ('외출', ['a photo of a baby outdoors', 'a baby in a stroller or car seat outside the house']),
    'sleep': ('잠',   ['a photo of a sleeping baby', 'a baby asleep in bed with eyes closed','a baby sleeping in a car seat or stroller', "a baby asleep in someone's arms"]),
    'play':  ('놀이', ['a photo of a baby playing with toys', 'a baby holding a toy on a play mat']),
    'home':  ('집 안', ['a photo of a baby at home', 'a baby sitting in the living room']),
}
# 폴더 이름 속 낱말 → 정답 장면 (ml_scene 시험용)
FOLDER_WORDS = {'목욕': 'bath', '식사': 'meal', '외출': 'out', '자는': 'sleep', '잠': 'sleep', '놀이': 'play', '집': 'home'}


def folder_label(name):
    """'아기 식사사진' → 'meal' · 모르는 폴더(베스트컷 등) → None"""
    return next((v for k, v in FOLDER_WORDS.items() if k in name), None)


@lru_cache(maxsize=1)
def _clip():
    """(torch, 모델, 전처리, 장면 문장 특징[장면 수 × 512]) · 못 쓰면 None"""
    try:
        import open_clip
        import torch
        model, _, preprocess = open_clip.create_model_and_transforms(MODEL_NAME, pretrained=PRETRAINED)
        model.eval()
        tok = open_clip.get_tokenizer(MODEL_NAME)
        rows = []
        with torch.no_grad():
            for _, texts in SCENES.values():
                t = model.encode_text(tok(texts)).float()
                t = t / t.norm(dim=-1, keepdim=True)
                m = t.mean(0)
                rows.append(m / m.norm())
        return torch, model, preprocess, torch.stack(rows)
    except Exception as e:      # 없음 · 다운로드 실패 등 → 장면 없이 진행 (이유는 로그에)
        logging.getLogger(__name__).warning('CLIP 을 못 불러옴: %s', e)
        return None


# 얼굴 상태 (베스트 컷 세부 기준 · 12/24 · album/ml/detail.py) · 얼굴 부분만 잘라서 넣음
TRAITS = {
    'eyes_open': (['a close-up photo of a baby with eyes open', 'a baby with wide open eyes'],
                  ['a close-up photo of a baby with eyes closed', 'a baby blinking with eyes shut']),
    'smile': (['a close-up photo of a smiling baby', 'a happy laughing baby face'],
              ['a close-up photo of a crying baby', 'a baby with a neutral expression']),
    # 12/24 추가 3개
    'calm': (['a close-up photo of a calm baby', 'a baby with a relaxed neutral face'],          # 안 울음 (웃음과 안 겹치게 · reviewer 12/24)
             ['a close-up photo of a crying baby', 'a baby crying with tears and an open mouth']),
    'face_clear': (['a baby face fully visible and unobstructed', 'a close-up of the whole baby face with nothing in front of it'],
                   ['a baby face partly covered by a hand', 'a baby face hidden behind a toy or a bottle']),
    'look_cam': (['a baby looking straight at the camera', 'a baby making eye contact with the camera'],
                 ['a baby looking away from the camera', 'a baby looking down or to the side']),
    # 12/24 '보고 싶은 순간' · 생생한 표정 (울음 · 놀람 · 찡그림도 높게)
    'expressive': (['a baby with a strong emotional expression', 'a baby crying or looking very surprised'],
                   ['a baby with a calm blank expression', 'a baby with an expressionless face']),
}

# 사진 전체를 보는 기준 (12/24 '보고 싶은 순간' · 얼굴 부분이 아니라 사진 전체를 넣음)
IMAGE_TRAITS = {
    'full_body': (['a photo showing the whole body of a baby from head to toe', 'a full-length photo of a baby'],
                  ['a close-up photo of a baby face', 'a photo of a baby cropped at the chest']),
    'playing': (['a baby playing with a toy', 'a baby reaching for and grabbing a toy',
                 'a baby looking at a picture book', 'a baby stacking blocks', 'a toddler drawing with crayons'],
                ['a baby sitting still and doing nothing', 'a baby resting quietly']),
    # 12/24 순간 5개 더
    'growing': (['a baby standing up holding onto furniture', 'a baby crawling on the floor',
                 'a toddler taking first steps', 'a baby rolling over onto the tummy'],
                ['a baby lying on the back', 'a baby sitting still']),
    'outdoor': (['a baby outdoors in a park', 'a baby at the beach', 'a baby at a playground',
                 'a baby in the snow', 'a baby under cherry blossoms', 'a baby among autumn leaves', 'a baby playing in water outdoors'],
                ['a baby indoors in a living room', 'a baby in a bedroom']),
    'special_day': (['a baby with a birthday cake', 'a baby wearing a traditional korean hanbok',
                     'a first birthday party table', 'a baby with colorful balloons'],
                    ['an ordinary day at home with a baby', 'a baby in everyday clothes']),
    'eating': (['a baby eating baby food with a spoon', 'a baby eating a snack', 'a baby in a high chair having a meal'],
               ['a baby not eating', 'a baby playing on the floor']),
    'held': (['a baby held in a parent\'s arms', 'a parent hugging a baby', 'a baby carried on a parent\'s back'],
             ['a baby alone on the floor', 'a baby sitting by itself']),
    'sleeping': (['a photo of a sleeping baby with eyes closed', 'a baby asleep'],
                 ['a photo of an awake baby', 'a baby with open eyes looking around']),
}


@lru_cache(maxsize=2)
def _trait_text(kind='face'):
    """{기준: (예 문장 특징, 아니오 문장 특징)} · kind: 'face'(TRAITS) · 'image'(IMAGE_TRAITS) · CLIP 이 없으면 None"""
    got = _clip()
    if got is None:
        return None
    torch, model, _, _ = got
    import open_clip
    tok = open_clip.get_tokenizer(MODEL_NAME)
    out = {}
    with torch.no_grad():
        for k, (yes, no) in (TRAITS if kind == 'face' else IMAGE_TRAITS).items():
            pair = []
            for texts in (yes, no):
                t = model.encode_text(tok(texts)).float()
                t = t / t.norm(dim=-1, keepdim=True)
                m = t.mean(0)
                pair.append(m / m.norm())
            out[k] = torch.stack(pair)
    return out


def traits(img, kind='face'):
    """kind='face': 얼굴 부분(BGR) → TRAITS 점수 / 'image': 사진 전체 → IMAGE_TRAITS 점수 (0~1 · CLIP 이 없으면 {})"""
    got, text = _clip(), _trait_text(kind)
    v = _encode(img) if got is not None and text is not None else None
    if v is None:
        return {}
    torch = got[0]
    with torch.no_grad():
        return {k: round(float((100.0 * v @ t.T).softmax(dim=-1)[0][0]), 3) for k, t in text.items()}


def available():
    return _clip() is not None


# 같은 사진을 CLIP 이 두 번 읽지 않게 (장면 분류 + 베스트 컷 사진 전체 기준 · 12/28)
# 업로드는 inspect(장면) 를 모든 사진에 먼저 하고 group_day(베스트 컷) 를 나중에 하므로, 하루치를 다 기억할 만큼
# 특징 하나 = 숫자 512개(약 2KB) → 500장 ≈ 1MB · 같은 프로세스 안에서만 (서버를 다시 켜면 비워짐)
ENCODE_KEEP = 500
_encoded = {}
import threading
_encoded_lock = threading.Lock()      # 동시 요청 · 백그라운드 스레드에서 같이 써도 안전하게 (reviewer)


def _img_key(img):
    """사진(BGR 배열) → 짧은 지문 (모양 + 7칸마다 고른 픽셀의 SHA-1 · 전체를 해시하는 것보다 빠름)"""
    import hashlib
    return img.shape, hashlib.sha1(np.ascontiguousarray(img[::7, ::7]).tobytes()).hexdigest()


def _encode(img):
    """사진(BGR) → CLIP 이미지 특징(길이 1) · 같은 사진이면 기억한 값 · 모델이 없으면 None"""
    got = _clip()
    if got is None:
        return None
    key = _img_key(img)
    with _encoded_lock:
        v = _encoded.get(key)
    if v is not None:
        return v
    import cv2
    from PIL import Image
    torch, model, preprocess, _ = got
    x = preprocess(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))).unsqueeze(0)
    with torch.no_grad():
        v = model.encode_image(x).float()
        v = v / v.norm(dim=-1, keepdim=True)
    with _encoded_lock:
        if len(_encoded) >= ENCODE_KEEP:
            _encoded.pop(next(iter(_encoded)), None)      # 가장 먼저 넣은 것부터 버림
        _encoded[key] = v
    return v


def classify(img, min_conf=None):
    """사진(BGR) → {'scene': 'meal' 또는 None, 'conf': 0~1, 'probs': {장면: 확률}} · 모델이 없으면 None"""
    got = _clip()
    if got is None:
        return None
    torch, text = got[0], got[3]
    v = _encode(img)            # 같은 사진을 베스트 컷 점수에서 또 읽지 않게
    with torch.no_grad():
        probs = (100.0 * v @ text.T).softmax(dim=-1)[0].numpy()
    return finish({k: round(float(v), 3) for k, v in zip(SCENES, probs)}, min_conf)


def finish(p, min_conf=None):
    """확률 → 결과 · 확신도는 가장 높은 확률 (잠 우선으로 2등을 골라도 '분류 안 함'이 되지 않게 · reviewer 12/24)"""
    top = pick(p)
    conf = max(p.values())
    limit = MIN_CONF if min_conf is None else min_conf
    return {'scene': top if conf >= limit else None, 'top': top, 'conf': conf, 'probs': p}


def pick(probs):
    """확률 {장면: 값} → 고른 장면 · 1등이 기본, 잠이 2등 안 + SLEEP_FIRST 이상이면 잠
    (아기 상태(잠)가 장소(외출 · 집 안)보다 부모에게 중요한 정보 · 12/24 결정)"""
    order = sorted(probs, key=probs.get, reverse=True)
    if 'sleep' in order[:2] and probs['sleep'] >= SLEEP_FIRST:
        return 'sleep'
    return order[0]


def evaluate(rows, min_conf):
    """rows: [(정답, 1등 장면, 확신도)] → 정확도 · 분류 안 함 비율 · 혼동 행렬 {정답: {예측: 수}}
    정확도 = 분류한 사진 중 맞은 비율 · 분류 안 한 사진은 '모름'으로 따로 셈"""
    conf_m, done, right = {}, 0, 0
    for truth, pred, conf in rows:
        p = pred if conf >= min_conf else '모름'
        conf_m.setdefault(truth, {}).setdefault(p, 0)
        conf_m[truth][p] += 1
        if p != '모름':
            done += 1
            right += p == truth
    n = len(rows)
    return {'n': n, 'done': done, 'right': right,
            'acc': right / done if done else 0.0, 'skip': (n - done) / n if n else 0.0, 'matrix': conf_m}
