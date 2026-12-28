from urllib.parse import urlencode

from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from .models import BabyObservation, CommunityComment, CommunityPost

from member.models import Member
from child.models import Child, GrowthMeasurement
from django.utils import timezone

import os
import json
from pathlib import Path
import time

from django.http import JsonResponse
import urllib.request
from django.core.paginator import Paginator
from .ai_counselor import get_ai_counsel_reply

import re  # 글자에서 특수문자, 숫자 제거 및 개인정보 패턴 검사용 도구 불러오기
from django.http import HttpResponse  # 브라우저에 경고창(alert)을 띄워주는 도구 불러오기

# 1. 네이버·다음·구글 표준 카테고리별 금지어 목록
POLICY_BANNED_WORDS = {
    '욕설/비하': ['시발', '씨발', '병신', '개새끼', '미친놈', '존나', '느금마'],
    '혐오/차별': ['한남', '김치녀', '틀딱', '급식충', '맘충', '홍어', '통구이'],
    '불법/스팸': ['바카라', '토토', '카지노', '성인사이트', '야동', '원금보장', '텔레그램문의'],
    '폭력/자해': ['자살해라', '죽여버린다', '칼부림', '살인예고'],
}


# 2. 개인정보 유출 방지용 패턴 (게시판/댓글에 전화번호, 주민등록번호를 직접 적어 공개하는 사고 차단)
# [차단 목적]
# - 악성 이용자의 타인 신상 유포(도배·폭로) 원천 차단
# - 회원 본인의 부주의로 인한 개인정보 노출 및 보이스피싱·명의도용 피해 예방
# - 개인정보 보호법 위반에 따른 사이트 운영자의 법적 책임 및 제재 방지
# [정규식 기호 해설]
# - r'...' : 역슬래시(\)가 특수명령어로 깨지지 않게 글자 그대로 읽어주는 안전장치(Raw String)
# - \d     : 숫자 1개 (0~9)
# - {3,4}  : 앞의 숫자가 3자리 또는 4자리 반복됨
# - [-\s.]?: 하이픈(-), 띄어쓰기(\s), 점(.)이 있거나(?) 없어도 모두 찾아냄
PRIVACY_PATTERNS = {
    '전화번호': r'01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}',  # 010/011 등으로 시작하는 휴대폰 번호 전체 패턴
    '주민등록번호': r'\d{6}[-\s.]?[1-4]\d{6}',           # 앞 6자리 + 뒷자리 첫 숫자(1~4) + 나머지 6자리 패턴
}


# 금지어 및 개인정보 노출 검사 함수
def check_community_policy(request):
    # 사용자가 입력한 모든 텍스트(제목, 본문, 댓글 등)를 하나로 합침
    # CSRF 토큰 같은 숨은 값은 빼고 제목과 본문(댓글)만 검사
    # all_text = ' '.join(request.POST.values())
    all_text = request.POST.get('title', '') + ' ' + request.POST.get('body', '')

    # [^가-힣a-zA-Z] : 한글과 영어 알파벳을 제외한 나머지(띄어쓰기, 점, 숫자, 특수문자)를 전부 지움
    # 예: "씨.발" 또는 "씨1발" -> "씨발"로 변환하여 우회 차단
    cleaned_text = re.sub(r'[^가-힣a-zA-Z]', '', all_text).lower()

    # [검사 1] 카테고리별 금지어 확인
    for category, words in POLICY_BANNED_WORDS.items():
        for word in words:
            if word in cleaned_text:
                # 위반 시 경고창(alert)을 띄우고 이전 글쓰기 화면으로 되돌려보냄 (DB 저장 차단)
                return HttpResponse(
                    f"<script>alert('커뮤니티 정책 위반 ({category} 관련 표현이 포함되어 있습니다.)'); history.back();</script>"
                )

    # [검사 2] 개인정보 노출 확인 (원본 텍스트 기준 검사)
    for info_type, pattern in PRIVACY_PATTERNS.items():
        if re.search(pattern, all_text):
            # 개인정보 발견 시 경고창(alert)을 띄우고 이전 화면으로 되돌려보냄
            return HttpResponse(
                f"<script>alert('개인정보 보호 정책 위반 ({info_type} 노출은 금지되어 있습니다.)'); history.back();</script>"
            )

    # 아무 위반 사항이 없으면 통과
    return None


# 메인 프로젝트의 로그인 세션을 이용한 실제 회원 조회 함수
def get_member(request):
    # 회원 로그인 시 세션에 저장된 회원 고유 번호 조회
    session_id = request.session.get('session_id')
    # 회원 고유 번호가 없는 경우 비로그인 상태로 판단
    if not session_id:
        return None
    # 세션의 회원 고유 번호와 일치하는 활성 회원 조회
    member = Member.objects.filter(
        member_id=session_id,
        is_active=True
    ).first()
    # 삭제되거나 비활성화된 회원의 로그인 세션 초기화
    if not member:
        request.session.flush()
    # 조회된 실제 회원 객체 반환
    return member

# 커뮤니티 공통 오른쪽 배너 연결 함수
def community_render(request, template_name, context=None, status=200):

    # 기존 화면 전달 데이터가 없는 경우 빈 딕셔너리 생성
    if context is None:
        context = {}

    # 로그인 회원 정보 조회
    member = get_member(request)

    # 아이 정보 및 성장 기록 초기값 설정
    child = None
    has_child = False
    age_days = None
    latest_height = latest_weight = latest_head = None

    # 로그인 회원이 등록한 아이 정보 조회
    if member:
        child = Child.objects.filter(
            member_id=member.pk
        ).order_by('created_at', 'child_id').first()

        # 등록된 아이의 존재 여부 확인
        has_child = child is not None

        if has_child:

            # 아이의 생후 일수 계산
            age_days = (timezone.localdate() - child.birth_date).days

            # 등록된 아이의 성장 기록을 최신순으로 조회
            records = GrowthMeasurement.objects.filter(
                child=child
            ).order_by('-measured_date', '-growth_id')

            # 최근 키 측정 기록 조회
            latest_height = records.filter(
                height_cm__isnull=False
            ).first()

            # 최근 몸무게 측정 기록 조회
            latest_weight = records.filter(
                weight_kg__isnull=False
            ).first()

            # 최근 머리둘레 측정 기록 조회
            latest_head = records.filter(
                head_cm__isnull=False
            ).first()

    # 로그인 회원 정보 전달
    context['member'] = member

    # 로그인 회원의 오른쪽 배너 출력 여부 지정
    context['show_sidebar'] = member is not None

    # 오른쪽 배너의 아이 정보 및 성장 기록 전달
    context['has_child'] = has_child
    context['child'] = child
    context['age_days'] = age_days
    context['latest_height'] = latest_height
    context['latest_weight'] = latest_weight
    context['latest_head'] = latest_head

    # 기존 화면과 오른쪽 배너를 함께 출력
    return render(request, template_name, context, status=status)

def community(request):
    # 커뮤니티 메인 화면(게시글 목록/검색/페이징)은 아래 community_home 뷰가 실제 처리
    return community_home(request)


def care_support(request):
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)
    # 비로그인 회원의 상담 기관 화면 접근 차단
    if not member:
        return redirect('member:login')
    # 상담 기관 안내 화면 출력
    return community_render(request, 'care/support.html') 


def care_clinics(request):
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)
    # 비로그인 회원의 소아 진료 화면 접근 차단
    if not member:
        return redirect('member:login')
    # 소아 진료 안내 화면 출력
    return community_render(request, 'care/clinics.html')


@require_POST
def ai_counsel_chat(request):
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 상담 질문 직접 전송 차단
    if not member:
        return JsonResponse(
            {"reply": "로그인 후 이용해 주세요."},
            status=401
        )

    # ==================================================
    # AI 상담 종료 버튼 처리
    # ==================================================

    # ai_counsel.html에서 전달한 상담 종료 요청인지 확인
    # 일반 질문이 아닌 종료 요청이므로 질문 글자 수 검사보다 먼저 처리
    if request.POST.get("action") == "end_counsel":

        # AI 상세 상담 진행 상태 종료
        request.session["is_openai_mode"] = False

        # '네'라는 답변을 기다리는 상태 종료
        request.session["waiting_yes"] = False

        # 이전 상담에서 저장한 주제 초기화
        request.session["saved_topic"] = None

        # 회원 로그인 세션은 유지하고 AI 상담 관련 상태만 초기화
        # OpenAI API를 호출하지 않고 상담 종료 결과를 HTML로 전달
        return JsonResponse({
            "topic": "counsel_end",
            "reply": "AI 상담이 종료되었습니다."
        })

    # ==================================================
    # AI 상담 종료 버튼 처리 끝
    # ==================================================

    # 1. 화면에서 부모님이 입력한 질문 글자 꺼내오기
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body)
            raw_question = data.get("question", "")
            if not raw_question and isinstance(data.get("history"), list) and data["history"]:
                raw_question = data["history"][-1].get("content", "")
        except (ValueError, KeyError, IndexError, TypeError):
            raw_question = ""
    else:
        raw_question = request.POST.get("question", "")

    # 2. 빈칸이거나 200자가 넘으면 다시 입력해 달라고 안내
    if not isinstance(raw_question, str) or not raw_question.strip() or len(raw_question.strip()) > 200:
        return JsonResponse({"reply": "질문을 1~200자로 입력해 주세요."}, status=400)

    raw_question = raw_question.strip()
    # 띄어쓰기, 특수문자를 지우고 한글·영어·숫자만 남김 (단어 비교용)
    cleaned_q = re.sub(r"[^가-힣a-z0-9]", "", raw_question.casefold())
    if not cleaned_q:
        return JsonResponse({"reply": "한글, 영문 또는 숫자를 포함해 입력해 주세요."}, status=400)

    # 3. 서버 메모장(request.session)에서 현재 상태 확인하기
    # - is_openai_mode: 지금 OpenAI 상세 상담이 켜져 있는지(True) 꺼져 있는지(False)
    # - waiting_yes: 방금 요약본을 보여주고 부모의 '네' 대답을 기다리는 중인지(True/False)
    # - saved_topic: 방금 요약본으로 보여준 주제 내용
    is_openai_mode = request.session.get("is_openai_mode", False)
    waiting_yes = request.session.get("waiting_yes", False)
    saved_topic = request.session.get("saved_topic", None)

    # [경우 A] 방금 요약본을 보여준 뒤, 부모가 "네"라고 답한 경우 -> OpenAI 상담 켜기
    yes_words = {"네", "예", "응", "어", "네네", "좋아요", "필요해요", "부탁해요", "알려주세요", "상세상담"}
    if waiting_yes and cleaned_q in yes_words:
        request.session["waiting_yes"] = False      # 이제 '네' 기다리는 상태는 끔
        request.session["is_openai_mode"] = True    # 메모장에 "OpenAI 상담 켜짐(True)"으로 기록!

        topic_title = saved_topic.get("title", "육아") if saved_topic else "육아"
        prompt_q = f"방금 안내받은 '{topic_title}' 내용에 대해 아기 월령이나 구체적 증상을 바탕으로 더 상세히 상담하고 싶습니다."
        ai_reply = get_ai_counsel_reply(prompt_q, matched_topic=saved_topic)

        return JsonResponse({
            "reply": f"네, 지금부터 AI 상세 상담을 시작합니다.\n\n{ai_reply}",  # 안내 문구는 화면 상자에서 표시
            "topic": "ai_counsel",
            "title": "AI 상세 상담",
            "source": "OpenAI 기반 아기케어 AI 상담",
        })

    # [기존 경우 B] AI 상세 상담 모드에서 모든 후속 질문을 OpenAI로 처리
    # [주석 처리 이유]
    # AI 상담 모드가 True인 경우 JSON 자료 검색 이전에 AI 답변을 반환하는 구조
    # return JsonResponse() 실행 시 함수 종료로 인한 하단 JSON 검색 코드 미실행
    # 새로운 상담 주제를 입력하더라도 기존 AI 상담만 계속되는 문제 발생
    # JSON 자료 우선 검색을 통한 새로운 상담 주제 확인 기능 구현을 위해 기존 코드 주석 처리
    # AI 상세 상담 계속 처리 기능은 JSON 자료 검색 이후 위치로 이동

    # if is_openai_mode:
    #     ai_reply = get_ai_counsel_reply(raw_question, matched_topic=saved_topic)
    #     return JsonResponse({
    #         "reply": ai_reply,
    #         "topic": "ai_counsel",
    #         "title": "AI 상세 상담",
    #         "source": "OpenAI 기반 아기케어 AI 상담",
    #     })

    # [경우 C] 처음 질문할 때 -> 먼저 JSON 파일(parenting_knowledge_db.json)에서 단어 찾기
    aliases = {
        "부모상담": ("육아상담", "부모교육"),
        "장난감대여": ("장난감빌리기", "장난감빌려주는곳"),
        "야간": ("밤진료", "야간진료", "늦은시간"),
        "휴일": ("공휴일", "일요일"),
        "열": ("발열", "열나요", "고열"),
        "영유아검진": ("아기검진", "영유아건강검진", "건강검진"),
        "선별검사": ("발달검사",),
        "이유식": ("이유식처음", "이유식언제"),
    }
    with Path(__file__).with_name("parenting_knowledge_db.json").open(encoding="utf-8") as source:
        knowledge = json.load(source)

    best_topic, best_item, best_score = "", None, (0, 0)
    for topic, item in knowledge.items():
        matches = []
        for keyword in item.get("keywords", []):
            key = re.sub(r"[^가-힣a-z0-9]", "", keyword.casefold())
            length = max(
                (len(term) for term in (key, *aliases.get(key, ())) if term and term in cleaned_q),
                default=0,
            )
            if length:
                matches.append(length)
        score = (max(matches, default=0), sum(matches))
        if score > best_score:
            best_topic, best_item, best_score = topic, item, score

    # [경우 D] JSON 파일에서 요약본을 찾았을 때 -> 요약본 보여주고 메모장에 "'네' 대답 기다림(True)" 기록
    # JSON 자료가 존재하고 기존 AI 상담 주제와 다른 경우 등록 자료 우선 출력
    # AI 상담 중이 아닌 경우에도 기존 JSON 자료 검색 결과 출력
    if best_item is not None and (not is_openai_mode or best_item != saved_topic):

        # 이전 AI 상세 상담 모드 종료
        request.session["is_openai_mode"] = False

        # 새로운 주제에 대한 AI 상세 상담 요청 대기 상태 설정
        request.session["waiting_yes"] = True

        # 새롭게 검색한 JSON 자료를 현재 상담 주제로 저장
        request.session["saved_topic"] = best_item

        intro_msg = "먼저 검증된 공식 데이터 내에서 안내해 드리겠습니다.\n\n"
        # '네' 버튼과 함께 보일 질문
        outro_msg = "\n\nAI 상담을 원하시면 '네'라고 입력해 주세요"

        # 빠른 JSON 답변 반환 시 기존 로딩 원의 표시 시간 확보
        time.sleep(0.5)

        return JsonResponse({
            "topic": best_topic,
            "title": best_item["title"],
            "reply": intro_msg + best_item["summary"],
            # reply에는 첫 안내 문장과 DB 설명만 담아 화면으로 보냄
            # strip()은 질문 앞의 줄바꿈(\n\n)을 제거. 별도 상자에 넣으므로 빈 줄이 필요 없음
            "followup": outro_msg.strip(),
            "guide": best_item["guide"],
            "source": best_item["source"],
            "link_title": best_item["url_title"],
            "link_url": best_item["url"],
        })

    # JSON 자료 검색 후 기존 AI 상세 상담의 계속 진행 여부 확인
    # 같은 주제의 추가 질문 또는 등록 자료에 없는 후속 질문의 AI 상담 처리
    if is_openai_mode:

        # 이전에 저장한 상담 주제를 참고하여 추가 AI 답변 생성
        ai_reply = get_ai_counsel_reply(
            raw_question,
            matched_topic=saved_topic
        )

        # 생성한 AI 상세 상담 답변과 출처를 HTML에 전달
        return JsonResponse({
            "reply": ai_reply,
            "topic": "ai_counsel",
            "title": "AI 상세 상담",
            "source": "OpenAI 기반 아기케어 AI 상담",
        })

    # 기존 AI 상담 중이 아니며 JSON에 등록되지 않은 질문의 처리
    request.session["waiting_yes"] = False

    # JSON 자료가 없는 질문의 AI 상세 상담 모드 시작
    request.session["is_openai_mode"] = True

    # 이전에 저장한 JSON 상담 주제 초기화
    request.session["saved_topic"] = None
    
    # JSON 자료에 없는 새로운 질문과 등록된 아이의 월령 정보를
    # 함께 전달하여 성장 단계에 맞는 AI 상담 답변 생성
    ai_reply = get_ai_counsel_reply(age_info + raw_question)   # 통합(임시 · 12/28): 끝의 오타 "=-+8" 지움
    # 생성한 AI 답변과 출처를 JSON 형식으로 반환
    return JsonResponse({
        "reply": "등록된 자료에 없어 AI 상담으로 자료를 찾아드립니다.\n\n" + ai_reply,
        "topic": "ai_counsel",
        "title": "AI 상세 상담",
        "source": "OpenAI 기반 아기케어 AI 상담",
    })


def ai_counsel(request):
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 AI 상담 화면 접근 차단
    if not member:
        return redirect('member:login')

    # AI 상담 화면을 열 때는 AI를 부르지 않고 상담 상태만 초기화
    request.session["is_openai_mode"] = False  # AI 상담 모드 끔
    request.session["waiting_yes"] = False     # '네' 대답을 기다리지 않음
    request.session["saved_topic"] = None      # 이전 상담 주제 지움
    return community_render(request, "care/ai_counsel.html") 


def care_development(request):
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 발달 체크 화면 접근 차단
    if not member:
        return redirect('member:login')

    # 사용자가 '확인' 버튼을 눌러 데이터를 전송(POST)했을 때 처리
    if request.method == 'POST':
        # HTML <select>에서 선택한 월령대(age)와 관찰 영역(area) 값을 공백 제거 후 추출
        age = request.POST.get('age', '').strip()
        area = request.POST.get('area', '').strip()

        # 허용된 월령대 및 관찰 영역인지 검증 (하이픈 '-'과 물결표 '~' 표기 모두 허용하여 입력 오류 방어)
        # 서비스에서 정상적으로 인정해 주는 월령 목록
        valid_ages = ['0-5개월', '6-11개월', '12-23개월', '24개월 이상', '0~5개월', '6~11개월', '12~23개월']

        # 만약 사용자가 보낸 age가 위 목록에 없으면(not in) 에러 화면으로 보냄
        if age not in valid_ages or area not in ['움직임', '소통', '놀이']:
            return community_render(request, 'care/development.html', {'error': True})

        # 외부 JSON 데이터베이스(infant_development_db.json)를 열어 월령별·영역별 발달 정보 로드
        with Path(__file__).with_name("infant_development_db.json").open(encoding="utf-8") as source:
            development_data = json.load(source)

        # HTML에서 물결표('0~5개월')로 넘어오더라도 JSON 키 형식인 하이픈('0-5개월')으로 통일해 정확히 매칭
        lookup_age = age.replace("~", "-")

        # 선택한 월령대와 관찰 영역에 해당하는 상세 발달 데이터(title, description, checklist, tip) 추출
        result = development_data.get(lookup_age, {}).get(area)

        # 선택 상태 유지를 위한 age, area와 조회된 발달 결과 result를 HTML 템플릿으로 전달
        return community_render(request, 'care/development.html',  {
            'age': age,
            'area': area,
            'result': result,
        })

    # 처음 페이지에 접속(GET)했을 때는 빈 발달 체크 선택 화면 렌더링
    return community_render(request, 'care/development.html')


def care_status(request):
    # 각 기능에서 로그인 여부와 작성자를 확인
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 육아 일기 접근 차단 및 로그인 화면 이동
    if not member:
        return redirect('member:login')

    observation = ''
    error = ''

    if request.method == 'POST':
        # HTML 입력칸의 내용을 읽고 빈칸과 글자 수를 검사
        observation = request.POST.get('observation', '').strip()
        if not observation:
            error = '관찰 내용을 입력해 주세요.'
        # elif len(observation) > 300:
        #     error = '관찰 내용은 300자 이내로 입력해 주세요.'
        elif len(observation) > 200:
            error = '관찰 내용은 200자 이내로 입력해 주세요.'
        else:
            # 작성자는 서버에서 확인한 로그인 회원으로 지정
            # 설계도 기록은 아이가 필요하고 메모는 200자
            child = Child.objects.filter(member_id=member.pk).order_by('created_at', 'child_id').first()
            if child:
                BabyObservation.objects.create(child=child, body=observation)
                return redirect('community:care_status')
            # 등록된 아이가 없는 경우 오류 문구를 화면에 전달
            error = '아이를 먼저 등록해 주세요.'
            # 바로 이동하면 위의 오류 문구가 사라지므로 주석 처리
            # return redirect('community:care_status')

    # 로그인한 회원이 작성한 메모만 최신순으로 조회
    notes = BabyObservation.objects.filter(child__member=member).order_by('-created_at', '-id')
    return community_render(request, 'care/status.html',{
        'observation': observation,
        'error': error,
        'notes': notes,
    })


# 육아 일기 상세보기
def care_status_detail(request, note_id):
    # 각 기능에서 로그인 여부와 작성자를 확인
    member = get_member(request)   # 로그인한 팀 회원
    # 실제 회원 정보가 없는 경우 팀 로그인 화면으로 이동
    if not member:
        return redirect('member:login')

    # 클릭한 육아 일기 번호와 로그인한 작성자가
    # 모두 일치하는 육아 일기만 가져오기
    note = get_object_or_404(
        BabyObservation,
        pk=note_id,
        # author=request.user
        child__member=member
    )

    # 가져온 육아 일기(상세)와 목록을 함께 전달
    # 목록(notes)을 안 넘기면 상세 화면에서 목록이 사라지므로 함께 전달
    context = {
        'note': note,
        'notes': BabyObservation.objects.filter(child__member=member).order_by('-created_at', '-id'),
    }
    return community_render(request, 'care/status.html', context) 


@require_POST # 확인'이나 '전송' 버튼을 눌러서 데이터를 보낼 때만 문을 열어주겠다"는 뜻
def care_status_delete(request, note_id):
    # 각 기능에서 로그인 여부와 작성자를 확인
    member = get_member(request)   # 로그인한 팀 회원

    # 비로그인 회원의 육아 일기 삭제 요청 차단
    if not member:
        return redirect('member:login')

    # 메모 번호와 작성자가 모두 일치할 때만 한 건을 삭제
    # model.py에서 지정 (author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    note = get_object_or_404(BabyObservation, pk=note_id, child__member=member)
    note.delete()
    return redirect('community:care_status')


CATEGORIES = ['고민상담', '육아일상', '추천·후기', '동네소통']
SEARCH_FIELDS = {'title': '제목', 'body': '내용', 'all': '제목 + 내용'}


def community_home(request):
    # 각 기능에서 로그인 여부와 작성자를 확인
    member = get_member(request)   # 로그인한 팀 회원
    # GET 주소에서 분류, 검색어와 검색 범위를 읽음
    category = request.GET.get('category', '')

    # 네 게시판 주제를 직접 요청하면 로그인 여부를 서버에서 검사
    # next는 현재 주소와 분류를 담아 로그인 성공 후 해당 목록으로 돌아감
    # if category in CATEGORIES and not request.user.is_authenticated:
    #     login_url = reverse('login')
    # 내 글'과 주제 선택도 팀 로그인 기준이며, login이라는 주소 이름은 없음
    if category in CATEGORIES and not member:
        login_url = reverse('member:login')
        next_query = urlencode({'next': request.get_full_path()})
        return redirect(f'{login_url}?{next_query}')

    query = request.GET.get('q', '').strip()
    search_field = request.GET.get('search_field', 'title')
    if search_field not in SEARCH_FIELDS:
        search_field = 'title'
    # mine = request.GET.get('mine') == '1' and request.user.is_authenticated
    mine = request.GET.get('mine') == '1' and member is not None

    # 최근에 등록한 글을 위에 놓고 조건에 맞으면 목록을 좁힘
    posts = CommunityPost.objects.order_by('-id')
    if category in CATEGORIES:
        posts = posts.filter(category=category)
    if query:
        if search_field == 'body':
            posts = posts.filter(body__icontains=query)
        elif search_field == 'all':
            # 제목과 본문 중 한 곳에라도 들어 있는 글을 찾음
            posts = posts.filter(Q(title__icontains=query) | Q(body__icontains=query))
        else:
            posts = posts.filter(title__icontains=query)
    if mine:
        posts = posts.filter(author=member)

        # context를 만들기 전에 사용해 오류가 나므로 주석 처리
        # context['member'] = member

    # 조건에 맞는 글을 다 걸러낸 뒤 10개씩 페이지를 나눔
    paginator = Paginator(posts, 10)
    posts = paginator.get_page(request.GET.get("page"))

    number = paginator.count - posts.start_index() + 1   # 이 페이지 첫 번호
    for post in posts:
        post.no = number
        number = number - 1

        # 게시글 목록, 검색 조건 및 로그인 회원 정보를 HTML에 전달
    context = {
        'categories': CATEGORIES,
        'category': category,
        'query': query,
        'search_field': search_field,
        'search_fields': SEARCH_FIELDS,
        'search_label': SEARCH_FIELDS[search_field],
        'posts': posts,
        'mine': mine,
        'member': member,
    }
    # 게시글 목록과 오른쪽 배너 정보를 커뮤니티 메인 화면에 전달
    return community_render(request, 'community/community.html', context)


def community_write(request):
    # 각 기능에서 로그인 여부와 작성자를 확인
    # 로그인 세션을 이용한 실제 작성자 정보 조회
    member = get_member(request)

    # 로그인한 회원이 작성한 글만 저장
    # 비로그인 회원의 게시글 작성 차단 및 로그인 화면 이동
    if not member:
        return redirect('member:login')

    if request.method == 'POST':
        category = request.POST.get('category')
        title = request.POST.get('title', '').strip()
        body = request.POST.get('body', '').strip()

        # 원본: ... len(title) <= 100 and len(body) <= 5000:
        # 설계도 제목이 200자
        if category in CATEGORIES and title and body and len(title) <= 200 and len(body) <= 5000:
            blocked = check_community_policy(request)
            if blocked:
                return blocked

            post = CommunityPost.objects.create(
                author=member, category=category, title=title, body=body
            )
            return redirect('community:community')

        # 검증에 실패해도 수정할 수 있도록 입력한 내용을 다시 전달
        context = {'categories': CATEGORIES, 'error': '분류, 제목, 내용을 확인해 주세요.',
                'submitted_category': category, 'submitted_title': title, 'submitted_body': body}
        return community_render(request, 'community/write.html', context)
    return community_render(request, 'community/write.html', {'categories': CATEGORIES}) 


def community_post(request, pk):
    # 각 기능에서 로그인 여부와 작성자를 확인
    member = get_member(request)   # 로그인한 팀 회원
    # 댓글을 쓰기 전에 테스트회원으로 로그인 (비로그인, DEBUG=True일 때만)
    # 글 번호로 게시글을 찾아 본문과 댓글을 보여줌
    post = CommunityPost.objects.filter(id=pk).first()
    if not post:
        return community_render(request, 'community/post.html', status=404) # 없는 글

    error = None
    body = ''

    # 댓글 작성 요청 처리
    if request.method == 'POST':

        # 비로그인 회원의 댓글 작성 차단
        if not member:
            return redirect('member:login')

        body = request.POST.get('body', '').strip()

        if body and len(body) <= 300:
            blocked = check_community_policy(request)
            if blocked:
                return blocked

            # 작성자 칸에는 Member만 저장
            # 게시글 번호와 로그인 회원을 연결하여 댓글 저장
            CommunityComment.objects.create(
                post=post, author=member, body=body
            )

            # 댓글 저장 후 기존 게시글 상세 화면으로 이동
            return redirect('community:community_post', pk=pk)

        error = '댓글을 1자 이상 300자 이내로 입력해 주세요.'

    context = {
        'post': post,
        'comments': CommunityComment.objects.filter(post=post).order_by('id'),
        'comment_error': error,
        'submitted_comment': body,
        # 상세 화면이 로그인 여부를 판단해야 함
        'member': member,
    }
    return community_render(request, 'community/post.html', context)  # 글 상세 화면

# 게시글 작성자 본인의 게시글 수정 처리 함수
def community_edit(request, pk):

    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 게시글 수정 접근 차단
    if not member:
        return redirect('member:login')

    # 게시글 번호와 로그인 회원이 일치하는 게시글만 조회
    # 다른 회원의 게시글 수정 요청 차단
    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        author=member
    )

    # 기존 게시글의 분류, 제목, 본문을 수정 화면의 초기값으로 지정
    category = post.category
    title = post.title
    body = post.body
    error = ''

    # 수정 완료 버튼을 누른 경우 입력 데이터 처리
    if request.method == 'POST':

        # 수정 화면에서 입력한 분류, 제목, 본문 조회
        category = request.POST.get('category')
        title = request.POST.get('title', '').strip()
        body = request.POST.get('body', '').strip()

        # 게시글 분류, 필수 입력값 및 최대 글자 수 검사
        if category in CATEGORIES and title and body and len(title) <= 200 and len(body) <= 5000:

            # 금지어 및 개인정보 노출 정책 위반 여부 검사
            blocked = check_community_policy(request)

            if blocked:
                return blocked

            # 기존 게시글의 분류 변경
            post.category = category

            # 기존 게시글의 제목 변경
            post.title = title

            # 기존 게시글의 본문 변경
            post.body = body

            # 새 게시글 생성이 아닌 기존 게시글 수정 내용 저장
            post.save()

            # 수정 완료 후 해당 게시글 상세 화면으로 이동
            return redirect('community:community_post', pk=pk)

        # 입력 조건을 만족하지 못한 경우 오류 메시지 지정
        error = '분류, 제목, 내용을 확인해 주세요.'

    # 기존 게시글 내용과 수정 화면 구분 정보를 HTML에 전달
    context = {
        'categories': CATEGORIES,
        'submitted_category': category,
        'submitted_title': title,
        'submitted_body': body,
        'error': error,
        'is_edit': True,
        'post': post,
    }

    # 기존 글쓰기 HTML을 수정 화면으로 재사용하고 오른쪽 배너 출력
    return community_render(request, 'community/write.html', context)

@require_POST
def community_comment_delete(request, pk, comment_id):
    # 각 기능에서 로그인 여부와 작성자를 확인
    # 로그인 세션을 이용한 실제 회원 정보 조회
    member = get_member(request)

    # 비로그인 회원의 댓글 삭제 요청 차단
    if not member:
        return redirect('member:login')

    # 로그인 회원이 댓글 작성자 또는 게시글 작성자인 경우에만 조회
    comment = get_object_or_404(
        CommunityComment,
        # Q(author=request.user) | Q(post__author=request.user),
        # 댓글 작성자나 글 작성자만 삭제할 수 있게 함
        Q(author=member) | Q(post__author=member),
        pk=comment_id,
        post_id=pk,
    )
    comment.delete()
    return redirect('community:community_post', pk=pk)


@require_POST
def community_post_delete(request, pk):
    # 각 기능에서 로그인 여부와 작성자를 확인
    member = get_member(request)   # 로그인한 팀 회원
    # 비로그인 시 로그인 페이지로 이동
    # 원본: if not request.user.is_authenticated:
    # 원본:     return redirect('/accounts/login/...')
    # 팀 로그인에서는 request.user가 항상 비로그인이고 /accounts/login/ 주소도 없음
    if not member:
        return redirect('member:login')

    # 글 작성자 본인 확인 후 게시글 가져오기
    # post = get_object_or_404(CommunityPost, pk=pk, author=request.user)
    # 본인 글인지 팀 회원으로 비교
    post = get_object_or_404(CommunityPost, pk=pk, author=member)

    # 게시글에 달린 댓글들을 먼저 삭제한 뒤 게시글 본문을 삭제 (에러 방지)
    CommunityComment.objects.filter(post=post).delete()
    post.delete()

    return redirect('community:community')