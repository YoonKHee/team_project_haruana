"""베스트 컷 선정 이유 (ML 7단계 · 12/24)

큰 그림
  1 · 2등 점수가 비슷한 묶음(close=True)만: 왜 이 사진인지 한 줄 → PhotoGroup.best_reason
  - 동의한 가족 (FamilyGroup.ai_photo_consent=True): 1 · 2등 사진 2장의 512px · EXIF 없는 사본만 Claude 에 보냄
    → Claude 가 둘 중 더 잘 나온 사진과 이유를 고름 (점수가 비슷하니 마지막 판단을 맡김)
  - 동의 안 함 · 키 없음 · 패키지 없음 · 실패 · 거절 → 점수 차이로 규칙 문장 (로컬 · 밖으로 안 나감)

보내는 것 / 안 보내는 것 (CLAUDE.md 보안 규칙)
  - 보냄: 사진 2장 (긴 변 512px · GPS 등 EXIF 모두 지운 JPEG) · 고정된 요청 문장
  - 안 보냄: 원본 · 아이 이름 · 가족 이름 · 날짜 · 장소 · 다른 사진 / 받은 답만 쓰고 사진은 어디에도 저장 안 함
  - 문장은 사진 상태만 (눈 뜸 · 흔들림 · 밝기) · 외모 평가는 쓰지 않음
"""
import base64
import logging
from pathlib import Path

from . import bestcut, pipeline

logger = logging.getLogger(__name__)

REASON_MODEL = 'claude-opus-5-5'
REASON_MAX = 40             # 한 줄 (글자 수)
SIDE = 512                  # 보내는 사본 크기 (규칙: 512px)
BANNED = ('예쁘', '예뻐', '예쁜', '이쁘', '이뻐', '이쁜', '못생', '귀엽', '귀여', '잘생', '뚱뚱',
          '살이 쪘', '살이 올', '통통')   # 외모 평가 말 → 규칙 문장으로 바꿈 ('햇살이' 같은 말은 안 걸리게 좁게)

SYSTEM_PROMPT = f"""당신은 가족 사진 앨범에서 비슷한 사진 두 장 중 더 잘 나온 한 장을 고르는 도우미입니다.
- 사진 상태만 봅니다: 눈을 떴는지, 얼굴이 잘 보이는지, 흔들리거나 흐리지 않은지, 밝기, 표정이 자연스러운지.
- 아기의 외모(예쁨 · 생김새 · 몸)는 평가하지 않습니다. 건강 · 발달에 대한 말도 하지 않습니다.
- 이유는 부모에게 보여 줄 한국어 한 문장, {REASON_MAX}자 안, 존댓말(~요)로 씁니다. 예: 눈을 뜨고 웃는 순간이에요."""

SCHEMA = {
    'type': 'object',
    'properties': {
        'pick': {'type': 'integer', 'enum': [1, 2]},
        'reason': {'type': 'string'},
    },
    'required': ['pick', 'reason'],
    'additionalProperties': False,
}


def rule_reason(best, second):
    """점수로 만든 문장 (로컬) · best/second: {'face_score', 'sharpness', 'brightness'}"""
    gaps = {
        'face': best['face_score'] - second['face_score'],
        'sharp': (best['sharpness'] - second['sharpness']) / max(best['sharpness'], second['sharpness'], 1.0),
        'bright': abs(second['brightness'] - bestcut.GOOD_BRIGHT) - abs(best['brightness'] - bestcut.GOOD_BRIGHT),
    }
    gaps['bright'] /= bestcut.GOOD_BRIGHT
    key = max(gaps, key=gaps.get)
    if gaps[key] <= 0.02:
        return '비슷한 사진 중 가장 고르게 잘 나왔어요'
    return {'face': '얼굴이 가장 잘 보여요', 'sharp': '흔들림 없이 가장 선명해요',
            'bright': '밝기가 가장 알맞아요'}[key]


def _image_block(data):
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                        'data': base64.b64encode(pipeline.clean_copy(data, SIDE)).decode()}}


def ask_claude(best_data, second_data):
    """사진 2장(원본 bytes 또는 경로 → 여기서 512px · EXIF 없는 사본으로 바꿔 보냄) → {'pick': 1|2, 'reason'} 또는 None"""
    try:
        import anthropic
    except ImportError:
        logger.info('anthropic 패키지 없음 → 규칙 문장')
        return None
    try:
        best_data, second_data = [d if isinstance(d, (bytes, bytearray)) else Path(d).read_bytes()
                                  for d in (best_data, second_data)]
        client = anthropic.Anthropic(timeout=30.0, max_retries=1)
        response = client.beta.messages.create(
            model=REASON_MODEL,
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            messages=[{'role': 'user', 'content': [
                {'type': 'text', 'text': '1번 사진'}, _image_block(best_data),
                {'type': 'text', 'text': '2번 사진'}, _image_block(second_data),
                {'type': 'text', 'text': '두 사진 중 더 잘 나온 사진의 번호와 이유를 알려 주세요.'},
            ]}],
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',     # 정책상 거절되면 서버가 다른 모델로 한 번 더
        )
    except Exception as e:      # 연결 실패 · API 오류 · 키 없음 등
        logger.warning('선정 이유: %s → 규칙 문장', type(e).__name__)
        return None
    if response.stop_reason != 'end_turn':      # refusal(거절) · max_tokens(잘림)
        logger.warning('선정 이유: stop_reason=%s → 규칙 문장', response.stop_reason)
        return None
    import json
    text = next((b.text for b in response.content if b.type == 'text'), '')
    try:
        got = json.loads(text)
    except ValueError:
        return None
    return got if got.get('pick') in (1, 2) and isinstance(got.get('reason'), str) else None


def _ok(text):
    text = (text or '').strip().replace('\n', ' ')
    return text if text and len(text) <= REASON_MAX and not any(w in text for w in BANNED) else None


def can_send(photo):
    """밖으로 보내도 되는 사진인지 · 'review_status' 를 주면 통과('pass')한 사진만, 목욕 · 노출 의심(exposure)은
    부모가 A08 에서 공유했어도 절대 안 보냄 (reviewer 12/24)"""
    if 'review_status' in photo and photo['review_status'] != 'pass':
        return False
    return photo.get('review_reason') != 'exposure'


def best_reason(best, second, consent):
    """best/second: {'key', 'data'(bytes 또는 경로), 'face_score', 'sharpness', 'brightness',
                     'review_status', 'review_reason'(DB 사진이면 꼭 넣기)}
    → {'best': key, 'reason': 문장, 'by': 'ai' | 'rule'} · 동의 + 두 장 모두 can_send 일 때만 밖으로 보냄"""
    if consent and can_send(best) and can_send(second):
        got = ask_claude(best['data'], second['data'])
        if got and _ok(got['reason']):
            return {'best': (best if got['pick'] == 1 else second)['key'], 'reason': _ok(got['reason']), 'by': 'ai'}
    return {'best': best['key'], 'reason': rule_reason(best, second), 'by': 'rule'}
