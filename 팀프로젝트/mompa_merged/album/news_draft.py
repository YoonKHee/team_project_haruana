"""오늘의 신문 AI 초안 (A06 '초안 만들기' 버튼)

큰 그림
  그날 기록(글자만) → 외부 AI(OpenAI GPT · album/llm.py)가 헤드라인 · 본문 · 사진 설명을 씀 → 부모가 고친 뒤 저장
  키가 없거나 · 패키지가 없거나 · 호출이 실패하면 → 문장 틀(template_draft)로 만듦 (화면은 늘 돌아감)

보내는 것 / 안 보내는 것 (CLAUDE.md 보안 규칙)
  - 보냄: 첫 순간 이름 · 하루 메모 · 장면 이름 · 수면 · 수유 · 사진 장수 · 사진 속 모습 (글자만)
    · 사진 속 모습 = 우리 서버가 사진을 분석한 결과를 글자로 (예: '웃는 얼굴, 노는 순간') · 사진 파일은 안 보냄 (12/24)
  - 안 보냄: 사진 파일 · 알레르기 · 식단 · 가족 이름 · 아이 실제 이름 (이름은 '○○'로 바꿔 보내고 돌아오면 되돌림)

설치 · 키 (키는 채팅 · git 에 절대 넣지 않기)
  pip install -r requirements-ai.txt
  PC 환경 변수 OPENAI_API_KEY (그 PowerShell 창에서만 · .env 는 .gitignore 에 있음)
"""
import json
import re

NAME_MARK = '○○'          # 아이 이름 대신 보내는 표시
HEADLINE_MAX = 40         # A06 헤드라인 입력칸 maxlength 와 같게
HEADLINE_AI_MAX = 20      # AI 제목은 이보다 길면 문장 틀 제목으로 (신문 칸 한 줄 안팎 · 6차 시험 24자 → 두 줄 · 12/28)
BODY_MAX_PARAS = 3
FEW_FACTS = 2             # 기록 칸이 이 수 이하면 1문단만 (기록이 적으면 글도 짧게)

# 12/24 PC 시험에서 GPT 가 지어낸 말 → 코드로 한 번 더 거름 (그 문장만 뺌)
# 기록에 없는 사람이 나오면 그 문장을 뺌 · 낱말 앞이 한글이면 사람 아님 (인형 · 모형의 '형' · reviewer 12/24)
PEOPLE_RE = re.compile(r'(?<![가-힣])(외?할머니|외?할아버지|엄마|아빠|어머니|아버지|부모|이모(?!저모)|외?삼촌|고모|언니|오빠|누나|동생'
                       r'|형(?=[이은는가을도과아의]|\s|$)|온 가족|가족 모두|가족들)')
# 건강 판단 (CLAUDE.md) · 앞쪽은 늘 뺌 / HEALTH_FACT 는 부모 기록에 있으면 그대로 둠 (예: 메모 '병원 다녀옴')
HEALTH_RE = re.compile(r'건강|발달|정상 ?(범위|체중|발달)|진단|아파|아프[다고지]|열이 ?(나|났|있|올)|성장이 ?(빠르|늦)')
HEALTH_FACT = ('병원', '키가', '몸무게')
HEALTH = ('건강', '발달', '진단') + HEALTH_FACT     # news_check 에서 '남은 말' 확인용
# 감정 · 꾸밈 말 (3차 시험 12/24) · 근거가 있을 때만: 사진 속 모습에 EMOTION_OK 가 있거나 부모 기록에 같은 말
EMOTION_RE = re.compile(r'즐거|즐겁|밝은|밝게|행복|신나|신난|신났|푹 빠|기뻐|기쁜|기뻤|재미있|재밌|활짝|맛있|배부르|배불리|잘 먹')
# 보고서 말투 (6차 시험 · 프롬프트로 안 지켜져서 코드로) · 이런 문장은 뺌
REPORT_RE = re.compile(r'진행되었|진행됐|진행되다|이루어졌|이루어지')
HEADLINE_SENTENCE_RE = re.compile(r'(?:[했됐갔왔었았였겠있없]|는|한|인|이|시)다[!.]?\s*$')   # '바다' · '마다' 같은 명사는 그대로 (reviewer)     # '~다' 로 끝나는 제목 → 신문 제목이 아님
# 전해 들은 말 (4차 시험 12/28 · 가짜 인용) · 따옴표 안 말이 기록에 있거나, 기록에 있는 숫자가 있을 때만
HEARSAY_RE = re.compile(r'따르면|[라다]고 한다|[라다]고 전했|[라다]고 했|는 말이 나왔')
QUOTE_RE = re.compile(r'["“‘\']([^"”’\']{2,})["”’\']')
EMOTION_OK = ('웃는 얼굴', '노는 모습')
# 추측하는 말 (2차 시험 12/24 · reviewer) · 부모 기록에 같은 말이 있으면 그대로 둠
GUESS_RE = re.compile(r'것 ?같[다았아은고]|듯하다|듯했다|겠다|겠지|[았었였했됐웠났]겠|[될할울릴길질일을] 것이다')

# 사진 속 모습 (우리 서버 분석 → 글자) · detail.scores 값이 이 이상이면 '그런 사진이 있음' · ✏ 직접 실험으로 정하기
MOMENT_MIN = 0.7
MOMENT_WORDS = (('smile', '웃는 얼굴'), ('expressive', '생생한 표정'), ('sleeping', '곤히 자는 모습'),
                ('eating', '먹는 모습'), ('playing', '노는 모습'), ('growing', '뒤집거나 서는 몸짓'),
                ('held', '품에 안긴 모습'), ('with_family', '가족과 함께한 모습'), ('outdoor', '바깥 나들이 모습'),
                ('special_day', '특별한 날'))      # 모두 받침으로 끝남 → '…이 담겼다'가 자연스럽게

SYSTEM_PROMPT = f"""당신은 가족끼리만 돌려 보는 아기 신문의 기자입니다.
주어진 하루 기록만 보고 신문 기사 초안을 씁니다. 부모가 읽고 고친 뒤 가족에게 보냅니다.

- 기록에 없는 일 · 사람 · 말은 지어내지 않습니다. 기록이 적으면 글도 짧게 씁니다.
- 아이 이름은 '{NAME_MARK}'로 씁니다 (예: {NAME_MARK}는, {NAME_MARK}가).
- 건강 · 발달 · 질병에 대한 판단이나 조언은 쓰지 않습니다.
- 따뜻하고 재치 있는 신문 기사체(~했다)로, 쉬운 말로 씁니다.
- 기록에 없는 사람(엄마 · 아빠 · 가족 모두 등) · 감정 · 반응 · 표정은 쓰지 않습니다.
  나쁜 예: "가족 모두가 기뻐했다", "밝은 표정으로", "엄마와 아빠는 ~ 보며 기뻐했다"
- 사진 이야기는 '사진 속 모습'에 적힌 것만 씁니다. 없으면 사진 이야기를 쓰지 않습니다.
- '사진 속 모습' 같은 칸 이름은 문장에 쓰지 않고 자연스럽게 녹입니다 (예: '사진 속 모습'에 웃는 얼굴이 있을 때만 → 사진 속 {NAME_MARK}는 웃는 얼굴이었다).
- 추측하는 말(~것 같다, ~였겠지만)은 쓰지 않습니다. 기록에 있는 사실만 씁니다.
- 본문 문체는 '~했다' 한 가지로만 씁니다 ('~했어요', '~답니다' 섞지 않기).
- 즐겁다 · 밝다 · 행복하다 같은 감정 말은 '사진 속 모습'에 웃는 얼굴이나 노는 모습이 있을 때만 씁니다.
- headline 은 15자 안팎의 신문 제목입니다. 명사나 '!'로 끝내고 '~했다'로 끝내지 않습니다. 본문 첫 문장을 그대로 쓰지 않습니다.
  좋은 예: '[속보] {NAME_MARK}, 데굴데굴 첫 뒤집기 성공!' · '하루 일곱 번, 꼬박꼬박 냠냠' · '오늘의 블록 공사 현장' · '13시간 쿨쿨, 꿈나라 출장 완료'
- '진행되었다' · '하루 동안 ~오셨다' 같은 보고서 말투 대신 쉬운 말로 씁니다 (예: '수유는 7번 했다', '외할머니가 오셨다').
- 가족 · 사람 이야기는 기록에 적힌 그대로만 씁니다 ('외할머니가 오셨다' → '같이 놀았다' · '즐거워했다'를 덧붙이지 않기).
- 센스 있게 씁니다: 신문 꼭지([속보] · [단독] · 현장 취재), 숫자(하루 7번 · 13시간), 흉내말(꼬박꼬박 · 데굴데굴 · 쿨쿨),
  가족 기록을 인용하는 기자 말투(가족 기록에 따르면 ~라고 한다)를 씁니다. 단, 사실은 기록에 있는 것만 쓰고 외모 평가(예쁘다 · 귀엽다)는 쓰지 않습니다.
- headline: {HEADLINE_AI_MAX}자 이내 한 줄. body: 문단 수는 기록 끝에 적힌 수까지, 문단마다 1~3문장. caption: 사진 설명 한 줄(20자 안팎)."""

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
        '사진 속 모습': ', '.join(records.get('photo_moments') or []),     # 우리 서버 분석 (글자만 · 12/24)
    }
    return {k: v for k, v in facts.items() if v}     # 빈 칸은 보내지 않음


def photo_moments(details):
    """그날 사진들의 세부 점수(Photo.detail_scores 목록) → 사진 속 모습 글자 목록 (예: ['웃는 얼굴', '노는 모습'])"""
    details = [d for d in details if d]
    return [word for key, word in MOMENT_WORDS if any(d.get(key, 0) >= MOMENT_MIN for d in details)]


def _plain_caption(facts):
    """사진 내용을 모를 때 쓰는 사진 설명"""
    return f'오늘의 {NAME_MARK}' + (f" ({facts['사진 장수']} 중 엄선한 한 장)" if facts.get('사진 장수') else '')


def para_limit(facts):
    """기록이 적으면 1문단 · 아니면 BODY_MAX_PARAS"""
    return 1 if len(facts) <= FEW_FACTS else BODY_MAX_PARAS


def _norm(text):
    return re.sub(r'[\s.!?,·~\'"“”‘’]', '', str(text))


UNIT_SAME = {'번': '회'}                                  # '7번' 과 '7회' 는 같은 말
NUM_RE = re.compile(r'(\d+)\s*(시간|분|회|번|장|개|mL|ml|g|kg|cm)?')
COMMON_WORDS = ('오늘', '하루', '집에서', '사진', '모습')   # 어느 날에나 쓸 수 있는 말 → 사실로 치지 않음


def _numbers(text):
    return {(n, UNIT_SAME.get(u, u)) for n, u in NUM_RE.findall(str(text))}


def _has_known_number(text, known):
    """기록에 있는 숫자를 말하는지 · 단위가 둘 다 있으면 단위도 같아야 함 ('12번' ≠ 기록 '12장')"""
    have = _numbers(known)
    return any(any(n == m and (not u or not v or u == v) for m, v in have) for n, u in _numbers(text))


def _has_fact(text, facts):
    """기록 적은 날 빈말 거르기: 기록 값(사진 장수 빼고)이 통째로, 또는 그 숫자 · 2글자 이상 낱말이 들어 있는지"""
    vals = [str(v) for k, v in facts.items() if v and k != '사진 장수']
    known = ' '.join(vals)
    words = {w for w in re.split(r'[\s,·]+', known) if len(w) >= 2 and not w.isdigit() and w not in COMMON_WORDS}
    return any(v in text for v in vals) or _has_known_number(text, known) or any(w in text for w in words)


def _ok_quote(text, known):
    """'~에 따르면 …라고 한다' 문장: 따옴표 안 말이 기록에 있거나, 따옴표 없이 기록 숫자를 말할 때만"""
    if not HEARSAY_RE.search(text):
        return True
    quotes = QUOTE_RE.findall(text)
    if quotes:
        return all(_norm(q) in _norm(known) for q in quotes)
    if re.search(r'["“”]', text):
        return False                                  # 따옴표 짝이 안 맞는 인용 → 확인할 수 없어서 뺌
    return _has_known_number(text, known)


TOGETHER_RE = re.compile(r'함께|같이|놀았|놀아|놀며|놀이|안아|안겨|안긴')
TOGETHER_GROUPS = (('함께', '같이', '랑', '하고'), ('놀았', '놀아', '놀며', '놀이'), ('안아', '안겨', '안긴'))   # 같은 묶음 말이 기록에 있으면 허용 (reviewer)


def _together_known(word, known):
    group = next((g for g in TOGETHER_GROUPS if word in g), (word,))
    return any(w in known for w in group)
WITH_PEOPLE = '가족과 함께한 모습'    # 사진 속 모습에 이게 있으면 사람과 함께한 장면이 사진에 있음


def _ok_sentence(text, known, feel=True, with_people=True):
    """기록에 없는 사람 · 건강 판단 · 추측 · 가짜 인용 · (feel=False 면) 근거 없는 감정 말이 없는 문장인지"""
    if not _ok_quote(text, known) or REPORT_RE.search(text):
        return False
    if not feel and any(m.group(0) not in known for m in EMOTION_RE.finditer(text)):
        return False
    if HEALTH_RE.search(text) or any(m.group(0) not in known for m in GUESS_RE.finditer(text)) \
            or any(w in text and w not in known for w in HEALTH_FACT):
        return False
    people = [m.group(1) for m in PEOPLE_RE.finditer(text)]
    if any(w not in known for w in people):
        return False
    if people and not with_people:      # 사람은 메모에만 있고 사진엔 없음 → 그 사람과의 감정 · 함께한 일은 지어낸 말 (5차 시험)
        if any(m.group(0) not in known for m in EMOTION_RE.finditer(text)) \
                or any(not _together_known(m.group(0), known) for m in TOGETHER_RE.finditer(text)):
            return False
    return True


def _sentences(paragraph):
    return [s for s in re.split(r'(?<=[.!?。])\s+', paragraph.strip()) if s]


def _filter(paragraph, known, feel=True, few=None, with_people=True):
    """문단에서 안 되는 문장만 빼기 · few(기록 적은 날의 facts)를 주면 기록 사실이 없는 빈말도 빼기"""
    return ' '.join(s for s in _sentences(paragraph)
                    if _ok_sentence(s, known, feel, with_people) and (few is None or _has_fact(s, few)))


def _same(a, b):
    """띄어쓰기 · 문장부호를 빼고 같은 말인지 (제목이 본문 첫 문장을 베꼈는지)"""
    norm = lambda t: re.sub(r'[\s.!?,·]', '', t)
    a, b = norm(a), norm(b)
    return bool(a) and (a == b or (a in b and len(a) >= 0.8 * len(b)))   # 짧은 제목('첫 뒤집기!')이 본문에 들어 있는 건 괜찮음


JOSA_AFTER_NAME = re.compile(re.escape(NAME_MARK) + r'(?=에게|한테|처럼|까지|보다|(?:가|는|를|와|랑|야|도|만|의)(?![가-힣])|는요)')


def _has_batchim(word):
    ch = word[-1:] if word else ''
    return '가' <= ch <= '힣' and (ord(ch) - 0xAC00) % 28 != 0


def put_name(text, child_name):
    """○○ → 아이 이름 · 받침 있는 이름은 조사 앞에 '이' (서준가 → 서준이가 · 서준는 → 서준이는) · 이름만 있을 땐 그대로 ('오늘의 서준')"""
    name = child_name or '아이'
    text = str(text)
    if _has_batchim(name):
        text = JOSA_AFTER_NAME.sub(name + '이', text)
    return text.replace(NAME_MARK, name).strip()


MEMO_LINES = (('첫 순간 메모', '가족의 기록에 따르면 "{}"라고 한다.'), ('하루 메모', '하루 메모에는 "{}"라고 적혀 있다.'))


def _mentioned(memo, text):
    """메모 내용이 글에 실렸는지: 메모 낱말(흔한 말 빼고)의 앞 2글자가 절반 이상 글에 있으면 실린 걸로"""
    words = [w for w in re.split(r'[\s,.!?·]+', memo.replace(NAME_MARK, ''))
             if len(w) >= 2 and w not in COMMON_WORDS]
    if not words:
        return True
    if re.search(r'(?<![가-힣])(안|못)(?![가-힣])', memo):     # '안 잤다' 처럼 뜻이 뒤집히는 메모는 원문이 그대로 있을 때만 (reviewer)
        return _norm(memo.replace(NAME_MARK, '')) in _norm(text)
    return sum(w[:2] in text for w in words) * 2 >= len(words)


def _keep_memos(paras, facts, limit):
    """거른 뒤 빠진 메모는 문장 틀 문장으로 붙임 · 문단 수가 넘치면 마지막 문단 뒤에 이어 붙임"""
    paras = list(paras)
    for key, line in MEMO_LINES:
        memo = facts.get(key)
        if not memo or (key == '하루 메모' and memo == facts.get('첫 순간 메모')) or _mentioned(memo, ' '.join(paras)):
            continue
        sentence = line.format(memo.replace('"', "'"))      # 겹따옴표 깨짐 막기
        if len(paras) < limit:
            paras.append(sentence)
        elif paras:
            paras[-1] = paras[-1] + ' ' + sentence
    return paras


def clean(draft, child_name, facts=None):
    """AI · 문장 틀 결과 정리: 지어낸 말 거르기(facts 가 있을 때) · 길이 자르기 · ○○ → 아이 이름"""
    def back(text):
        return put_name(text, child_name)

    paras = [str(p) for p in draft.get('body', []) if str(p).strip()]
    limit = BODY_MAX_PARAS
    if facts is not None:
        known = ' '.join(str(v) for v in facts.values())
        feel = any(w in facts.get('사진 속 모습', '') for w in EMOTION_OK)     # 감정 말의 근거 (3차 시험)
        few = facts if len(facts) <= FEW_FACTS else None
        with_people = WITH_PEOPLE in facts.get('사진 속 모습', '')
        paras = [q for q in (_filter(p, known, feel, few, with_people) for p in paras) if q]
        head = str(draft.get('headline', ''))
        if not _ok_sentence(head, known, feel, with_people) or HEADLINE_SENTENCE_RE.search(head) \
                or len(put_name(head, child_name)) > HEADLINE_AI_MAX:
            draft = dict(draft, headline=template_draft(facts)['headline'])   # 제목만 문장 틀 제목으로 (본문은 살림 · 4차 시험)
        if paras and _same(str(draft.get('headline', '')), _sentences(paras[0])[0]):
            draft = dict(draft, headline=template_draft(facts)['headline'])   # 본문 첫 문장을 베낀 제목 → 문장 틀 제목
        seen = ' '.join(facts.get(k, '') for k in ('사진 속 모습', '사진 속 장면', '사진 장수'))   # 사진 설명은 사진 근거만 (메모 속 사람 X · 4차 시험)
        if not facts.get('사진 속 모습') or not _ok_sentence(str(draft.get('caption', '')), seen, feel):   # 장면(장소)만으론 표정 · 동작을 모름
            draft = dict(draft, caption=_plain_caption(facts))     # 사진 분석이 없으면 사진 내용을 지어낼 수 없게 (2차 시험)
        limit = para_limit(facts)
        if paras:                                          # 본문이 다 걸러졌으면 메모만 붙이지 않고 문장 틀로 (None)
            paras = _keep_memos(paras[:limit], facts, limit)   # 부모가 쓴 메모는 꼭 싣기 (6차 시험)
    headline = back(draft.get('headline', ''))[:HEADLINE_MAX]
    body = [back(p) for p in paras][:limit]
    caption = back(draft.get('caption', ''))
    if not headline or not body:
        return None
    return {'headline': headline, 'body': body, 'caption': caption}


def ai_draft(facts):
    """GPT 로 초안 만들기 → dict 또는 None (None 이면 문장 틀로)"""
    from . import llm
    return llm.ask_json(SYSTEM_PROMPT,
                        '오늘의 기록입니다. 신문 초안을 써 주세요.\n' + json.dumps(facts, ensure_ascii=False, indent=1)
                        + f'\n\n문단 수: {para_limit(facts)}개까지',
                        DRAFT_SCHEMA, 'news_draft', tag='AI 초안')


# 문장 틀 제목 · 문장 (AI 없이 · 12/25 '센스 있게') — 사실은 기록 그대로, 말투만 신문 기자처럼
MOMENT_HEADLINES = (('곤히 자는 모습', '쉿! {n}, 꿈나라 출장 중'), ('먹는 모습', '오늘의 먹방 주인공은 {n}'),
                    ('노는 모습', '{n}의 놀이 현장 취재'), ('웃는 얼굴', '오늘의 미소 담당, {n}'),
                    ('바깥 나들이 모습', '{n}의 바깥 나들이 동행 취재'), ('품에 안긴 모습', '포근한 품속 현장, {n}'))


def _number(text, unit=''):
    """'13시간' → 13 · '7회' → 7 (unit 을 주면 그 단위 앞 숫자만: '45분' 은 시간이 아님) · 못 읽으면 None"""
    m = re.search(r'(\d+)\s*' + unit, str(text or ''))
    return int(m.group(1)) if m else None


FEED_MANY = 3     # 수유가 이만큼 이상일 때만 '꼬박꼬박' (reviewer)


def _template_headline(facts):
    first, n = facts.get('첫 순간'), NAME_MARK
    if first:
        return f'[속보] {n}, {first}!'      # '첫 이' · '첫 외출' 도 있어 '성공'은 붙이지 않음
    moments = facts.get('사진 속 모습', '')
    for word, title in MOMENT_HEADLINES:
        if word in moments:
            return title.format(n=n)
    h = _number(facts.get('수면'), '시간')
    if h:
        return f'{h}시간 쿨쿨, 꿈나라 출장 완료'
    feed = _number(facts.get('수유 횟수'))
    if feed:
        return f'하루 {feed}번, 꼬박꼬박 냠냠' if feed >= FEED_MANY else f'오늘의 냠냠 일지, 수유 {feed}번'
    if facts.get('사진 속 장면'):
        return f"{facts['사진 속 장면'].split(', ')[0]}에서 전해 온 {n} 소식"
    return f'{n} 일보, 오늘의 하루 소식'


def template_draft(facts):
    """문장 틀 초안 (AI 없이) — 기록에 있는 칸만 기자 말투로 이어 붙임"""
    first, memo = facts.get('첫 순간'), facts.get('하루 메모')
    first_memo = facts.get('첫 순간 메모')
    n = NAME_MARK

    body = []
    if first:
        body.append(f"오늘 {n}의 '{first}' 소식이 전해졌다."
                    + (f' 가족의 기록에 따르면 "{first_memo}"라고 한다.' if first_memo else ''))
    if memo and memo != first_memo:          # 같은 글을 두 번 싣지 않기
        body.append(f'하루 메모에는 "{memo}"라고 적혀 있다.')
    sleep, feed = facts.get('수면'), facts.get('수유 횟수')
    many = ' 꼬박꼬박' if (_number(feed) or 0) >= FEED_MANY else ''
    if sleep and feed:
        body.append(f'{n}는 오늘 {sleep} 쿨쿨 자고, 수유는 {feed}{many} 챙겼다.')
    elif sleep:
        body.append(f'{n}는 오늘 {sleep} 쿨쿨 잤다.')
    elif feed:
        body.append(f'{n}는 오늘 수유를 {feed}{many} 챙겼다.')
    if facts.get('사진 속 모습'):
        body.append(f"현장 사진에는 {facts['사진 속 모습']}이 담겼다.")
    if not body:
        body.append(f'오늘의 {n} 소식을 전한다.')

    return {'headline': _template_headline(facts), 'body': body, 'caption': _plain_caption(facts)}


def make_draft(records, child_name):
    """초안 만들기 → (초안 dict, 'ai' 또는 'template')"""
    facts = build_facts(records, child_name)
    draft = clean(ai_draft(facts) or {}, child_name, facts)     # 지어낸 말 거르기 · 문단 수
    if draft:
        return draft, 'ai'
    return clean(template_draft(facts), child_name), 'template'
