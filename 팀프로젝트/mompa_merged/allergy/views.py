from django.conf import settings
from django.shortcuts import render, redirect
from django.core.cache import cache
from django.http import Http404, JsonResponse
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation   # DB 수치 칸(DecimalField) 모양으로 바꾸기
from functools import lru_cache
from itertools import zip_longest
from pathlib import Path
import csv
import io
import logging
import math
import re
import threading
import time
import uuid

from . import ocr_reader     # 결과지 글자 읽기 (패키지가 없으면 available()=False · 늦게 불러옴)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# 이 파일 읽는 법 (12/21 · 화면용 views → 모델 연결은 직접 씀)
# - EXAMPLE_… 로 시작하는 값   = 화면 확인용 예시 데이터 → 모델 연결 후 지우고 DB 조회로 바꿈
# - request.session[...] 저장  = 모델 전 임시 저장 (쉬는 재료 · B04 직접 입력 · 저장 뒤 안내) → DB 저장으로 바꿈
#   (저장 뒤 '한 번만 보여 줄 안내'(allergy_saved · allergy_excluded_msg)는 세션 그대로 써도 됨 → Django messages 로 바꿔도 됨)
# - 함수마다 위 '✍ 직접 쓸 부분' = 모델 연결 때 할 일 (순서대로) + 예시 코드
# - ✍ 안의 me = 로그인한 회원 (12/24 · 세션 session_id → Member · 만드는 법은 album/views.py 맨 위 current_member) · request.user 쓰지 않기
# - 그대로 두는 것: 입력 검사 함수(check_…) · Class 계산(value_to_class) · 119 규칙(emergency_names) · CSV 읽기
#
# 권한 (앨범과 같은 공통 함수 · album 쪽 '이 파일 읽는 법' 참고)
#   child = get_child(request) · 결과지 · 수치 · 반응 기록 = 부모만 (is_parent 아니면 403)
#   쉬는 재료 '이름'만 = 가족 중 perm_allergy_view=True 인 사람도 봄 (고치기는 부모만)
# 모델 이름 (12/18 설계): Allergen · Symptom · AllergyTest · AllergyResult · Reaction · ExcludedFood
# ─────────────────────────────────────────────

# ─────────────────────────────────────────────
# 팀 공통 base.html(home/base.html) 계약 값
# - show_sidebar: 오른쪽 아이 프로필 · 오늘의 육아 요약 / is_logged_in · has_child: 헤더 · 오른쪽 상태
# - 지금은 시연값 → 인증이 붙으면 서버에서 실제 로그인 · 아이 접근 권한으로 바꿈
# ─────────────────────────────────────────────
BASE_CONTEXT = {'show_sidebar': True, 'is_logged_in': True, 'has_child': True}


def render_page(request, template, context, **base):
    """공통 base 값 + 화면 값으로 render (base 로 화면마다 바꿀 수 있음: show_sidebar=False 등)"""
    return render(request, template, {**BASE_CONTEXT, **sidebar_child(request), **base, **context})


def sidebar_child(request):
    """통합(임시 · 12/28): 오른쪽 아이 프로필 칸 (이소윤 님 base.html 이 children · child 를 씀)
    로그인 회원의 아이 목록 + 고른 아이 (home 과 같은 child.utils.get_selected_child) · 비로그인이면 빈 값"""
    member_id = request.session.get('session_id')
    if not member_id:
        return {}
    from child.utils import get_selected_child
    try:
        children, child = get_selected_child(request, member_id)
    except Http404:
        return {}
    from django.utils import timezone
    age_days = (timezone.localdate() - child.birth_date).days if child else None   # '생후 N일' (home 과 같은 계산)
    return {'children': children, 'child': child, 'age_days': age_days}

# ─────────────────────────────────────────────
# B01 알레르기 홈  (주소: /allergy/)
# ① 결과지 올리기 (제목 옆 · 사진 · PDF · 직접 입력)   ② 반응 기록하기 (가장 크게)
# ③ 최근 검사 · 반응 한 줄씩 (자세히는 B03 결과 · 반응 기록 목록)
# ④ 쉬는 재료: 재료마다 이유 · 시작일, 추가는 작은 창 (#add-food)
# ⑤ 진료 갈 때 보여주기 (B06) · Class 보는 법 (0~6)
# ⑥ 참고용 문구   ⑦ 119 응급 안내 (모든 알레르기 화면 아래 띠) · 가족에게는 (미리보기 창 #family-view)
# - 화면을 조각(_xxx.html)으로 나눠 둠 → 나중에 다른 화면에 AJAX 로 끼워 넣을 때 조각만 돌려주면 됨
# - 응급 안내는 정해진 규칙(119)으로만, AI 가 판단하지 않음
# - 지금은 예시 데이터로 화면 모양만 확인
# (모델 연결 후: AllergyTest · Reaction · ExcludedFood(reason, start_date) 조회, 권한은 부모 · 가족 확인 함수로)
# ─────────────────────────────────────────────

# 쉬는 재료 이유 (ExcludedFood.reason 자리)
REASONS = [('test', '검사 양성'), ('reaction', '반응 있음'), ('etc', '기타')]

# Class 0~6 (검사지 기준 안내일 뿐 판단 아님)
CLASS_SCALE = [0, 1, 2, 3, 4, 5, 6]

# 응급 증상 (규칙 기반 · 하나라도 해당하면 119)
# (12/18 확인: 질병관리청 아나필락시스 자료(대한소아알레르기호흡기학회 개발자료) 4계통 기준 · docs/claude/symptom_seed.csv)
EMERGENCY_SIGNS = ['숨쉬기 힘들어하거나 쌕쌕거려요', '입술이 파래지거나 축 처져요', '피부 · 숨 · 배 증상이 두 가지 이상 함께 나타나요']

# 예시 데이터
EXAMPLE_RECENT_TEST = {'day': date(2026, 11, 20), 'kind': '혈액 검사', 'positive': 2}
EXAMPLE_RECENT_REACTION = {'day': date(2026, 12, 18), 'food': '땅콩버터 빵', 'symptom': '입 주변 발진'}
# 예시 쉬는 재료 (excluded_food 표 자리)
#   id: 주소 · 버튼에 쓰는 값 (public_id 자리, 예) '3f2a…' UUID 글자)
#   detail: 이유 한 줄 (예) 'Class 3' · '입 주변 발진')   source: 처음 넣은 곳 (예) '2026.11.20 혈액 검사')
#   start: 쉬기 시작한 날 · end: 다시 먹기 시작한 날 (None 이면 지금 쉬는 중)
def _ex_id(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'haruana-example-excluded/' + key))


EXAMPLE_EXCLUDED = [
    {'id': _ex_id('egg-white'), 'name': '달걀흰자', 'reason': 'test', 'detail': 'Class 3', 'memo': '',
     'source': '2026.11.20 혈액 검사', 'start': date(2026, 11, 20), 'end': None},
    {'id': _ex_id('milk'), 'name': '우유', 'reason': 'test', 'detail': 'Class 2', 'memo': '',
     'source': '2026.11.20 혈액 검사', 'start': date(2026, 11, 20), 'end': None},
    {'id': _ex_id('peanut'), 'name': '땅콩', 'reason': 'reaction', 'detail': '입 주변 발진', 'memo': '',
     'source': '2026.12.13 반응 기록', 'start': date(2026, 12, 13), 'end': None},
    {'id': _ex_id('soy'), 'name': '대두', 'reason': 'test', 'detail': 'Class 2', 'memo': '',
     'source': '2026.10.30 혈액 검사', 'start': date(2026, 10, 30), 'end': date(2026, 12, 10)},
]

# 모델 전까지는 고친 내용을 세션에 둠 (브라우저마다 따로 · 서버를 다시 켜도 쿠키에 남음)
EXCLUDED_SESSION_KEY = 'allergy_excluded'
EXCLUDED_NAME_MAX = 20       # B01 추가 창 · B03 표 이름칸과 같은 길이
EXCLUDED_MEMO_MAX = 100


# ✍ 모델 연결 후 excluded_all · excluded_save · excluded_add 는 지우고 ExcludedFood 로
#   excluded_all  → ExcludedFood.objects.filter(child=child).order_by('start_date')
#   excluded_now  → 위에 .filter(end_date__isnull=True)  (B01 · B03 · B05 · B06 이 그대로 부름 → 안의 몸통만 바꾸면 됨)
#   excluded_add  → 같은 이름이 쉬는 중이면 넣지 않기 (name_key 로 비교)
#                   ExcludedFood.objects.create(child=child, created_by=me, name=…, reason=…,
#                                               start_date=…, detail=…, source_test=…, source_reaction=…)
#   ※ 화면이 쓰는 칸 중 12/18 설계에 없는 것: memo (메모 100자) · public_id (버튼이 고를 때 쓰는 값)
#      → models.py ExcludedFood 에 추가 권장:
#        public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
#        memo = models.CharField(max_length=100, blank=True)
#   source(처음 넣은 곳) 글자는 source_test / source_reaction 에서 만들어 보여 줌 (예) '2026.11.20 혈액 검사')
def excluded_all(request):
    """쉬는 재료 전체 (지난 것 포함) · 세션에 고친 게 있으면 그것, 없으면 예시
    (모델 연결 후: ExcludedFood.objects.filter(child=…) · 권한은 부모만 고침)"""
    saved = request.session.get(EXCLUDED_SESSION_KEY)
    if saved is None:
        return [dict(f) for f in EXAMPLE_EXCLUDED]
    return [dict(f, start=date.fromisoformat(f['start']), end=date.fromisoformat(f['end']) if f['end'] else None)
            for f in saved]


def excluded_save(request, items):
    """세션에 저장 (날짜는 글자로 바꿔 넣음: 세션은 JSON 이라 date 를 못 담음)"""
    request.session[EXCLUDED_SESSION_KEY] = [
        dict(f, start=f['start'].isoformat(), end=f['end'].isoformat() if f['end'] else None) for f in items]


def excluded_now(request):
    """지금 쉬는 재료만 (end 가 없는 것) + 이유 이름 · B01 · B03 · B05 · B06 이 같이 씀"""
    reason_names = dict(REASONS)
    return [dict(f, reason_name=reason_names.get(f['reason'], '기타')) for f in excluded_all(request) if not f['end']]


def excluded_add(request, name, reason, start, detail='', source='직접 넣음'):
    """쉬는 재료 1개 추가 · 이미 쉬는 중인 같은 이름이면 넣지 않고 False"""
    items = excluded_all(request)
    if any(name_key(f['name']) == name_key(name) and not f['end'] for f in items):
        return False
    items.append({'id': str(uuid.uuid4()), 'name': name, 'reason': reason if reason in dict(REASONS) else 'etc',
                  'detail': detail, 'memo': '', 'source': source, 'start': start, 'end': None})
    excluded_save(request, items)
    return True


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 (가족은 쉬는 재료 이름만 보는 다른 화면 · 지금 #family-view 미리보기)
#   2) recent_test = AllergyTest.objects.filter(child=child, deleted_at=None, status='done').order_by('-test_date').first()
#      양성 수 = recent_test.results.filter(klass__gte=POSITIVE_FROM).count()   (related_name 은 models.py 에 맞춤)
#   3) recent_reaction = Reaction.objects.filter(child=child, deleted_at=None).order_by('-occurred_at').first()
#   4) 추가 POST: excluded_add(...) 그대로 (함수 몸통만 DB 로 바뀜)
#      B03 · B05 뒤 '추가할까요?'는 source_test / source_reaction 을 같이 넣기 (세션 allergy_saved 에 id 를 담아 두기)
def allergy_home(request):
    if request.method == 'POST':
        # 쉬는 재료 추가 → (모델 연결 후) ExcludedFood 저장 · 지금은 세션
        today = date.today()
        if request.POST.getlist('ask_name'):
            # B03 · B05 저장 후 '쉬는 재료에 추가할까요?' (#add-ask) → 이유는 검사 양성 / 반응 있음
            reason = request.POST.get('ask_reason', 'etc')
            for name in request.POST.getlist('ask_name')[:MANUAL_MAX_ROWS]:
                name = name.strip()[:EXCLUDED_NAME_MAX]
                if name:
                    excluded_add(request, name, reason, today, source='B03 결과 저장' if reason == 'test' else 'B05 반응 기록')
        else:
            # B01 '+ 재료 추가' 창 (#add-food) · 날짜가 틀리거나 앞날이면 오늘로
            name = request.POST.get('name', '').strip()[:EXCLUDED_NAME_MAX]
            try:
                start = min(date.fromisoformat(request.POST.get('start_date', '')), today)
            except ValueError:
                start = today
            if name:
                excluded_add(request, name, request.POST.get('reason', 'etc'), start)
        return redirect('allergy:home')
    excluded = excluded_now(request)
    context = {
        'recent_test': EXAMPLE_RECENT_TEST,
        'recent_reaction': EXAMPLE_RECENT_REACTION,
        'excluded': excluded,
        'reasons': REASONS,
        'class_scale': CLASS_SCALE,
        'emergency_signs': EMERGENCY_SIGNS,
        'today': date.today(),
        'parent_name': '서아 엄마',
        # B03 에서 저장하고 돌아왔을 때 (한 번만 보여 주고 지움)
        'saved': request.session.pop('allergy_saved', None),
    }
    return render_page(request, 'allergy/allergy_home.html', context)


# ─────────────────────────────────────────────
# B02 결과지 올리기  (주소: /allergy/upload/)
# ① 올리는 방법: 찍기(휴대폰 카메라 앱) · 사진 고르기 · PDF 올리기
# ② 촬영 가이드: 네 모서리 틀 (실제로 반듯하게 펴는 건 서버 OpenCV · B03 읽기 단계)
# ③ 밝기 안내: 브라우저에서 바로 계산해서 어두우면 다시 찍게 (allergy_upload.js)
# ④ 촬영 팁 3개   ⑤ 개인정보 안내   + 아래 빈 곳에 '결과지 없이 직접 입력' (B04)
# - 원본은 저장하지 않음: 메모리에서만 읽고 → 위치정보(EXIF) 지우기 → 이름 · 생년월일 · 등록번호 가린 사본만 저장
# - 글자 읽기(OCR)는 우리 서버 안에서 (결과지를 외부 클라우드로 보내지 않음)
# - 화면의 결과지 그림은 예시 · 실제 결과지는 가린 샘플만 테스트에 쓰고 git 에 넣지 않음
# ─────────────────────────────────────────────
UPLOAD_MAX_FILES = 3                       # 결과지가 2~3쪽인 경우까지
UPLOAD_MAX_MB = 10                         # 한 장에 10MB 까지
UPLOAD_TYPES = ('image/jpeg', 'image/png', 'application/pdf')


def check_upload_files(files):
    """올린 파일 검사 → 문제 있으면 안내 문구 목록 (브라우저 검사와 같은 규칙을 서버에서도 한 번 더)"""
    errors = []
    if not files:
        errors.append('결과지 사진이나 PDF를 골라 주세요')
    if len(files) > UPLOAD_MAX_FILES:
        errors.append(f'한 번에 {UPLOAD_MAX_FILES}장까지 올릴 수 있어요')
    for f in files:
        if f.content_type not in UPLOAD_TYPES:
            errors.append(f'{f.name}: JPG · PNG · PDF 만 올릴 수 있어요')
        if f.size > UPLOAD_MAX_MB * 1024 * 1024:
            errors.append(f'{f.name}: {UPLOAD_MAX_MB}MB 보다 커요')
    if errors:
        return errors
    # PDF (12/23): 열리는지 · 쪽 수까지 '최대 3장' 에 셈 (사진 1장 = 1 · PDF 는 쪽 수) → 기다리게 하지 않고 바로 안내
    try:
        if count_pages(files) > UPLOAD_MAX_FILES:
            errors.append(f'한 번에 {UPLOAD_MAX_FILES}장까지 올릴 수 있어요 (PDF 는 쪽 수로 세요)')
    except ocr_reader.PdfError as e:
        errors.append(str(e))
    return errors


def count_pages(files):
    """올린 결과지 장 수 (사진 1장 = 1 · PDF 는 쪽 수) — PDF 를 못 열면 ocr_reader.PdfError"""
    total = 0
    for f in files:
        if f.content_type == 'application/pdf':
            if not ocr_reader.pdf_available():
                raise ocr_reader.PdfError(ocr_reader.PDF_MSG)
            total += ocr_reader.pdf_page_count(f)
        else:
            total += 1
    return total


OCR_DEMO_FLAG = 'allergy_ocr_demo'         # OCR 이 설치 안 된 컴퓨터 → B03 에 '예시 결과예요' 안내 (한 번만)

# ─────────────────────────────────────────────
# 뒤에서 읽기 (12/22 · 임시 구조)
# - 왜: 결과지 한 장 읽는 데 20~30초 → 올리기 화면이 멈추지 않게, 바로 B03 으로 보내고 '읽는 중' 화면을 보여 줌
# - 어떻게: 올리면 번호(UUID)를 만들고 → 파이썬 스레드가 OCR → Django 캐시에 상태 · 결과를 적음
#           B03 은 2초마다 result_status(JSON)로 물어보고 다 읽히면 새로고침
# - 캐시 한 칸 = AllergyTest 한 줄을 흉내 냄 (status 이름도 같음: reading · check · failed)
#     {'owner': 세션 키, 'status', 'step'(1~3 읽는 단계), 'started'(시각), 'day', 'kind', 'pages',
#      'items'(다 읽으면), 'masked'(가린 사본 base64), 'msg'(실패 이유)}
# - 한계: 캐시는 서버 메모리 → 서버를 껐다 켜면 사라짐 · 서버 프로세스 하나일 때만 (발표 · 개발용으로 충분)
# - 원본 결과지는 저장하지 않음 (_MemFile 메모리 복사 · 다 읽으면 바로 버림 · 가린 사본만 남김)
#   ※ 2.5MB 넘는 파일은 Django 가 요청 동안 임시 파일로 잠깐 씀(요청 끝나면 지움) · Tesseract 도 조각을 임시 파일로 썼다 지움
#     완전히 메모리에서만 하려면 settings.py 에 FILE_UPLOAD_MAX_MEMORY_SIZE 를 올림 (앨범 업로드에도 적용 · 팀과 정하기)
# ─────────────────────────────────────────────
OCR_JOB_PREFIX = 'allergy_ocr_job:'
OCR_JOB_SECONDS = 60 * 60          # 캐시에 두는 시간 (1시간 안에 확인 · 저장)
OCR_STUCK_SECONDS = 5 * 60         # 5분이 지나도 '읽는 중'이면 실패로 봄 (스레드가 멈췄을 때)
READ_SECONDS_PER_PAGE = 30         # '읽는 중' 화면의 걸리는 시간 안내 (한 장 20~30초)


def job_key(public_id):
    return OCR_JOB_PREFIX + str(public_id)


class _MemFile(io.BytesIO):
    """올린 파일을 메모리로 복사 (요청이 끝나면 원래 파일은 닫혀서 뒤쪽 스레드가 못 읽음) · 이 복사본은 디스크에 안 씀"""
    def __init__(self, f):
        super().__init__(f.read())
        self.name, self.content_type, self.size = f.name, f.content_type, f.size


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 캐시 대신 DB: 시작할 때 views 에서 AllergyTest 를 status='reading' 으로 먼저 만들고 test.pk 를 넘김
#   2) step(n) 은 저장하지 않아도 됨 (단계 막대는 '글자 읽기' 에 고정) · 꼭 보이려면 캐시에 step 만 따로 둬도 됨
#   3) 다 읽으면:
#        test = AllergyTest.objects.get(pk=test_pk)
#        test.masked_file.save(f'{test.public_id}.jpg', ContentFile(base64.b64decode(read['masked_jpeg_b64'])))
#        AllergyResult.objects.bulk_create([AllergyResult(test=test, **result_fields(it)) for it in read['items']])
#        test.status = 'check'; test.save(update_fields=['status'])
#      실패면 test.status = 'failed' (실패 이유 칸이 없으니 화면은 FAIL_MSG 고정 · 이유를 보이려면 모델에 칸 추가)
#   4) 스레드 끝에서 꼭 from django.db import connection; connection.close()  (스레드마다 DB 연결이 따로 열림)
#   5) 나중에 서버가 여러 대면 Celery 같은 작업 큐로 바꿈 (이 함수 몸통은 그대로 작업 함수가 됨)
def run_ocr_job(public_id, files):
    """뒤쪽 스레드: 결과지 읽기 → 캐시에 결과 · 상태 적기 (화면과 따로 돎)"""
    key = job_key(public_id)

    def step(n):                       # 지금 단계 적기 (B03 단계 막대가 따라 움직임)
        job = cache.get(key)
        if job:
            job['step'] = n
            cache.set(key, job, OCR_JOB_SECONDS)

    try:
        read = ocr_reader.read_sheet(files, on_step=step)
    except Exception:
        logger.exception('알레르기 OCR 뒤에서 읽기 실패')   # 결과지 내용은 로그에 남기지 않음
        read = {'ok': False, 'msg': ocr_reader.FAIL_MSG}
    finally:
        for f in files:
            f.close()                  # 원본 결과지(메모리) 버리기
    job = cache.get(key)
    if job is None:                    # 그사이 캐시에서 사라짐 (오래됨 · 서버 재시작)
        return
    if read['ok']:
        job.update(status='check', step=len(READ_STEPS), items=read['items'], masked=read['masked_jpeg_b64'])
    else:
        job.update(status='failed', msg=read['msg'])
    cache.set(key, job, OCR_JOB_SECONDS)


def find_job(request, public_id):
    """캐시의 읽기 작업 → 없거나 내 것이 아니면 None (다른 브라우저에서 번호만 알아도 못 봄)"""
    job = cache.get(job_key(public_id))
    if not job or job.get('owner') != request.session.session_key:
        return None
    if job['status'] == 'reading' and time.time() - job.get('started', 0) > OCR_STUCK_SECONDS:
        job.update(status='failed', msg=ocr_reader.FAIL_MSG)     # 멈춘 작업 → 실패로
        cache.set(job_key(public_id), job, OCR_JOB_SECONDS)
    return job


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만: child = get_child(request) · if not is_parent(me, child): raise PermissionDenied
#   2) POST 검사는 check_upload_files 그대로 (PDF 는 쪽 수까지 셈 · 12/23)
#   3) 캐시 대신 DB 에 '읽는 중' 검사를 먼저 만들고 스레드에 번호를 넘김:
#        test = AllergyTest.objects.create(child=child, created_by=me, test_date=date.today(),
#                                          kind='blood', status='reading',
#                                          source='pdf' if any(f.content_type == 'application/pdf' for f in files) else 'photo')
#      ※ 'pdf' 는 models.py Source 에 이미 있음 (12/23 PDF 읽기) · 쪽 수는 count_pages(files) (따로 저장할 칸은 없어도 됨)
#        threading.Thread(target=run_ocr_job, args=(test.pk, mem), daemon=True).start()
#        return redirect('allergy:result', public_id=test.public_id)
#      ※ OCR 이 읽은 글자 전체(ocr_text)는 저장하지 않음 (이름 · 등록번호가 섞여 있음 · 가린 사본 이미지만 보관)
#   4) OCR 미설치(ocr_reader.available() False) 예시 결과 분기 · OCR_DEMO_FLAG 는 지움
def result_upload(request):
    errors = []
    if request.method == 'POST':
        files = request.FILES.getlist('files')
        errors = check_upload_files(files)              # PDF 도 여기서 열어 보고 쪽 수를 셈 (12/23)
        if not errors:
            if not ocr_reader.available():
                # 이 컴퓨터엔 OCR 패키지 · Tesseract 가 없음 → 지금처럼 예시 결과로 (B03 에 안내 한 줄)
                request.session[OCR_DEMO_FLAG] = True
                return redirect('allergy:result', public_id=EXAMPLE_RESULT_ID)
            # 뒤에서 읽기: 캐시에 '읽는 중'을 적고 스레드 시작 → 바로 B03 (읽는 중 화면)
            if not request.session.session_key:
                request.session.save()                  # 주인 확인용 세션 키 만들기
            public_id = uuid.uuid4()
            mem = [_MemFile(f) for f in files]
            cache.set(job_key(public_id), {
                'owner': request.session.session_key,
                'status': 'reading', 'step': 1, 'started': time.time(),
                'day': date.today().isoformat(), 'kind': '혈액 검사', 'pages': count_pages(mem),   # PDF 는 쪽 수
            }, OCR_JOB_SECONDS)
            threading.Thread(target=run_ocr_job, args=(public_id, mem), daemon=True).start()
            return redirect('allergy:result', public_id=public_id)

    context = {
        'errors': errors,
        'max_files': UPLOAD_MAX_FILES,
        'max_mb': UPLOAD_MAX_MB,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/result_upload.html', context)


# ✍ 직접 쓸 부분 (모델 연결 후)
#   test = get_object_or_404(AllergyTest, public_id=public_id, child=child, deleted_at=None)  # 부모만
#   return JsonResponse({'status': test.status})   (step 은 캐시에 따로 둘 때만)
def result_status(request, public_id):
    """B03 '읽는 중' 화면이 2초마다 물어봄 → {'status': reading · check · failed, 'step': 1~4}"""
    job = find_job(request, public_id)
    if job is None:
        raise Http404('결과를 찾을 수 없어요')
    return JsonResponse({'status': job['status'], 'step': job.get('step', 1)})


# ─────────────────────────────────────────────
# B03 읽은 결과 확인  (주소: /allergy/result/<UUID>/)
# ① 읽기 단계: 글자 읽기 → 개인정보 가리기 → 항목 찾기 → 확인하기
# ② 가린 사본: 작게 보여 주고 누르면 크게 (#masked-view) · 원본은 저장 안 함
# ③ 읽은 결과: 재료 · 수치(kU/L) · Class 표 → 숫자를 누르면 그 자리에서 고침, 수치를 고치면 Class 자동 계산
# ④ 다시 봐 주세요: 흐릿하게 읽힌 줄 표시 (부모가 결과지와 비교)
# ⑤ 빠진 재료 추가 (B04 직접 입력)   ⑥ 확인했어요 · 저장 → B01 (새 양성 재료가 있으면 쉬는 재료에 추가할지 한 번 물음)
# - 부모가 확인한 값만 저장 (OCR 값을 그대로 저장하지 않음)
# - 결과지 글자는 우리 서버 안에서만 읽음 (외부 AI · 클라우드로 보내지 않음)
# (모델 연결 후: AllergyTest(public_id, child, test_date, kind, masked_file, status) + AllergyResult(item_name, value, klass, needs_check, edited))
# ─────────────────────────────────────────────
# Class 기준 (ImmunoCAP 등 많이 쓰는 기준 · kU/L) — 검사 기기마다 조금 다를 수 있어 참고용
CLASS_RANGES = [
    (0, None, 0.35, '0.35 미만'),
    (1, 0.35, 0.7, '0.35 ~ 0.7'),
    (2, 0.7, 3.5, '0.7 ~ 3.5'),
    (3, 3.5, 17.5, '3.5 ~ 17.5'),
    (4, 17.5, 50, '17.5 ~ 50'),
    (5, 50, 100, '50 ~ 100'),
    (6, 100, None, '100 이상'),
]
POSITIVE_FROM = 2          # Class 2 이상이면 '쉬는 재료에 추가할까요?' 를 물어봄 (판단이 아니라 안내)
READ_STEPS = ['글자 읽기', '개인정보 가리기', '항목 찾기', '확인하기']


def value_to_class(value):
    """수치(kU/L) → Class (위 기준표 그대로 · JS 와 같은 규칙)"""
    for klass, low, high, _ in CLASS_RANGES:
        if (low is None or value >= low) and (high is None or value < high):
            return klass
    return 0


# 예시 결과 1건 (실제는 B02 에서 올린 결과지마다 하나씩 생김)
EXAMPLE_RESULT_ID = uuid.uuid5(uuid.NAMESPACE_URL, 'haruana-example-allergy-result/2026-11-20')
EXAMPLE_RESULT = {
    'day': date(2026, 11, 20),
    'kind': '혈액 검사',
    'pages': 1,
    # unsure=True: 흐릿하게 읽혀서 부모가 꼭 봐야 하는 줄 · reason: 왜 다시 봐야 하는지 (AllergyResult.check_reason)
    'items': [
        {'name': '달걀흰자', 'value': '5.12', 'klass': 3, 'unsure': False, 'reason': ''},
        {'name': '우유', 'value': '1.88', 'klass': 2, 'unsure': False, 'reason': ''},
        {'name': '대두', 'value': '0.41', 'klass': 1, 'unsure': False, 'reason': ''},
        {'name': '밀', 'value': '0.32', 'klass': 0, 'unsure': True, 'reason': '수치가 흐릿해요'},
        {'name': '땅콩', 'value': '0.20', 'klass': 0, 'unsure': False, 'reason': ''},
    ],
}


# ─────────────────────────────────────────────
# B03 줄 ↔ DB(AllergyResult) 칸 맞추기 (12/21)
# - 화면 줄(세션) 모양: {'name', 'value', 'klass', 'unsure', 'reason', 'orig', 'manual'}
#     value  = 결과지 글자 그대로 ('5.12' · '<0.35' · '>100')
#     orig   = 처음 읽은 값 '이름|수치|Class' (부모가 고쳤는지 비교용 → edited)
# - DB 칸 (AllergyResult): item_name · value(Decimal) · value_mark('<' '>' '') · klass
#                         · needs_check · check_reason · edited
# - 모델 연결 때: AllergyResult(test=test, **result_fields(it)) 한 줄로 저장
# ─────────────────────────────────────────────
def _same_value(text):
    """수치 글자를 비교용으로 맞춤: '0.320' · ' 0.32' → '0.32' (숫자가 아니면 그대로)"""
    t = str(text).strip()
    mark = t[0] if t[:1] in ('<', '>') else ''
    try:
        return mark + format(Decimal(t[len(mark):].strip()).normalize(), 'f')
    except InvalidOperation:
        return t


def row_orig(it):
    """처음 읽은 값 표시 '이름|수치|Class' (B03 숨은 칸 orig 에 넣어 두고, 저장할 때 비교)
    수치는 _same_value 로 맞춰서 '0.32' → '0.320' 처럼 모양만 바뀐 건 고친 것으로 보지 않음"""
    return f"{str(it.get('name', '')).strip()}|{_same_value(it.get('value', ''))}|{it.get('klass', '')}"


def clean_reason(text):
    """숨은 칸 reason 은 브라우저에서 바꿀 수 있음 → 정해 둔 문장(ocr_reader.REASON_TEXT)만 받음"""
    known = set(ocr_reader.REASON_TEXT.values())
    parts = [t.strip() for t in str(text).split(' · ')]
    return ' · '.join(t for t in parts if t in known)[:100]


def result_fields(it):
    """화면 줄 하나 → AllergyResult 칸 dict (allergen 은 이름으로 따로 찾음)
    예) {'name': '밀', 'value': '<0.35', 'klass': 0, ...}
      → {'item_name': '밀', 'value': Decimal('0.35'), 'value_mark': '<', 'klass': 0, ...}"""
    raw = str(it.get('value', '')).strip()
    mark = raw[0] if raw[:1] in ('<', '>') else ''
    try:
        value = Decimal(raw[len(mark):].strip()) if raw[len(mark):].strip() else None
    except InvalidOperation:
        value = None                        # check_result_items 가 먼저 걸러서 보통은 안 옴
    return {
        'item_name': it['name'],
        'value': value,
        'value_mark': mark if value is not None else '',
        'klass': it['klass'] if it['klass'] != '' else None,   # 못 읽은 줄(빈 칸)은 비움 → klass 칸 null=True 필요
        'needs_check': bool(it.get('unsure')),
        'check_reason': (it.get('reason') or '')[:100],
        # 부모가 고친 줄: 처음 읽은 값(orig)과 다르면 True · 직접 입력(manual) 줄은 고친 것으로 보지 않음
        # ✍ 모델 연결 후: orig 도 브라우저 값이라, 저장 직전 DB 에 있던 줄(처음 읽은 값)과 비교하는 게 더 안전
        'edited': bool(it.get('orig')) and it['orig'] != row_orig(it) and not it.get('manual'),
    }


def check_result_items(post):
    """POST 로 온 줄들을 읽고 검사 → (줄 목록, 안내 문구 목록)"""
    items, errors = [], []
    names = post.getlist('name')
    values = post.getlist('value')
    klasses = post.getlist('klass')
    unsures = set(post.getlist('unsure'))          # 아직 '다시 봐 주세요' 인 줄 번호
    manuals = set(post.getlist('manual'))          # B04 에서 직접 입력한 줄 번호 (표시만)
    reasons = post.getlist('reason')               # 줄마다 '다시 봐 주세요' 이유 (숨은 칸)
    origs = post.getlist('orig')                   # 줄마다 처음 읽은 값 (숨은 칸 · edited 계산용)
    for i, (name, value, klass) in enumerate(zip(names, values, klasses)):
        name, value = name.strip(), value.strip()
        unsure = str(i) in unsures
        row = {'name': name, 'value': value, 'klass': klass, 'unsure': unsure,
               'manual': str(i) in manuals, 'error': '',
               # 부모가 '다시 봐 주세요'를 풀었으면 이유도 지움
               'reason': clean_reason(reasons[i] if i < len(reasons) else '') if unsure else '',
               'orig': origs[i] if i < len(origs) else ''}
        class_ok = klass.isdigit() and 0 <= int(klass) <= 6
        try:
            if value == '' and class_ok:
                row['klass'] = int(klass)            # 수치 없이 Class 만 있는 줄 (B04 직접 입력)
            else:
                # 결과지 표기 '<0.35' · '<0.10' (측정 하한 미만) · '>100' 도 받음 → '<X' 는 X 바로 아래로 계산 (Class 0)
                mark = value[0] if value[:1] in ('<', '>') else ''
                number = float(value[len(mark):].strip())
                if number < 0 or not math.isfinite(number):
                    raise ValueError
                if mark == '<':
                    number = max(number - 1e-9, 0)
                row['klass'] = int(klass) if class_ok else value_to_class(number)
        except ValueError:
            row['klass'] = int(klass) if class_ok else ''     # 다시 보여 줄 때 고른 Class 그대로 (빈 값은 빈 칸)
            row['error'] = '숫자로 적어 주세요 (예: 0.41)'
            errors.append(f'{name or str(i + 1) + "번째 줄"}: 수치를 숫자로 적어 주세요')
        if not name:
            row['error'] = '재료 이름을 적어 주세요'
            errors.append(f'{i + 1}번째 줄: 재료 이름이 비어 있어요')
        items.append(row)
    if not items:
        errors.append('저장할 결과가 없어요')
    return items, errors


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) test = get_object_or_404(AllergyTest, public_id=public_id, child=child, deleted_at=None) · 부모만
#      if not is_parent(me, child): raise PermissionDenied
#   2) 화면 줄 = test 의 AllergyResult 들 → 화면 줄 모양으로 (value_mark + value → '<0.35')
#        items = [{'name': r.item_name, 'value': f'{r.value_mark}{r.value}' if r.value is not None else '',
#                  'klass': r.klass, 'unsure': r.needs_check, 'reason': r.check_reason} for r in test.results.all()]
#      가린 사본 = test.masked_file.url (지금은 세션 base64 → data:image/jpeg)
#   3) 저장 POST: check_result_items 그대로 검사 → 줄 다시 저장 (edited 는 result_fields 가 계산)
#        test.results.all().delete()
#        AllergyResult.objects.bulk_create([AllergyResult(test=test, **result_fields(it)) for it in items])
#      → test.status='done' → 새 양성 재료는 세션 allergy_saved['ask'] 로 B01 에서 '추가할까요?'
#      (캐시 · 세션 지우는 부분은 없앰)
#   4) 이미 쉬는 재료 = excluded_now(request) 그대로
def result_check(request, public_id):
    result = find_result(request, public_id)
    if result is None:
        raise Http404('결과를 찾을 수 없어요')     # 없는 결과 · 내 아이 것이 아닌 결과 (모델 연결 후 child__member=me 로 거름)
    # 아직 읽는 중 · 읽기 실패 (12/22) → 표 대신 안내 카드만 (같은 주소 · JS 가 2초마다 상태 확인)
    state = result.get('state', '')
    if state in ('reading', 'failed'):
        pages = result['pages']
        return render_page(request, 'allergy/result_check.html', {
            'result': result,
            'public_id': public_id,
            'state': state,
            'steps': READ_STEPS,
            'step_now': result.get('step', 1),
            'wait_text': f'{READ_SECONDS_PER_PAGE}초' if pages <= 1 else f'{math.ceil(pages * READ_SECONDS_PER_PAGE / 60)}분',
            'fail_msg': result.get('msg') or ocr_reader.FAIL_MSG,
            'emergency_signs': EMERGENCY_SIGNS,
        })
    items = result['items']
    errors = []

    if request.method == 'POST':
        items, errors = check_result_items(request.POST)
        if not errors:
            # 예시 단계: 확인 · 저장했으니 B04 직접 입력 줄 · OCR 로 읽은 결과(가린 사본 포함)는 세션에서 지움
            store = request.session.get(MANUAL_SESSION_KEY, {})
            if store.pop(str(public_id), None) is not None:
                request.session[MANUAL_SESSION_KEY] = store
            cache.delete(job_key(public_id))       # 뒤에서 읽은 결과(가린 사본 포함)도 지움
            # (모델 연결 후) AllergyResult 저장 · 부모가 확인한 값 그대로 (edited=고친 줄) · AllergyTest.status='done'
            # 새 양성 재료 = Class 2 이상인데 아직 쉬는 재료에 없는 것 → B01 에서 추가할지 물어봄
            already = {f['name'] for f in excluded_now(request)}
            new_positive = [it['name'] for it in items if it['klass'] >= POSITIVE_FROM and it['name'] not in already]
            request.session['allergy_saved'] = {
                'day': result['day'].strftime('%m.%d'),
                'count': len(items),
                'ask': new_positive,
            }
            url = redirect('allergy:home')['Location']
            return redirect(url + ('#add-ask' if new_positive else ''))

    # 처음 읽은 값 표시 (숨은 칸 orig) — 다시 보여 줄 때(POST 오류)는 폼에서 온 값 그대로
    for it in items:
        it.setdefault('orig', row_orig(it))
        it.setdefault('reason', '')
        it['reasons'] = [r for r in it['reason'].split(' · ') if r]   # 말풍선에 이유 하나씩 한 줄로 (12/22)

    # 이번 결과 한눈에 (Class 2 이상 · 이미 쉬는 재료 · 새 후보) — JS 도 같은 규칙으로 바로 다시 계산
    excluded_names = [f['name'] for f in excluded_now(request)]
    positive = [it['name'] for it in items if isinstance(it['klass'], int) and it['klass'] >= POSITIVE_FROM]
    glance = {
        'positive': positive,
        'already': [n for n in positive if n in excluded_names],
        'new': [n for n in positive if n not in excluded_names],
        'excluded': excluded_names,
    }

    context = {
        'result': result,
        'public_id': public_id,
        'glance': glance,
        'items': items,
        'errors': errors,
        'unsure_count': sum(1 for it in items if it['unsure']),
        'steps': READ_STEPS,
        'step_now': len(READ_STEPS),        # 다 읽음 → 마지막 '확인하기' 단계
        'class_ranges': CLASS_RANGES,
        'class_ranges_js': [[c, low, high] for c, low, high, _ in CLASS_RANGES],   # JS 자동 계산용 (같은 기준)
        'class_numbers': CLASS_SCALE,
        'emergency_signs': EMERGENCY_SIGNS,
        # OCR 이 설치 안 된 컴퓨터에서 올렸을 때 (예시 결과로 옴 · 한 번만)
        'ocr_demo': public_id == EXAMPLE_RESULT_ID and request.session.pop(OCR_DEMO_FLAG, False),
    }
    return render_page(request, 'allergy/result_check.html', context)


# ─────────────────────────────────────────────
# B04 직접 입력  (주소: /allergy/manual/  ·  /allergy/manual/?to=<결과 UUID>)
# - 입구 두 곳이 같은 화면: B02 '직접 입력 ›'(새 검사) · B03 '+ 빠진 재료 추가 ›'(?to= 그 결과에 줄 더하기)
# ① 검사 종류 칩 · 검사 날짜 (새 검사일 때만 · 미래 날짜 안 됨)
# ② 재료 고르기: 자주 검사하는 26가지 칩(allergen_seed.csv) + 다른 재료 찾기(결과지_항목사전_v2.csv · json_script → JS)
#    목록에 없는 재료는 이름칸에 그대로 적어도 됨
# ③ 줄마다 재료 · 수치(kU/L) · Class — 둘 중 하나만 있어도 됨, 수치가 있으면 Class 자동 (value_to_class · JS 같은 규칙)
# ④ 저장 → B03 확인 화면 (다시 봐 주세요 · 새 양성 → 쉬는 재료? 흐름 그대로)
# - 지금은 모델이 없어 세션(allergy_manual)에 담아 둠: {결과 UUID: {'new', 'day', 'kind', 'items'}}
#   새 검사는 새 UUID 를 만들고, ?to= 는 그 결과 UUID 에 줄을 더함 → B03 이 세션 값을 합쳐 보여 줌
# - JS 가 꺼져 있어도 기본 빈 줄 + '고른 재료 표에 넣기' 버튼으로 입력 가능 (서버 검사가 기준)
# (모델 연결 후: AllergyTest(public_id, child, test_date, kind, source='manual') + AllergyResult(item_name, value, klass))
# ─────────────────────────────────────────────
MANUAL_SESSION_KEY = 'allergy_manual'
MANUAL_BLANK_ROWS = 3          # JS 없이도 바로 적을 수 있는 빈 줄 수
MANUAL_MAX_ROWS = 40
NAME_MAX = 20                  # B03 표 이름칸과 같은 길이
TEST_KINDS = [('blood', '혈액 (특이 IgE)'), ('mast', 'MAST'), ('skin', '피부 단자'), ('etc', '기타')]
TEST_KIND_TITLES = {'blood': '혈액 검사', 'mast': 'MAST 검사', 'skin': '피부 단자 검사', 'etc': '기타 검사'}

# 재료 목록 CSV (docs/claude/ · 프로젝트 밖) — settings.ALLERGY_DATA_DIR 로 바꿀 수 있음
# BASE_DIR = .../팀프로젝트/teamproject/mompa → 세 단계 위가 저장소 루트
ALLERGY_DATA_DIR = Path(getattr(settings, 'ALLERGY_DATA_DIR', Path(settings.BASE_DIR).parents[2] / 'docs' / 'claude'))
SEED_CSV = 'allergen_seed.csv'
ITEM_CSV = '결과지_항목사전_v2.csv'


@lru_cache(maxsize=None)
def read_csv_rows(filename):
    """CSV 를 한 번만 읽어 캐시 · 파일이 없거나 깨져도 화면은 빈 목록으로 (자유 입력은 됨)"""
    try:
        with open(ALLERGY_DATA_DIR / filename, encoding='utf-8-sig', newline='') as f:
            return tuple(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        logger.warning('알레르기 CSV 를 못 읽었어요: %s (%s)', filename, e)
        return ()


SEED_DISPLAY = {'알류': '달걀(알류)'}   # 공식 표시 이름이 낯선 재료 → 부모가 알아보기 쉬운 이름 + 공식 이름


@lru_cache(maxsize=None)
def seed_allergens():
    """칩으로 보여 줄 재료 26가지 → ((이름, 다른 이름 목록), ...)"""
    out = []
    for r in read_csv_rows(SEED_CSV):
        name = (r.get('name_ko') or '').strip()
        name = SEED_DISPLAY.get(name, name)
        if name:
            out.append((name, tuple(s.strip() for s in (r.get('synonyms') or '').split('|') if s.strip())))
    return tuple(out)


@lru_cache(maxsize=None)
def search_items():
    """다른 재료 찾기 목록 (JS 로 거름) → [{'n': 이름, 'g': 묶음, 'a': 다른 이름}]
    - 총 IgE 는 Class 규칙이 달라서 뺌 · 이름이 겹치는 '성분' 항목은 코드를 붙여 구분"""
    rows = [r for r in read_csv_rows(ITEM_CSV)
            if (r.get('name_ko') or '').strip() and (r.get('group') or '').strip() != 'IgE']
    counts = Counter(r['name_ko'].strip() for r in rows)
    items, seen = [], set()
    for name, synonyms in seed_allergens():               # 칩 재료도 다른 이름(계란 → 알류)으로 찾게
        items.append({'n': name, 'g': '자주 검사하는 재료', 'a': ' '.join(synonyms)})
        seen.add(name)
    for r in rows:
        name, code = r['name_ko'].strip(), (r.get('code') or '').strip()
        label = f'{name} ({code})' if counts[name] > 1 and code else name
        if label in seen or len(label) > NAME_MAX:
            continue
        seen.add(label)
        items.append({'n': label, 'g': (r.get('group') or '').strip(), 'a': ''})
    return tuple(items)


def name_key(name):
    """같은 재료인지 볼 때: 띄어쓰기 · 대소문자 무시"""
    return re.sub(r'\s+', '', name).lower()


# ✍ 직접 쓸 부분 (모델 연결 후) — 이 함수는 get_object_or_404 한 줄로 바뀜
#   test = get_object_or_404(AllergyTest, public_id=public_id, child=child, deleted_at=None)  # 부모만
#   가린 사본은 test.masked_file.url (캐시 find_job · 세션 MANUAL_SESSION_KEY 는 지움)
def find_result(request, public_id):
    """결과 UUID → 화면에 쓸 결과 (예시 결과 · 뒤에서 읽은 결과(캐시 find_job) + 세션의 직접 입력 줄 합침) · 없으면 None
    (모델 연결 후: AllergyTest.objects.filter(public_id=..., child=child, deleted_at=None) · 부모만)"""
    manual = request.session.get(MANUAL_SESSION_KEY, {}).get(str(public_id))
    ocr = None if public_id == EXAMPLE_RESULT_ID else find_job(request, public_id)   # 뒤에서 읽은 결과 (캐시)
    if public_id == EXAMPLE_RESULT_ID:
        result = dict(EXAMPLE_RESULT, items=[dict(it) for it in EXAMPLE_RESULT['items']])
    elif ocr:
        result = {
            'day': date.fromisoformat(ocr['day']),
            'kind': ocr.get('kind', '혈액 검사'),
            'pages': ocr.get('pages', 1),
            'ocr': True,             # 이 서버에서 글자 읽기로 읽은 결과 (가린 사본 = 실제 그림)
            'masked': ocr.get('masked', ''),
            'items': [dict(it) for it in ocr.get('items', [])],
            # 'reading' 읽는 중 · 'failed' 읽기 실패 · '' 다 읽음 (12/22)
            'state': '' if ocr['status'] == 'check' else ocr['status'],
            'step': ocr.get('step', 1),
            'msg': ocr.get('msg', ''),
        }
        if result['state']:
            return result            # 읽는 중 · 실패면 직접 입력 줄은 아직 합치지 않음
    elif manual and manual.get('new'):
        result = {
            'day': date.fromisoformat(manual['day']),
            'kind': TEST_KIND_TITLES.get(manual.get('kind'), '기타 검사'),
            'pages': 0,
            'manual': True,          # 결과지 없이 직접 입력한 검사 (가린 사본 · 읽기 단계 없음)
            'items': [],
        }
    else:
        return None
    if manual:
        result['items'] += [dict(it, unsure=False, manual=True) for it in manual.get('items', [])]
    return result


def parse_target(request):
    """?to=<결과 UUID> → (UUID, 결과) · 없으면 (None, None) · 틀린 값 · 모르는 결과면 404"""
    raw = request.GET.get('to', '').strip()
    if not raw:
        return None, None
    try:
        target_id = uuid.UUID(raw)
    except ValueError:
        raise Http404('결과를 찾을 수 없어요')
    result = find_result(request, target_id)
    if result is None:
        raise Http404('결과를 찾을 수 없어요')
    return target_id, result


def blank_row():
    return {'name': '', 'value': '', 'klass': '', 'error': ''}


def pad_rows(rows):
    """입력한 줄 뒤에 빈 줄을 붙임 (JS 없이도 더 적을 수 있게)"""
    rows = rows[:MANUAL_MAX_ROWS]
    return rows + [blank_row() for _ in range(max(1, MANUAL_BLANK_ROWS - len(rows)))]


def check_manual_rows(post, existing_names=(), require=True):
    """B04 POST 의 줄들 → (화면용 줄, 저장할 줄, 안내 문구)
    - 완전히 빈 줄은 건너뜀 · 칩으로 골랐는데 표에 없는 재료는 줄로 붙여 줌
    - require=False: '고른 재료 표에 넣기'(JS 없을 때) → 줄만 만들고 오류는 안 냄"""
    rows, items, errors = [], [], []
    seen = {}
    existing = {name_key(n) for n in existing_names}
    triples = zip_longest(post.getlist('name'), post.getlist('value'), post.getlist('klass'), fillvalue='')
    raw = [(n.strip(), v.strip(), k.strip()) for n, v, k in triples]
    in_table = {name_key(n) for n, _, _ in raw if n}
    raw += [(p.strip(), '', '') for p in post.getlist('pick') if p.strip() and name_key(p) not in in_table]

    for name, value, klass in raw:
        if not (name or value or klass):
            continue
        if len(rows) >= MANUAL_MAX_ROWS:
            errors.append(f'한 번에 {MANUAL_MAX_ROWS}줄까지 넣을 수 있어요')
            break
        row = {'name': name[:NAME_MAX], 'value': value, 'klass': klass, 'error': ''}
        rows.append(row)
        if not require:
            continue
        label = name or f'{len(rows)}번째 줄'
        number = None
        if value:
            try:
                number = float(value)
                if number < 0 or not math.isfinite(number):
                    raise ValueError
            except ValueError:
                number = None
                row['error'] = '수치는 0 이상 숫자로 적어 주세요 (예: 0.41)'
        if klass and not (klass.isdigit() and 0 <= int(klass) <= 6):
            row['error'] = 'Class 는 0 ~ 6 중에서 골라 주세요'
        if not name:
            row['error'] = '재료 이름을 적어 주세요'
        elif len(name) > NAME_MAX:
            row['error'] = f'재료 이름은 {NAME_MAX}자까지 적을 수 있어요'
        elif not value and not klass:
            row['error'] = '수치나 Class 중 하나는 적어 주세요'
        elif name_key(name) in existing:
            row['error'] = '이미 결과에 있는 재료예요 · 확인 화면 표에서 고쳐 주세요'
        elif name_key(name) in seen:
            row['error'] = f'같은 재료가 {seen[name_key(name)]}번째 줄에도 있어요'
        if name:
            seen.setdefault(name_key(name), len(rows))
        if row['error']:
            errors.append(f'{label}: {row["error"]}')
            continue
        items.append({
            'name': name,
            'value': value,
            'klass': int(klass) if klass else value_to_class(number),
        })

    if require and not rows:
        errors.append('재료를 하나 이상 넣어 주세요')
    return rows, items, errors


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만
#   2) 새 검사 (?to 없음): AllergyTest.objects.create(child=child, created_by=me, test_date=…, kind=…,
#                                                    source='manual', status='done')
#      빠진 재료 추가 (?to=<UUID>): 그 AllergyTest 에 줄만 더함
#   3) 줄마다: AllergyResult.objects.create(test=test, item_name=…, value=…, klass=value_to_class(value),
#                                          allergen=이름으로 찾은 Allergen 또는 None)
#   4) check_manual_rows · search_items · seed_allergens 는 그대로 (CSV → 나중에 Allergen 표로 바꿔도 됨)
def result_manual(request):
    target_id, target = parse_target(request)
    today = date.today()
    form = {'kind': TEST_KINDS[0][0], 'day': today.isoformat()}
    rows = pad_rows([])
    errors = []

    if request.method == 'POST':
        existing = [it['name'] for it in target['items']] if target else []
        if not target:
            form = {'kind': request.POST.get('kind', ''), 'day': request.POST.get('day', '').strip()}
        building = request.POST.get('do') == 'rows'          # JS 없이 칩으로 고른 재료를 표에 넣기만
        filled, items, errors = check_manual_rows(request.POST, existing, require=not building)
        rows = pad_rows(filled)

        day = None
        if not target and not building:
            if form['kind'] not in dict(TEST_KINDS):
                errors.insert(0, '검사 종류를 골라 주세요')
            try:
                day = date.fromisoformat(form['day'])
                if day > today:
                    errors.insert(0, '검사 날짜는 오늘이나 지난 날로 골라 주세요')
            except ValueError:
                errors.insert(0, '검사 날짜를 골라 주세요')

        if not building and not errors:
            store = request.session.get(MANUAL_SESSION_KEY, {})
            if target:
                entry = store.setdefault(str(target_id), {'new': False, 'items': []})
                entry['items'] = entry.get('items', []) + items
                result_id = target_id
            else:
                result_id = uuid.uuid4()
                store[str(result_id)] = {'new': True, 'day': day.isoformat(), 'kind': form['kind'], 'items': items}
            request.session[MANUAL_SESSION_KEY] = store
            return redirect('allergy:result', public_id=result_id)

    picked = {name_key(r['name']) for r in rows if r['name']}
    context = {
        'target_id': target_id,
        'target': target,
        'form': form,
        'today': today,
        'kinds': TEST_KINDS,
        'seed': [{'name': n, 'on': name_key(n) in picked} for n, _ in seed_allergens()],
        'search_items': list(search_items()),
        'existing_names': [it['name'] for it in target['items']] if target else [],
        'rows': rows,
        'errors': errors,
        'class_scale': CLASS_SCALE,
        'class_ranges': CLASS_RANGES,
        'class_ranges_js': [[c, low, high] for c, low, high, _ in CLASS_RANGES],
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/result_manual.html', context)


# ─────────────────────────────────────────────
# B05 반응 기록 · 응급 안내  (주소: /allergy/reaction/)
# ① 무엇을 먹었나요: 직접 적기 + 전에 적은 재료 · 쉬는 재료 칩, '처음 먹어 본 음식'
# ② 언제였나요: 먹은 시각 · 반응 시각 (방금 / 30분 전 / 1시간 전 빠른 칩)
# ③ 어떤 증상인가요: 응급 증상(빨간 칸)을 누르면 저장 전에 바로 큰 119 안내 (JS) · JS 없으면 저장 누를 때 서버가 안내
# ④ 사진 1장 · 메모 (선택, 부모만 · 우리 서버에만)   ⑤ 저장 → B01 (이 재료를 쉬는 재료에 넣을지 한 번 물음)
# - 응급 여부는 증상 목록에 정해 둔 표시로만 (AI 가 판단하지 않음)
# - 증상 목록: docs/claude/symptom_seed.csv 에 등록 (질병관리청 아나필락시스 자료 4계통: 피부 · 점막 / 호흡기 / 심혈관 · 신경 / 소화기,
#   출처: 대한소아알레르기호흡기학회 개발자료) + 아기 행동(참고: AAP · Mass General)
#   공식 용어(official)는 B06 진료 요약용, 화면에는 부모가 눈으로 볼 수 있는 표현(label)
# - 119 규칙 (정해 둔 규칙 · AI 판단 아님)
#   ① 위험 증상(severe=1: 호흡곤란 · 쌕쌕거림 · 청색증 · 실신) 하나만 골라도
#   ② 4계통 중 2계통 이상을 같이 골라도 (질병관리청 기준 '2가지 이상') · 아기 행동 · 기타는 세지 않음
# (모델 연결 후: Reaction(child, allergen, food_name, is_new_food, ate_at, occurred_at, photo, memo) + symptoms(ManyToMany · reaction_symptom 표),
#  Symptom(name, is_emergency, sort_order) 은 fixture 로, 권한은 child__member=me)
# ─────────────────────────────────────────────
SYMPTOM_CSV = 'symptom_seed.csv'
COUNT_GROUPS = {'skin', 'resp', 'circ', 'gut'}   # ② 계통 수에 세는 묶음 (baby · etc 는 안 셈)
GROUP_ORDER = ['skin', 'resp', 'gut', 'baby', 'etc']   # 화면에서 묶어 보여 줄 순서 (위험 증상은 맨 위 따로)
# CSV 를 못 읽을 때 안전망: 위험 증상만이라도 (응급 안내가 빠지면 안 되므로)
SYMPTOMS_FALLBACK = [
    {'code': 'breath', 'group': 'resp', 'group_name': '호흡기', 'official': '호흡곤란', 'label': '숨쉬기 힘들어해요', 'severe': True},
    {'code': 'wheeze', 'group': 'resp', 'group_name': '호흡기', 'official': '쌕쌕거림', 'label': '쌕쌕거리거나 목이 쉰 소리를 내요', 'severe': True},
    {'code': 'cyan', 'group': 'circ', 'group_name': '심혈관 · 신경', 'official': '청색증', 'label': '입술 · 얼굴이 파래져요', 'severe': True},
    {'code': 'limp', 'group': 'circ', 'group_name': '심혈관 · 신경', 'official': '실신', 'label': '축 처지거나 깨워도 잘 안 깨요', 'severe': True},
    {'code': 'etc', 'group': 'etc', 'group_name': '기타', 'official': '기타', 'label': '기타', 'severe': False},
]


@lru_cache(maxsize=None)
def symptom_list():
    """증상 목록 (symptom_seed.csv · sort 순) → [{'code', 'group', 'group_name', 'official', 'label', 'severe', 'count'}]
    — 나중에 Symptom 테이블 fixture 로 옮길 자리
    - 칸이 비거나 깨진 줄은 건너뜀 · 같은 code 는 처음 것만
    - 안전망: 위험 증상 4개(SYMPTOMS_FALLBACK)는 CSV 가 어떻든 늘 위험 증상으로 들어감"""
    out, seen = [], set()
    for r in read_csv_rows(SYMPTOM_CSV):
        get = lambda k: (r.get(k) or '').strip()
        code, label = get('code'), get('label')
        if not code or not label or code in seen:
            continue
        try:
            sort = int(get('sort') or 0)
        except ValueError:
            sort = 0
        seen.add(code)
        out.append({'code': code, 'group': get('group') or 'etc', 'group_name': get('group_name') or '기타',
                    'official': get('official') or label, 'label': label,
                    'severe': get('severe').lower() in ('1', 'true', 'y', 'yes'), 'sort': sort})
    by_code = {x['code']: x for x in out}
    for i, fb in enumerate(f for f in SYMPTOMS_FALLBACK if f['severe']):
        if fb['code'] in by_code:                     # 있으면 위험 · 계통을 고정
            by_code[fb['code']].update(severe=True, group=fb['group'], group_name=fb['group_name'])
        else:                                         # 빠졌으면 채워 넣음
            logger.warning('증상 CSV 에 위험 증상이 빠져 기본값으로 채워요: %s', fb['code'])
            out.append(dict(fb, sort=i - 100))
    if not any(x['code'] == 'etc' for x in out):
        out.append(dict(SYMPTOMS_FALLBACK[-1], sort=999))
    for x in out:
        x['count'] = x['group'] in COUNT_GROUPS       # ② 계통 수에 세는지 (서버 · JS 같은 값)
    return sorted(out, key=lambda x: x['sort'])


def group_label(names):
    """계통 이름 목록 → '피부 · 점막 + 소화기 증상이 함께 있어요' (JS 와 같은 모양)"""
    return ' + '.join(names) + ' 증상이 함께 있어요'


def emergency_names(codes):
    """고른 증상 코드 → 119 안내에 보여 줄 이유 목록 (① 위험 증상 + ② 2계통 이상)"""
    codes = set(codes)
    picked = [s for s in symptom_list() if s['code'] in codes]
    names = [s['label'] for s in picked if s['severe']]
    groups = list(dict.fromkeys(s['group_name'] for s in picked if s['count']))
    if len(groups) >= 2:
        names.append(group_label(groups))
    return names


EXAMPLE_PAST_FOODS = ['땅콩', '밀']             # 전에 반응 기록에 적은 재료 (reaction.food_name 자리)
REACTION_PHOTO_MB = 10
REACTION_PHOTO_TYPES = ('image/jpeg', 'image/png', 'image/heic', 'image/heif')
FOOD_MAX = 50                                   # reaction.food_name CharField(50) 과 같게
MEMO_MAX = 200
QUICK_TIMES = [('0', '방금'), ('30', '30분 전'), ('60', '1시간 전')]


def parse_local_dt(text):
    """<input type=datetime-local> 값 → datetime (없거나 틀리면 None)"""
    from datetime import datetime
    try:
        return datetime.strptime(text.strip(), '%Y-%m-%dT%H:%M')
    except ValueError:
        return None


def check_reaction(post, files, now):
    """POST 로 온 반응 기록 검사 → (정리한 값, 안내 문구 목록)"""
    codes = {s['code'] for s in symptom_list()}
    picks = [p.strip() for p in post.getlist('pick') if p.strip()]
    food = post.get('food', '').strip()
    foods = ([food] if food else []) + [p for p in picks if p != food]
    data = {
        'food': food,
        'picks': picks,
        'foods': foods,
        'is_new': post.get('is_new') == '1',
        'ate_at': post.get('ate_at', ''),
        'occurred_at': post.get('occurred_at', ''),
        'symptoms': [s for s in post.getlist('symptom') if s in codes],
        'memo': post.get('memo', '').strip(),
    }
    errors = []
    if not foods:
        errors.append('먹은 음식을 적거나 골라 주세요')
    if len(food) > FOOD_MAX:
        errors.append(f'먹은 음식은 {FOOD_MAX}자까지 적어 주세요')
    ate, occurred = parse_local_dt(data['ate_at']), parse_local_dt(data['occurred_at'])
    if not occurred:
        errors.append('반응이 나타난 시각을 넣어 주세요')
    elif occurred > now:
        errors.append('반응 시각이 지금보다 뒤예요')
    if ate and ate > now:
        errors.append('먹은 시각이 지금보다 뒤예요')
    if ate and occurred and ate > occurred:
        errors.append('먹은 시각이 반응 시각보다 뒤예요')
    if not data['symptoms']:
        errors.append('증상을 하나 이상 골라 주세요')
    if len(data['memo']) > MEMO_MAX:
        errors.append(f'메모는 {MEMO_MAX}자까지 적어 주세요')
    photo = files.get('photo')
    if photo:
        if photo.content_type not in REACTION_PHOTO_TYPES:
            errors.append('사진은 JPG · PNG · HEIC 만 올릴 수 있어요')
        if photo.size > REACTION_PHOTO_MB * 1024 * 1024:
            errors.append(f'사진은 {REACTION_PHOTO_MB}MB 까지 올릴 수 있어요')
    return data, errors


def symptom_groups(chosen):
    """위험 증상이 아닌 증상을 계통별로 묶음 → [{'name': '피부 · 점막', 'count': True, 'items': [...]}]"""
    groups = {}
    for sym in symptom_list():
        if not sym['severe']:
            g = groups.setdefault(sym['group'], {'name': sym['group_name'], 'count': sym['group'] in COUNT_GROUPS, 'items': []})
            g['items'].append(dict(sym, on=sym['code'] in chosen))
    return [groups[g] for g in GROUP_ORDER if g in groups] + [v for k, v in groups.items() if k not in GROUP_ORDER]


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 (가족이 기록하게 할지는 팀 회의 · 지금은 부모만)
#   2) 저장 POST: check_reaction 그대로 검사 → 119 규칙(emergency_names)도 그대로
#      r = Reaction.objects.create(child=child, created_by=me, food_name=…, is_new_food=…,
#                                  ate_at=…, occurred_at=…, memo=…, photo=EXIF 지운 사본,
#                                  allergen=이름으로 찾은 Allergen 또는 None)
#      r.symptoms.set(Symptom.objects.filter(code__in=고른 코드))
#   3) 전에 적은 재료 칩 (EXAMPLE_PAST_FOODS 자리):
#      Reaction.objects.filter(child=child).values_list('food_name', flat=True).distinct()[:8]
#   4) symptom_list 는 CSV 그대로 써도 되고, Symptom 표를 만든 뒤엔 Symptom.objects.order_by('sort_order') 로
def reaction_new(request):
    from datetime import datetime, timedelta
    from django.utils import timezone
    now = timezone.localtime().replace(tzinfo=None, second=0, microsecond=0)   # 서버 시간대(Asia/Seoul) 기준 · datetime-local 값과 비교
    fmt = '%Y-%m-%dT%H:%M'
    data = {'food': '', 'picks': [], 'is_new': False, 'symptoms': [], 'memo': '',
            'ate_at': (now - timedelta(minutes=30)).strftime(fmt), 'occurred_at': now.strftime(fmt)}
    errors, show_em = [], []

    if request.method == 'POST':
        data, errors = check_reaction(request.POST, request.FILES, now)
        chosen_em = emergency_names(data['symptoms'])
        # JS 없이 응급 증상을 골라 저장한 경우 → 저장보다 먼저 119 안내 (JS 가 이미 보여 줬으면 seen_em=1)
        if chosen_em and request.POST.get('seen_em') != '1':
            show_em = chosen_em
        elif not errors:
            # (모델 연결 후) Reaction 저장 + reaction.symptoms.set(고른 Symptom) · 사진은 EXIF 지운 사본만 우리 서버에 (부모만)
            excluded = {f['name'] for f in excluded_now(request)}
            request.session['allergy_saved'] = {
                'kind': 'reaction',
                'day': datetime.strptime(data['occurred_at'], fmt).strftime('%m.%d'),
                'food': ', '.join(data['foods']),
                'ask': [f for f in data['foods'] if f not in excluded],   # 아직 쉬는 재료가 아닌 것만 물어봄
            }
            url = redirect('allergy:home')['Location']
            return redirect(url + ('#add-ask' if request.session['allergy_saved']['ask'] else ''))

    excluded_names = [f['name'] for f in excluded_now(request)]
    chips = list(dict.fromkeys(EXAMPLE_PAST_FOODS + excluded_names))
    context = {
        'form': data,
        'errors': errors,
        'food_chips': [{'name': n, 'on': n in data['picks']} for n in chips],
        'symptoms_em': [dict(sym, on=sym['code'] in data['symptoms']) for sym in symptom_list() if sym['severe']],
        'symptom_groups': symptom_groups(data['symptoms']),
        'show_em': show_em,
        'quick_times': QUICK_TIMES,
        'now': now.strftime(fmt),
        'food_max': FOOD_MAX,
        'memo_max': MEMO_MAX,
        'photo_mb': REACTION_PHOTO_MB,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/reaction_new.html', context)


# ─────────────────────────────────────────────
# B06 진료 갈 때 보여주기  (주소: /allergy/clinic/)
# - 검사 결과 · 쉬는 재료 · 반응 기록(사진 · 메모)을 한 장으로 모아 보여 줌 → 브라우저 인쇄 / PDF 저장
# - 새 테이블 없음: 이미 있는 기록을 모아서 보여 주기만 함 (보는 사람: 부모만 · 외부 공유 링크 없음)
# - 기간(?period=3|6|all)은 서버에서 거름, 넣을 항목 칩은 CSS(:has)로 숨김 → 인쇄에도 그대로 반영
# - '물어볼 것' 칸은 저장하지 않음 (인쇄에만 나옴)
# - 기록만 나열하고 "피하세요" 같은 지침은 쓰지 않음
# (모델 연결 후: AllergyTest · Reaction(+symptoms) · ExcludedFood 를 child 로 조회, 권한은 부모만)
# ─────────────────────────────────────────────
EXAMPLE_CHILD = {'name': '하루', 'birth': date(2026, 9, 16)}   # 아이 정보 (children 앱 · 이소윤 담당 자리)

# 예시 반응 기록 (reaction 표 자리) · photo: static 안 예시 그림 경로 (실제 아기 사진 아님, 'AI 생성 · 예시' 표시)
#   그림 파일이 아직 없으면 화면에 '예시 사진' 빈 칸이 대신 나옴
#   allergen: 묶을 재료 이름 (reaction.allergen 자리, 예) '땅콩버터 빵' → '땅콩') · 없으면 food 로 묶음
#   is_new: 처음 먹어 본 음식인지 · by: 기록한 사람 (reaction.created_by 자리, 예) '엄마')
EXAMPLE_REACTIONS = [
    {'ate_at': '2026-12-18T10:50', 'occurred_at': '2026-12-18T11:20', 'food': '땅콩버터 빵', 'allergen': '땅콩',
     'symptoms': ['rash', 'swell', 'vomit'], 'memo': '처음 먹어 봄. 30분쯤 뒤 입 주변이 빨개지고 한 번 토함',
     'photo': 'allergy/examples/reaction_rash_1.webp', 'is_new': True, 'by': '엄마'},
    {'ate_at': '2026-12-13T17:50', 'occurred_at': '2026-12-13T18:05', 'food': '땅콩', 'allergen': '땅콩',
     'symptoms': ['rash'], 'memo': '소량, 1시간 안에 가라앉음',
     'photo': 'allergy/examples/reaction_rash_2.webp', 'is_new': False, 'by': '아빠'},
    {'ate_at': '2026-12-02T08:40', 'occurred_at': '2026-12-02T09:40', 'food': '밀가루 죽', 'allergen': '밀',
     'symptoms': ['cough'], 'memo': '', 'photo': '', 'is_new': True, 'by': '엄마'},
    {'ate_at': '2026-11-28T11:50', 'occurred_at': '2026-11-28T12:10', 'food': '달걀죽', 'allergen': '달걀',
     'symptoms': ['hives'], 'memo': '배와 팔에 두드러기 몇 개', 'photo': '', 'is_new': True, 'by': '엄마'},
]
CLINIC_PERIODS = [('3', '3개월'), ('6', '6개월'), ('all', '전체')]
CLINIC_PERIOD_DEFAULT = '6'
CLINIC_REACTION_MAX = 10              # 반응 기록은 최근 10개까지 (넘으면 '외 N건')
CLINIC_PARTS = [('test', '검사 결과'), ('excluded', '쉬는 재료'), ('reaction', '반응 기록'),
                ('photo', '반응 사진'), ('memo', '메모')]


def months_before(day, months):
    """day 에서 months 달 전 날짜 (달 끝이 짧으면 그 달 마지막 날)"""
    import calendar
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    m += 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def after_text(ate, occurred):
    """먹은 시각 → 반응 시각 사이를 '30분 뒤' · '1시간 10분 뒤' 처럼"""
    if not ate or not occurred:
        return '—'
    minutes = int((occurred - ate).total_seconds() // 60)
    h, m = divmod(minutes, 60)
    return (f'{h}시간 ' if h else '') + (f'{m}분 ' if m or not h else '') + '뒤'


# ✍ 모델 연결 후 (몸통만 바꾸면 B06 · 반응 기록 목록이 그대로 씀)
#   qs = Reaction.objects.filter(child=child, deleted_at=None).prefetch_related('symptoms').order_by('-occurred_at')
#   since 가 있으면 qs.filter(occurred_at__date__gte=since)
#   줄마다 같은 키로: occurred · food · memo · allergen(묶을 이름 = r.allergen.name_ko 또는 food_name) · symptoms(label 목록)
#                    emergency(emergency_names(코드 목록)) · after · photo · is_new · by(created_by 이름)
#   ※ 함수에 child 를 넘겨야 하니 reaction_rows(child, since=None) 로 바꾸기
def reaction_rows(since=None):
    """예시 반응 기록 → 화면용 줄 목록 (최근 순) · B06 진료 요약과 반응 기록 목록이 같이 씀
    since: 이 날짜부터만 (None 이면 전체)"""
    from django.contrib.staticfiles import finders
    names = {sym['code']: sym['label'] for sym in symptom_list()}
    rows = []
    for r in EXAMPLE_REACTIONS:
        occurred, ate = parse_local_dt(r['occurred_at']), parse_local_dt(r['ate_at'])
        if since and occurred.date() < since:
            continue
        photo_ok = bool(r['photo']) and finders.find(r['photo']) is not None   # 예시 그림 파일이 실제로 있는지
        rows.append({
            'occurred': occurred, 'food': r['food'], 'memo': r['memo'],
            'allergen': r.get('allergen') or r['food'],       # 칩으로 묶을 이름 (예) '땅콩')
            'symptoms': [names[c] for c in r['symptoms'] if c in names],
            'emergency': bool(emergency_names(r['symptoms'])),   # B05 와 같은 119 규칙
            'after': after_text(ate, occurred),
            'has_photo': bool(r['photo']), 'photo': r['photo'] if photo_ok else '',
            'is_new': r.get('is_new', False), 'by': r.get('by', ''),
        })
    rows.sort(key=lambda x: x['occurred'], reverse=True)
    return rows


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 · child = get_child(request) → EXAMPLE_CHILD 자리 (이름 · 생일)
#   2) 검사: 기간 안 가장 최근 AllergyTest 1건 + 그 결과 줄 (EXAMPLE_RESULT 자리)
#   3) 쉬는 재료: excluded_now(request) 그대로 · 반응: reaction_rows(child, since) 그대로
#   4) 기간 · 넣을 항목 · 인쇄는 그대로 (저장하는 것 없음)
def clinic_summary(request):
    from django.utils import timezone
    today = timezone.localdate()

    period = request.GET.get('period', CLINIC_PERIOD_DEFAULT)
    if period not in dict(CLINIC_PERIODS):
        period = CLINIC_PERIOD_DEFAULT
    since = None if period == 'all' else months_before(today, int(period))
    # 넣을 항목: 처음 열면 모두 켜짐, 기간 칩으로 다시 불러오면 고른 값 유지
    parts = set(request.GET.getlist('inc')) if 'period' in request.GET else set(dict(CLINIC_PARTS))

    # 검사 결과 (가장 최근 1건 · 기간 안일 때만)
    test = None
    if since is None or EXAMPLE_RESULT['day'] >= since:
        items = EXAMPLE_RESULT['items']
        test = {'day': EXAMPLE_RESULT['day'], 'kind': EXAMPLE_RESULT['kind'], 'items': items,
                'positive': sum(1 for it in items if it['klass'] >= POSITIVE_FROM)}

    # 쉬는 재료 (기간과 상관없이 지금 쉬고 있는 것 모두)
    excluded = excluded_now(request)

    # 반응 기록 (기간 안 · 최근 순 · 10개까지)
    rows = reaction_rows(since)

    context = {
        'child': dict(EXAMPLE_CHILD, days=(today - EXAMPLE_CHILD['birth']).days),
        'today': today, 'since': since,
        'periods': CLINIC_PERIODS, 'period': period,
        'parts': [{'code': c, 'name': n, 'on': c in parts} for c, n in CLINIC_PARTS],
        'test': test, 'positive_from': POSITIVE_FROM,
        'excluded': excluded,
        'reactions': rows[:CLINIC_REACTION_MAX],
        'reaction_more': max(0, len(rows) - CLINIC_REACTION_MAX),
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/clinic_summary.html', context, show_sidebar=False)


# ─────────────────────────────────────────────
# 검사 기록 목록  (주소: /allergy/tests/ · B01 '최근 검사 · 자세히 ›' 에서 옴)
# ① 재료별 비교표: 최근 검사 3건까지 나란히, Class 가 올라간 칸은 ▲ (판단이 아니라 표시만)
# ② 검사 카드: 날짜 · 종류 · 재료 수 · 양성 수 · 올린 방법 → 누르면 그 자리에서 펼쳐 재료 · 수치 · Class 표
# ③ 오른쪽 위 '+ 결과지 올리기'(B02) · 아래 '진료 갈 때 보여주기'(B06) 링크 · 참고용 문구 · 119 띠
# - B03 은 '저장 전 확인' 화면이라 여기서 가지 않음 (저장된 검사는 펼쳐서 봄)
# (모델 연결 후: AllergyTest(child, deleted_at=None) 최근 순 + AllergyResult, 권한은 부모만)
# ─────────────────────────────────────────────
TEST_SOURCES = {'photo': '사진으로 올림', 'manual': '직접 입력'}   # AllergyTest.source 자리
COMPARE_MAX = 3                                                  # 비교표에 나란히 둘 검사 수

# 예시 검사 2건 (11.20 은 B03 예시와 같은 결과 · 10.30 은 직접 입력)
#   value: 수치(kU/L) 글자 그대로 → Class 는 value_to_class 로 계산 (B03 · B04 와 같은 규칙)
EXAMPLE_TESTS = [
    {'id': EXAMPLE_RESULT_ID, 'day': EXAMPLE_RESULT['day'], 'kind': EXAMPLE_RESULT['kind'], 'source': 'photo',
     'items': [{'name': it['name'], 'value': it['value']} for it in EXAMPLE_RESULT['items']]},
    {'id': uuid.uuid5(uuid.NAMESPACE_URL, 'haruana-example-allergy-result/2026-10-30'),
     'day': date(2026, 10, 30), 'kind': '혈액 검사', 'source': 'manual',
     'items': [{'name': '달걀흰자', 'value': '2.10'}, {'name': '우유', 'value': '0.52'},
               {'name': '대두', 'value': '0.45'}, {'name': '땅콩', 'value': '0.18'}]},
]


# ✍ 모델 연결 후 (EXAMPLE_TESTS 자리)
#   tests = AllergyTest.objects.filter(child=child, deleted_at=None, status='done').order_by('-test_date')
#           .prefetch_related('results')
#   카드마다 같은 키로: id(public_id) · day(test_date) · kind(get_kind_display) · source(사진으로 올림 / 직접 입력)
#                       items(item_name · value · klass) · positive(klass ≥ POSITIVE_FROM 수)
#   compare_table 은 그대로 (카드 목록만 받으면 됨) · test_cards(child) 로 child 를 넘기기
def test_cards():
    """예시 검사 → 카드 목록 (최근 순, 줄마다 Class · 양성 표시)"""
    cards = []
    for t in sorted(EXAMPLE_TESTS, key=lambda x: x['day'], reverse=True):
        items = [{'name': it['name'], 'value': it['value'], 'klass': value_to_class(float(it['value']))}
                 for it in t['items']]
        cards.append({
            'id': t['id'], 'day': t['day'], 'kind': t['kind'],
            'source': TEST_SOURCES.get(t['source'], ''),
            'items': items,
            'positive': sum(1 for it in items if it['klass'] >= POSITIVE_FROM),
        })
    return cards


def compare_table(cards):
    """최근 검사 COMPARE_MAX 건 → 비교표 (열: 오래된 검사 → 최근 검사)
    줄마다 cells = [{'klass': 3 또는 None, 'up': 앞 검사보다 올랐는지}, ...]"""
    cols = list(reversed(cards[:COMPARE_MAX]))       # 왼쪽이 오래된 검사
    order = []                                       # 재료 순서: 최근 검사 순서 먼저, 나머지는 뒤에
    for card in reversed(cols):
        for it in card['items']:
            if it['name'] not in order:
                order.append(it['name'])
    rows = []
    for name in order:
        cells, before = [], None
        for card in cols:
            klass = next((it['klass'] for it in card['items'] if it['name'] == name), None)
            cells.append({'klass': klass, 'up': klass is not None and before is not None and klass > before})
            if klass is not None:
                before = klass
        rows.append({'name': name, 'cells': cells})
    return cols, rows


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만
#   2) 지우기 POST (지금 '추후 연결'): test.deleted_at = timezone.now() → 휴지통 30일 뒤 완전 삭제 (관리 명령 · album purge_trash 처럼 · 12/22 앨범과 같게 30일)
#      쉬는 재료는 지우지 않음 (source_test 만 SET_NULL 로 비고 이름 · 이유는 남음)
def test_list(request):
    cards = test_cards()
    cols, rows = compare_table(cards)
    context = {
        'tests': cards,
        'compare_cols': cols if len(cols) >= 2 else [],   # 검사가 2건 이상일 때만 비교표
        'compare_rows': rows,
        'positive_from': POSITIVE_FROM,
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/test_list.html', context)


# ─────────────────────────────────────────────
# 반응 기록 목록  (주소: /allergy/reactions/ · B01 '반응 기록 · 전체 ›' 에서 옴)
# ① 재료 칩 (전체 · 재료마다 횟수, 2번 이상은 빨간 숫자) → ?food=땅콩 으로 서버에서 거름
# ② 반응 카드 (최근 순): 날짜 · 음식 · 증상 · 먹고 나서 · 사진 → 누르면 그 자리에서 메모 · 큰 사진 · 지우기
# ③ 오른쪽 위 '+ 반응 기록하기'(B05) · 아래 '진료 갈 때 보여주기'(B06) 링크 · 참고용 문구 · 119 띠
# - 응급 표시는 B05 와 같은 규칙 (AI 판단 아님) · 지우기는 모델 연결 후 휴지통(30일)
# (모델 연결 후: Reaction(child, deleted_at=None) 최근 순 + symptoms, 권한은 부모만)
# ─────────────────────────────────────────────
REPEAT_FROM = 2          # 같은 재료 반응이 2번 이상이면 칩 숫자를 빨갛게 (표시만)


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 · rows = reaction_rows(child)
#   2) 재료 칩 · ?food= 거르기는 그대로 (rows 의 allergen 이름으로 셈)
#   3) 지우기 POST (지금 '추후 연결'): reaction.deleted_at = timezone.now() (휴지통 30일) · 쉬는 재료는 남음
def reaction_list(request):
    rows = reaction_rows()
    counts = Counter(r['allergen'] for r in rows)              # 예) {'땅콩': 2, '밀': 1, '달걀': 1}
    food = request.GET.get('food', '')
    if food not in counts:
        food = ''                                              # 없는 재료 이름이면 '전체'
    chips = [{'name': n, 'count': c, 'repeat': c >= REPEAT_FROM}
             for n, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
    context = {
        'chips': chips, 'food': food, 'total': len(rows),
        'reactions': [r for r in rows if not food or r['allergen'] == food],
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/reaction_list.html', context)


# ─────────────────────────────────────────────
# 쉬는 재료 고치기  (주소: /allergy/excluded/ · B01 '쉬는 재료 · 고치기 ›' 에서 옴)
# ① 지금 쉬는 재료: 카드를 누르면 펼쳐서 이유 · 시작한 날 · 메모 고치기 (이름은 못 바꿈 → 지우고 다시 추가)
#    · 다시 먹기 시작 → end 에 오늘 날짜, 아래 '지난 쉬는 재료'로 옮김
#    · 잘못 넣었어요 · 지우기 → 기록 없이 지움
# ② 지난 쉬는 재료: 쉰 기간(예) 10.30 ~ 12.10 · 41일) · '다시 쉬기' → 같은 재료를 오늘부터 새 기간으로 추가
# - 다시 먹일 시기는 판단하지 않음 ('전문의와 상담' 안내만) · 고치는 건 부모만, 가족에게는 이름만
# (모델 연결 후: ExcludedFood.objects.filter(child=…) · end_date · 지우기는 delete())
# ─────────────────────────────────────────────
EXCLUDED_ACTIONS = ('save', 'end', 'delete', 'again')   # 버튼 name="action" 값


def check_excluded_edit(post, today):
    """고치기 폼 검사 → (정리한 값, 안내 문구 목록)"""
    data = {'reason': post.get('reason', ''), 'memo': post.get('memo', '').strip(), 'start': None}
    errors = []
    if data['reason'] not in dict(REASONS):
        errors.append('쉬는 이유를 골라 주세요.')
    try:
        data['start'] = date.fromisoformat(post.get('start', ''))
        if data['start'] > today:
            errors.append('시작한 날은 오늘보다 뒤일 수 없어요.')
    except ValueError:
        errors.append('시작한 날을 날짜로 넣어 주세요.')
    if len(data['memo']) > EXCLUDED_MEMO_MAX:
        errors.append(f'메모는 {EXCLUDED_MEMO_MAX}자까지 쓸 수 있어요.')
    return data, errors


# ✍ 직접 쓸 부분 (모델 연결 후)
#   1) 부모만 (가족은 이 화면에 못 들어옴)
#   2) items = ExcludedFood.objects.filter(child=child) · target = 그중 public_id == POST 'id'
#   3) 버튼별 (check_excluded_edit · 메시지는 그대로)
#      save   → target.reason · target.memo · target.start_date 바꾸고 save()
#      end    → target.end_date = 오늘 → save()   (지난 쉬는 재료로)
#      delete → target.delete()                   (잘못 넣은 것 · 기록 없이)
#      again  → 같은 이름이 쉬는 중이 아니면 ExcludedFood.objects.create(... start_date=오늘, end_date=None)
#   4) 아래 now / past 나누기 · 날짜 계산은 그대로 (f['start'] → f.start_date 처럼 칸 이름만 맞춤)
def excluded_edit(request):
    from django.utils import timezone
    today = timezone.localdate()
    items = excluded_all(request)
    open_id, errors, form = None, [], None

    if request.method == 'POST':
        action = request.POST.get('action')
        target = next((f for f in items if f['id'] == request.POST.get('id')), None)
        if target is None or action not in EXCLUDED_ACTIONS:
            return redirect('allergy:excluded')               # 없는 재료 · 틀린 버튼 → 그냥 다시 보여 줌
        msg = ''
        if action == 'save':
            form, errors = check_excluded_edit(request.POST, today)
            if errors:
                open_id = target['id']                         # 틀린 카드는 펼친 채로 안내
            else:
                target.update(reason=form['reason'], memo=form['memo'], start=form['start'])
                msg = f"{target['name']}: 고친 내용을 저장했어요."
        elif action == 'end' and not target['end']:
            target['end'] = max(today, target['start'])
            msg = f"{target['name']}: 다시 먹기 시작한 날({target['end']:%m.%d})을 남겼어요."
        elif action == 'delete':
            items.remove(target)
            msg = f"{target['name']}: 지웠어요."
        elif action == 'again' and target['end']:
            if any(name_key(f['name']) == name_key(target['name']) and not f['end'] for f in items):
                msg = f"{target['name']}: 이미 쉬는 중이에요."
            else:
                items.append(dict(target, id=str(uuid.uuid4()), memo='', start=today, end=None,
                                  source=f"다시 쉬기 (전에 {target['start']:%Y.%m.%d} ~ {target['end']:%m.%d})"))
                msg = f"{target['name']}: 오늘부터 다시 쉬어요."
        if not errors:
            excluded_save(request, items)
            request.session['allergy_excluded_msg'] = msg
            return redirect('allergy:excluded')

    reason_names = dict(REASONS)
    now, past = [], []
    for f in items:
        row = dict(f, reason_name=reason_names.get(f['reason'], '기타'))
        if f['end']:
            row['days'] = (f['end'] - f['start']).days        # 쉬었던 날 수 (예) 41)
            past.append(row)
        else:
            row['days'] = (today - f['start']).days           # 오늘까지 (0 이면 '오늘부터')
            if f['id'] == open_id:
                row.update(open=True, errors=errors, form=form)
            now.append(row)
    now.sort(key=lambda x: x['start'])
    past.sort(key=lambda x: x['end'], reverse=True)
    resting = {name_key(f['name']) for f in now}
    for row in past:
        row['resting'] = name_key(row['name']) in resting    # 이미 다시 쉬는 중이면 '다시 쉬기' 대신 '지금 쉬는 중'

    context = {
        'now': now, 'past': past,
        'reasons': REASONS, 'today': today,
        'memo_max': EXCLUDED_MEMO_MAX,
        'message': request.session.pop('allergy_excluded_msg', ''),
        'emergency_signs': EMERGENCY_SIGNS,
    }
    return render_page(request, 'allergy/excluded_edit.html', context)
