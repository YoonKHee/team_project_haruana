"""업로드 흐름에서 부를 함수 모음 (12/24 · DB 는 건드리지 않음 → 저장은 views 에서 직접 · views photo_upload ✍ 참고)

① 올릴 때 (사진마다 · 요청 안에서 · 빠름)       prepare(data)      → 파일 지문 · 사진 지문 · 찍은 시간 · 깨끗한 사본 · 512px 사본
② 올린 뒤 (사진마다 · 뒤에서 · 느림 1~2초)       inspect(data)      → 검사 결과(통과 / 확인 필요 + 이유) · 선명도 · 얼굴 점수 · 장면
③ 하루 사진이 모이면 (아이 + 날짜마다 · 뒤에서)  group_day(items)   → 비슷한 사진 묶음 + 베스트 컷
- 모두 로컬 계산 · 사진으로 학습하지 않음 · 밖으로 보내지 않음
"""
import io

from . import bestcut, detail, faces, quality, review, scene

THUMB_SIDE = 512
MAX_PIXELS = 50_000_000     # 이보다 큰 사진(5천만 화소)은 받지 않음 (메모리 보호)

try:                        # 아이폰 HEIC 사진 (pip install pillow-heif 했을 때만 · 없으면 HEIC 는 '읽지 못했어요')
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass


def _rgb(im):
    """회전 바로잡고 RGB 로 · 투명한 부분은 흰 바탕 (검게 되지 않게)"""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(im)
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGB', im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        return bg
    return im.convert('RGB')


def _jpeg(im):
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=90)      # exif · 주석 등을 안 넘기면 모두 빠진 채 저장됨
    return out.getvalue()


def clean_copy(data, side=None):
    """EXIF(GPS · 기기 정보) · 주석을 모두 지운 JPEG 사본 · side 를 주면 긴 변을 그 크기로 (512px 사본)"""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        im = _rgb(im)
        if side:
            im.thumbnail((side, side))
        return _jpeg(im)


def prepare(data):
    """① 올릴 때 → Photo 칸 값 + 저장할 사본 (못 읽는 · 너무 큰 파일이면 None) · 사진은 한 번만 풂"""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                return None
            full = _rgb(im)
    except Exception:
        return None
    thumb = full.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE))
    import cv2
    import numpy as np
    small = cv2.cvtColor(np.asarray(thumb), cv2.COLOR_RGB2BGR)   # 지문은 512px 로 계산해도 같음 (quality 가 512 로 줄여 씀)
    return {
        'file_hash': quality.file_hash(data),      # 같은 값이 이미 있으면 '이미 있는 사진이에요'
        'dhash': quality.dhash(small),
        'taken_at': quality.taken_at(data),        # 없으면 None (DB 저장 전에 시간대 붙이기: timezone.make_aware)
        'image_bytes': _jpeg(full),                # GPS · 주석 지운 원본 크기 사본 → Photo.image
        'thumb_bytes': _jpeg(thumb),               # 512px 사본 → Photo.thumbnail
    }


def inspect(data):
    """② 올린 뒤 검사 → {'review_status', 'review_reason', 'scene', 'scene_conf', 'face_score', 'sharpness'}"""
    img = quality.load(data)
    if img is None:
        return {'review_status': 'flagged', 'review_reason': 'blurry', 'scene': None,
                'scene_conf': None, 'face_score': 0.0, 'sharpness': 0.0}
    return review.check(img)


def group_day(items, gap=bestcut.TIME_GAP, weights=None):
    """③ 하루 사진 묶기 · items: [{'key': public_id, 'data': 사진 bytes 또는 경로, 'taken_at': datetime 또는 None}]
    → [{'keys': [key, …], 'best': key, 'close': bool}] (큰 묶음 먼저 · 혼자인 사진도 한 묶음)
    weights: 부모가 고른 '보고 싶은 순간' 가중치 (detail.weights_for(...) · None 이면 기본 · 12/24)"""
    rows = []
    for it in items:
        img = quality.load(it['data'])
        if img is None:
            continue
        fa = faces.analyze(img)
        rows.append({'key': it['key'], 'dhash': quality.dhash(img), 'taken_at': it.get('taken_at'),
                     'sharpness': quality.sharpness(img), 'brightness': quality.brightness(img),
                     'face_score': fa['face_score'],
                     'detail': detail.scores(img, fa['best'], use_clip=scene.available(), n_faces=fa['faces'], all_faces=fa['list']),   # 세부 기준 + 순간 (12/24)
                     'feats': bestcut.make_features(img, fa['best'], [bestcut.DEFAULT_FEATURE])})
    rows = bestcut.use_feature(rows, bestcut.DEFAULT_FEATURE)
    by = {r['key']: r for r in rows}
    out = []
    for keys in bestcut.group_photos(rows, gap=gap):
        r = bestcut.pick_best([by[k] for k in keys], weights)
        order = sorted(keys, key=lambda k: -r['scores'][k])
        out.append({'keys': keys, 'best': r['best'], 'close': r['close'], 'weights': r.get('weights'),   # 선정 이유에 그대로 넘기기
                    'second': order[1] if len(order) > 1 else None,                  # 선정 이유(7단계)에 씀
                    'scores': {k: {f: by[k][f] for f in ('face_score', 'sharpness', 'brightness', 'detail')} for k in keys}})
    return out
