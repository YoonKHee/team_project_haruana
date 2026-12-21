"""오늘의 신문 AI 초안 (A06 '초안 만들기' 버튼)

큰 그림
  그날 기록(글자만) → 외부 AI(Claude API)가 헤드라인 · 본문 · 사진 설명을 씀 → 부모가 고친 뒤 저장
  키가 없거나 · 패키지가 없거나 · 호출이 실패하면 → 문장 틀(template_draft)로 만듦 (화면은 늘 돌아감)

보내는 것 / 안 보내는 것 (CLAUDE.md 보안 규칙)
  - 보냄: 첫 순간 이름 · 하루 메모 · 장면 이름 · 수면 · 수유 · 사진 장수 (글자만)
  - 안 보냄: 사진 파일 · 알레르기 · 식단 · 가족 이름 · 아이 실제 이름 (이름은 '○○'로 바꿔 보내고 돌아오면 되돌림)

설치 · 키 (키는 채팅 · git 에 절대 넣지 않기)
  pip install -r requirements-ai.txt
  ant auth login          # 또는 PC 환경 변수 ANTHROPIC_API_KEY (.env 는 .gitignore 에 있음)
"""
import json
import logging

logger = logging.getLogger(__name__)

DRAFT_MODEL = 'claude-opus-5-5'
NAME_MARK = '○○'          # 아이 이름 대신 보내는 표시
HEADLINE_MAX = 40         # A06 헤드라인 입력칸 maxlength 와 같게
BODY_MAX_PARAS = 3

SYSTEM_PROMPT = f"""당신은 가족끼리만 돌려 보는 아기 신문의 기자입니다.
주어진 하루 기록만 보고 신문 기사 초안을 씁니다. 부모가 읽고 고친 뒤 가족에게 보냅니다.

- 기록에 없는 일 · 사람 · 말은 지어내지 않습니다. 기록이 적으면 글도 짧게 씁니다.
- 아이 이름은 '{NAME_MARK}'로 씁니다 (예: {NAME_MARK}는, {NAME_MARK}가).
- 건강 · 발달 · 질병에 대한 판단이나 조언은 쓰지 않습니다.
- 따뜻하고 재치 있는 신문 기사체(~했다)로, 쉬운 말로 씁니다.
- headline: {HEADLINE_MAX}자 이내 한 줄. body: 1~{BODY_MAX_PARAS}개 문단, 문단마다 1~3문장. caption: 사진 설명 한 줄(20자 안팎)."""

DRAFT_SCHEMA = {
    'type': 'object',
    'properties': {
        'headline': {'type': 'string'},
        'body': {'type': 'array', 'items': {'type': 'string'}},
        'caption': {'type': 'string'},
    },
    'required': ['headline', 'body', 'caption'],
    'additionalProperties': False,
}


def build_facts(records, child_name):
    """그날 기록 → AI 에 보낼 글자 기록 (아이 이름은 ○○ 로)

    records 예시 (views 에서 만들어 넘김):
      {'first': '첫 뒤집기', 'first_memo': '처음으로 혼자 뒤집었어요!',
       'memo': '오늘 외할머니가 오셨다', 'scenes': ['거실', '목욕'],
       'sleep': '13시간', 'feed': 7, 'photo_count': 12}
    """
    def hide(text):
        return (text or '').replace(child_name, NAME_MARK).strip() if child_name else (text or '').strip()

    facts = {
        '첫 순간': hide(records.get('first')),
        '첫 순간 메모': hide(records.get('first_memo')),
        '하루 메모': hide(records.get('memo')),
        '사진 속 장면': ', '.join(records.get('scenes') or []),
        '수면': records.get('sleep') or '',
        '수유 횟수': f"{records['feed']}회" if records.get('feed') else '',
        '사진 장수': f"{records['photo_count']}장" if records.get('photo_count') else '',
    }
    return {k: v for k, v in facts.items() if v}     # 빈 칸은 보내지 않음


def clean(draft, child_name):
    """AI · 문장 틀 결과 정리: 길이 자르기 · ○○ → 아이 이름"""
    def back(text):
        return str(text).replace(NAME_MARK, child_name or '아이').strip()

    headline = back(draft.get('headline', ''))[:HEADLINE_MAX]
    body = [back(p) for p in draft.get('body', []) if str(p).strip()][:BODY_MAX_PARAS]
    caption = back(draft.get('caption', ''))
    if not headline or not body:
        return None
    return {'headline': headline, 'body': body, 'caption': caption}


def ai_draft(facts):
    """Claude API 로 초안 만들기 → dict 또는 None (None 이면 문장 틀로)"""
    try:
        import anthropic      # 패키지가 없어도 사이트는 돌아가게 여기서 불러옴
    except ImportError:
        logger.info('anthropic 패키지 없음 → 문장 틀로 초안')
        return None

    try:
        # 키: ANTHROPIC_API_KEY 환경 변수 또는 `ant auth login` 프로필을 SDK 가 알아서 찾음
        client = anthropic.Anthropic(timeout=30.0, max_retries=1)   # 버튼 누르고 기다리는 화면이라 짧게
        response = client.beta.messages.create(
            model=DRAFT_MODEL,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            messages=[{'role': 'user', 'content':
                       '오늘의 기록입니다. 신문 초안을 써 주세요.\n'
                       + json.dumps(facts, ensure_ascii=False, indent=1)}],
            output_config={'effort': 'low',            # 짧은 글이라 낮게 (빠르고 저렴)
                           'format': {'type': 'json_schema', 'schema': DRAFT_SCHEMA}},
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',     # 정책상 거절되면 서버가 다른 모델로 한 번 더 씀
        )
    except anthropic.APIConnectionError:
        logger.warning('AI 초안: 인터넷 연결 실패 → 문장 틀')
        return None
    except anthropic.APIStatusError as e:
        logger.warning('AI 초안: API 오류 %s → 문장 틀', e.status_code)
        return None
    except Exception as e:   # 키 없음(인증 정보를 못 찾음) 등
        logger.warning('AI 초안: %s → 문장 틀', type(e).__name__)
        return None

    if response.stop_reason != 'end_turn':      # refusal(거절) · max_tokens(잘림)
        logger.warning('AI 초안: stop_reason=%s → 문장 틀', response.stop_reason)
        return None
    text = next((b.text for b in response.content if b.type == 'text'), '')
    try:
        return json.loads(text)
    except ValueError:
        return None


def template_draft(facts):
    """문장 틀 초안 (AI 없이) — 기록에 있는 칸만 문장으로 이어 붙임"""
    first, memo = facts.get('첫 순간'), facts.get('하루 메모')
    first_memo = facts.get('첫 순간 메모')

    if first:
        headline = f'{NAME_MARK}, 오늘 {first}!'
    elif facts.get('사진 속 장면'):
        headline = f"{facts['사진 속 장면'].split(', ')[0]}에서 보낸 {NAME_MARK}의 하루"
    else:
        headline = f'{NAME_MARK}의 평범하고 소중한 하루'

    body = []
    if first:
        body.append(f'오늘 {NAME_MARK}가 {first}에 성공했다.'
                    + (f' 가족 기록에는 "{first_memo}"라고 남아 있다.' if first_memo else ''))
    if memo and memo != first_memo:          # 같은 글을 두 번 싣지 않기
        body.append(f'하루 메모: "{memo}"')
    sleep, feed = facts.get('수면'), facts.get('수유 횟수')
    if sleep and feed:
        body.append(f'{NAME_MARK}는 오늘 {sleep} 잤고, 수유는 {feed} 했다.')
    elif sleep:
        body.append(f'{NAME_MARK}는 오늘 {sleep} 잤다.')
    elif feed:
        body.append(f'{NAME_MARK}는 오늘 수유를 {feed} 했다.')
    if not body:
        body.append(f'오늘도 {NAME_MARK}는 가족과 함께 하루를 보냈다.')

    caption = f'오늘의 {NAME_MARK}' + (f" ({facts['사진 장수']} 중 한 장)" if facts.get('사진 장수') else '')
    return {'headline': headline, 'body': body, 'caption': caption}


def make_draft(records, child_name):
    """초안 만들기 → (초안 dict, 'ai' 또는 'template')"""
    facts = build_facts(records, child_name)
    draft = clean(ai_draft(facts) or {}, child_name)
    if draft:
        return draft, 'ai'
    return clean(template_draft(facts), child_name), 'template'
