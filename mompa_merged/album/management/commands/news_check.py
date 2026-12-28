"""신문 AI 초안 시험 (12/24 · 코드: Claude / 결과 판단: 직접)

    python manage.py news_check           ← 예시 기록 3가지로 초안 만들기 (키가 없으면 문장 틀)

- 키: PC 환경 변수 OPENAI_API_KEY (채팅 · git 에 넣지 않기) · 모델은 album/llm.py LLM_MODEL 또는 OPENAI_MODEL
- 밖으로 보내는 것: 그날 '글자 기록'만 · 아이 이름은 ○○ 로 바꿔서 (사진은 안 보냄 · 사진 속 모습은 우리 서버 분석 글자)
- 보는 것: ai 로 나왔는지 · 기록에 없는 말을 지어내지 않았는지 · 건강 판단 말이 없는지 · 길이
"""
import json

from django.core.management.base import BaseCommand

from album import news_draft as N

NAME = '서아'      # 예시 이름 (실제 아이 이름 아님)

CASES = [
    ('기록 많은 날', {'first': '첫 뒤집기', 'first_memo': '서아가 처음으로 혼자 뒤집었어요!',
                  'memo': '오늘 외할머니가 오셨다', 'scenes': ['거실', '놀이'],
                  'sleep': '13시간', 'feed': 7, 'photo_count': 12, 'photo_moments': ['웃는 얼굴', '뒤집거나 서는 몸짓']}),
    ('기록 적은 날', {'feed': 6, 'photo_count': 2}),
    ('메모 + 사진 분석', {'memo': '비가 와서 하루 종일 집에서 블록 놀이', 'photo_moments': ['노는 모습']}),
]
HEALTH_WORDS = N.HEALTH + ('늦', '빠르')   # 건강 판단처럼 읽히는 말 (코드로 거른 뒤에도 남았는지)


class Command(BaseCommand):
    help = '신문 AI 초안을 예시 기록 3가지로 만들어 보기'

    def handle(self, *args, **opts):
        n_ai = 0
        for title, records in CASES:
            facts = N.build_facts(records, NAME)
            sent = json.dumps(facts, ensure_ascii=False)
            draft, source = N.make_draft(records, NAME)
            n_ai += source == 'ai'
            text = ' '.join([draft['headline'], *draft['body'], draft['caption']])
            warn = [w for w in HEALTH_WORDS if w in text]
            self.stdout.write(f'\n[{title}] {source}')
            self.stdout.write(f'  보낸 기록: {sent}')
            self.stdout.write(f'  이름 숨김: {"OK" if NAME not in sent else "이름이 보내짐!"}')
            self.stdout.write(f'  제목 ({len(draft["headline"])}자): {draft["headline"]}')
            for i, p in enumerate(draft['body'], 1):
                self.stdout.write(f'  문단{i}: {p}')
            self.stdout.write(f'  사진 설명: {draft["caption"]}')
            if warn:
                self.stdout.write(f'  ⚠ 확인할 말: {", ".join(warn)}')
        self.stdout.write(f'\nAI 초안 {n_ai}/{len(CASES)} (나머지는 문장 틀 · ai 가 0 이면 키 · 네트워크 확인 · 로그 한 줄 참고)')
        self.stdout.write('볼 것: 기록에 없는 사람 · 일 · 말을 지어냈는지 · 기록 적은 날은 글도 짧은지')
