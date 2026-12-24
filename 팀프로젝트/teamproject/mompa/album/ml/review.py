"""업로드 검사: 가족에게 바로 공개할지, A08 '확인이 필요한 사진'으로 보낼지 (ML 5단계 · 12/24)

규칙 (AI 가 지우거나 막지 않음 · 공개 전에 부모에게 묻기만)
  1) 목욕 장면이면 → flagged · 'exposure'  (노출 판별 모델 대신 장면 분류 결과 사용 · 안전한 쪽 · 12/24 결정)
     - 목욕 확률이 1등이 아니어도 BATH_FLAG 이상이면 보냄 (놓치지 않게)
  2) 아주 흐리면 → flagged · 'blurry'
  3) 얼굴 검출기가 있는데 얼굴이 없으면 → flagged · 'no_face'
  4) 나머지 → pass
- 결과 코드는 views.REVIEW_REASONS 의 키와 같음 (화면에는 쉬운 말)
- 장면 분류 모델이 없으면 1) 은 건너뜀 → 사진은 2) · 3) 만으로 판정 (사이트는 그대로 돌아감)
- 모두 로컬 계산 · 사진으로 학습하지 않음
"""
from . import faces, quality, scene

BATH_FLAG = 0.3     # 목욕 확률이 이 이상이면 확인 필요 (✏ 실험해서 정하기 · 낮을수록 더 많이 묻기)


def decide(scene_result, sharpness, face_result):
    """계산 결과만으로 판정 (테스트하기 쉽게 따로) → ('pass' | 'flagged', 이유 코드 또는 '')"""
    if scene_result and (scene_result['top'] == 'bath' or scene_result['probs'].get('bath', 0) >= BATH_FLAG):
        return 'flagged', 'exposure'
    if sharpness < quality.BLUR_LIMIT:
        return 'flagged', 'blurry'
    if face_result and face_result.get('no_face'):
        return 'flagged', 'no_face'
    return 'pass', ''


def check(img):
    """사진(BGR) → Photo 칸 이름 그대로 {'review_status', 'review_reason', 'scene', 'face_score', 'sharpness'}
    ※ 아직 아무 데서도 부르지 않음 → 업로드 뒤 백그라운드에서 부르고 저장하는 부분은 직접 (views photo_upload ✍ 4)
       장면은 Photo 칸이 아니라 PhotoTag(kind='activity', code=scene, is_auto=True, confidence=conf) 로 저장 (models.py 그대로)
       ※ PhotoTag.edited(재학습용) 를 나중에 학습에 쓸 때 목욕(bath) 사진은 빼기 (노출 사진 학습 금지)"""
    sc = scene.classify(img)
    fa = faces.analyze(img)
    sharp = quality.sharpness(img)
    status, reason = decide(sc, sharp, fa)
    return {'review_status': status, 'review_reason': reason, 'scene': sc['scene'] if sc else None,
            'scene_conf': sc['conf'] if sc else None,
            'face_score': fa['face_score'], 'sharpness': round(sharp, 1)}
