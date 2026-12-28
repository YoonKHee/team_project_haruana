"""외부 AI(OpenAI GPT) 한 번 부르기 — 신문 AI 초안 · 베스트 컷 선정 이유가 같이 씀 (12/24 Claude → GPT)

- 키: 환경 변수 OPENAI_API_KEY (PC 의 그 PowerShell 창에서만 $env:OPENAI_API_KEY = "..." · 채팅 · git 에 절대 넣지 않기)
- 모델: 환경 변수 OPENAI_MODEL 이 있으면 그것, 없으면 LLM_MODEL (사진을 보려면 비전 되는 모델)
- 패키지 · 키가 없거나 · 실패 · 거절이면 None → 부르는 쪽이 문장 틀 · 규칙 문장으로 (사이트는 늘 돌아감)
"""
import json
import logging
import os

logger = logging.getLogger(__name__)

LLM_MODEL = 'gpt-4o-mini'      # ✏ 쓰는 모델 이름으로 바꾸기 (또는 OPENAI_MODEL 환경 변수)


def model_name():
    return os.environ.get('OPENAI_MODEL') or LLM_MODEL


def image_part(jpeg_b64):
    """사진 한 장 (base64 JPEG) → 메시지 칸"""
    return {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{jpeg_b64}', 'detail': 'low'}}


def ask_json(system, content, schema, name, tag='AI', max_tokens=4000):
    """system 문장 + content(글자 또는 [글자 · 사진 칸 목록]) → schema 모양 dict 또는 None"""
    try:
        from openai import OpenAI        # 패키지가 없어도 사이트는 돌아가게 여기서 불러옴
    except ImportError:
        logger.info('%s: openai 패키지 없음 → 문장 틀', tag)
        return None
    try:
        client = OpenAI(timeout=30.0, max_retries=1)       # 버튼 누르고 기다리는 화면이라 짧게
        response = client.chat.completions.create(
            model=model_name(),
            max_completion_tokens=max_tokens,     # gpt-5 · o 계열도 되게 (max_tokens 는 거기서 오류)
            messages=[{'role': 'system', 'content': system},
                      {'role': 'user', 'content': content}],
            response_format={'type': 'json_schema',
                             'json_schema': {'name': name, 'schema': schema, 'strict': True}},
        )
    except Exception as e:      # 키 없음 · 연결 실패 · API 오류 · 크레딧 없음 등
        logger.warning('%s: %s %s → 문장 틀', tag, type(e).__name__, getattr(e, 'status_code', ''))   # 내용은 안 남김 (키 조각)
        return None
    msg = response.choices[0].message
    if getattr(msg, 'refusal', None) or response.choices[0].finish_reason != 'stop':   # 거절 · 잘림
        logger.warning('%s: 거절 또는 잘림(%s) → 문장 틀', tag, response.choices[0].finish_reason)
        return None
    try:
        return json.loads(msg.content or '')
    except ValueError:
        return None
