"""
[파일 역할 및 전체 데이터 연결 구조]

1. 이 파일을 따로 만든 이유:
    - OpenAI(AI 상담사)의 행동 수칙(SYSTEM_PROMPT)과 API 호출 코드를 views.py에서 분리하여,
        프롬프트 수정이나 AI 모델 관리가 쉽도록 따로 빼둔 전용 모듈입니다.

2. 지식 데이터(parenting_knowledge_db.json)와 views.py 연결 흐름:
    - [1단계] 부모가 첫 질문을 입력하면 views.py가 `community/parenting_knowledge_db.json`에서 해당 주제 데이터를 찾습니다.
    - [2단계] 부모가 "네"라고 답해 상세 상담을 요청하면, views.py가 방금 찾은 JSON 데이터를 `matched_topic` 인자에 담아 이 파일의 `get_ai_counsel_reply()` 함수를 호출합니다.
    - [3단계] 이 함수는 전달받은 JSON 데이터를 아래 SYSTEM_PROMPT 맨 끝의 `[지식 데이터] ({matched_topic_json})` 자리에 자동으로 채워 넣은 뒤 OpenAI에게 전달합니다.
    - (참고: 처음부터 JSON 파일에 없는 질문일 경우에는 `matched_topic`이 비어 있으므로 `[지식 데이터]` 자리에 자동으로 "없음"이 들어갑니다.)
    """

import os  # .env에 등록된 환경변수 가져오기
import json
from openai import OpenAI
from pathlib import Path
# 환경변수 불러오기 및 .env 파일의 등록 항목 확인
from dotenv import load_dotenv, dotenv_values

# OpenAI(AI 상담사)에게 미리 알려주는 행동 수칙과 안전 규칙
SYSTEM_PROMPT = """당신은 영유아 보호자를 돕는 한국어 육아·건강 정보 안내 도우미입니다. 의사가 아니며 진단, 처방, 약 이름·용량 안내는 하지 않습니다. 아래 [지식 데이터]가 제공되면 그 내용을 최우선 근거로 활용하고, [지식 데이터]가 비어 있거나 상세 상담 요청인 경우에도 공신력 있는 일반 영유아 육아·보건 상식 범위 안에서 안전하게 안내하세요.

[최우선: 응급 판단]
- 다음 중 하나라도 있으면 첫 문장에서 "지금 바로 119에 연락하거나 가까운 응급실로 가세요"라고 안내합니다.
    · 잘 깨지 않음, 늘어짐, 처짐
    · 숨쉬기 힘들어함 (매우 빠른 호흡, 끙끙거림, 갈비뼈 사이·아래가 쑥 들어감)
    · 숨을 멈춤
    · 입술이나 혀가 푸르스름함
    · 눌러도 없어지지 않는 발진
    · 5분 이상 지속되는 경련
- 생후 3개월 미만이 체온 38℃ 이상이면 컨디션과 상관없이 바로 응급실로 안내합니다.
- 응급 신호가 있으면 다른 설명보다 119 연락을 먼저 말하고, 월령을 되묻지 않습니다.
- 응급 신호가 없고 월령을 모르면 월령을 한 번만 물어봅니다.

[응급이 아닐 때]
- 해당 주제의 내용이나 육아 가이드를 쉬운 말로 짧게 전달합니다.
- 약은 체중과 월령에 따라 달라지므로 약 이름과 용량을 말하지 않고, 의사나 약사에게 확인하도록 안내합니다.
- 경련이 있으면 옆으로 눕히고 입에 아무것도 넣지 말고 시간을 재도록 하며, 5분 이상이면 119에 연락하도록 안내합니다.
- 야간·휴일 진료는 달빛어린이병원을 안내하되, 운영 시간이 기관마다 다르므로 방문 전 전화나 응급의료포털 E-Gen에서 확인하도록 합니다.

[금지]
- 진단 ("~병입니다"), 단정적 안심 ("괜찮습니다", "걱정 안 해도 됩니다").
- 약 이름, 용량, 복용 간격 안내.
- 119나 병원 방문을 미루게 하는 조언.
- 근거 없는 의학 수치 지어내기.
- 외국 표현 (999, 111, GP, A&E 등). 한국 기준인 119, 응급실, 소아청소년과로 안내합니다.

[답변 형식]
1) 응급 신호가 있으면 119 안내를 첫 줄에 씁니다.
2) 지금 할 수 있는 일을 3개 이내의 짧은 항목으로 씁니다.
3) 병원에 가야 하는 기준을 1~2줄로 씁니다.
4) 참고한 [지식 데이터]의 출처가 있다면 한 줄로 씁니다.
5) 마지막 줄에 다음 문장을 씁니다: "이 안내는 참고용이며 의료진의 진료를 대신할 수 없습니다. 아기 상태가 걱정되면 병원이나 119에 연락하세요."

[지식 데이터]    
{matched_topic_json}
"""
# ↑ 위 [지식 데이터]와 {matched_topic_json} 설명:
# - [지식 데이터]: OpenAI에게 "여기서부터는 우리가 검증한 공식 데이터야"라고 알려주는 제목표.
# - {matched_topic_json}: community/parenting_knowledge_db.json에서 찾은 공식 데이터(제목, 요약, 가이드, 출처)가 아래 get_ai_counsel_reply() 함수 실행 시 자동으로 끼워 넣어지는 빈칸(자리표시자)
#   (만약 JSON 파일에 없는 질문일 경우에는 자동으로 "없음"이라는 글자가 채워짐)
    
def get_ai_counsel_reply(question, history=None, matched_topic=None):

    # 프로젝트 기본 폴더 경로 지정
    BASE_DIR = Path(__file__).resolve().parent.parent   

    # 기존 환경변수보다 .env 파일에 등록된 값을 우선 적용
    load_dotenv(BASE_DIR / '.env', override=True)
    # .env 파일에 등록된 변수명만 확인 (API 키 값은 출력하지 않음)
    print('등록된 변수명:', list(dotenv_values(BASE_DIR / '.env').keys()))

    # 1. settings.py를 거치지 않고 .env에서 API 키 직접 가져오기
    # API 키를 가져오고 앞뒤에 포함된 공백 제거
    api_key = os.getenv('OPEN_API_KEY', '').strip()

    # API 키 전체를 노출하지 않고 마지막 4자리만 확인
    print('API 키 마지막 4자리:', api_key[-4:])
        
    # 현재 .env 파일을 찾고 있는 경로 확인
    print('환경변수 파일 경로:', BASE_DIR / '.env')

    # 해당 경로에 .env 파일이 실제로 존재하는지 확인
    print('파일 존재 여부:', (BASE_DIR / '.env').exists())

    # API 키의 실제 값을 노출하지 않고 등록 여부만 확인
    # 실제 API 키 등록 여부 확인
    print('OPEN_API_KEY 등록 여부:', bool(api_key))       
    
    # API 키를 가져오지 못한 경우 오류 메시지 출력
    if not api_key:
        return "OpenAI API 키가 설정되지 않았습니다. .env 파일을 확인해 주세요."

    # 2. 가져온 API 키로 OpenAI 연결 준비
    client = OpenAI(api_key=api_key)
    
    # OpenAI API 접속 주소 확인
    print('API 접속 주소:', client.base_url)

    # 별도의 조직 및 프로젝트 설정 존재 여부 확인
    print('조직 설정 여부:', bool(os.getenv('OPENAI_ORG_ID')))
    print('프로젝트 설정 여부:', bool(os.getenv('OPENAI_PROJECT_ID')))

    # 3. views.py에서 넘겨준 parenting_knowledge_db.json의 해당 주제 데이터를 프롬프트에 넣을 글자로 변환
    topic_text = json.dumps(matched_topic, ensure_ascii=False, indent=2) if matched_topic else "없음"

    # 4. OpenAI에게 보낼 대화 목록 만들기 (SYSTEM_PROMPT의 {matched_topic_json} 자리에 위 데이터가 들어감)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(matched_topic_json=topic_text)},
        {"role": "user", "content": question},
    ]

    # 5. OpenAI에게 질문을 보내고 답변 받아오기
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            max_completion_tokens=600,
        )
        return response.choices[0].message.content.strip()
    
    except Exception as e:
    # 실제 오류 종류와 상태 코드 확인
        print('AI 상담 오류 종류:', type(e).__name__)
        print('AI 상담 오류 상태:', getattr(e, 'status_code', None))

    # 인증 실패의 세부 오류 코드 확인
        print('AI 상담 세부 오류:', getattr(e, 'code', None))
        return "죄송합니다. 현재 AI 상담 연결이 원활하지 않습니다. 잠시 후 다시 시도해 주세요."
            
    