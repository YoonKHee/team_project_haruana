"""알레르기 화면 공통: 로그인 회원 · 고른 아이 · 부모 확인 (12/28 DB 연결 ①)

- 회원: 이소윤 님 member 앱 로그인 → request.session['session_id'] = Member UUID (request.user 안 씀)
- 아이: 홈 · 오른쪽 프로필과 같은 아이 (child.utils.get_selected_child · 세션 selected_child_id)
- 부모: 아이를 등록한 회원 (Child.member) — 12/28 결정 · 다른 부모 · 가족은 나중에 family 승인 + perm_allergy_view 로
- 결과지 · 수치 · 반응 기록은 부모만 (가족에게는 쉬는 재료 '이름'만 · 따로 화면)
"""
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse

DEV_EMAIL = 'demo@example.com'
DEV_FAMILY_EMAIL = 'demo-family@example.com'      # 혼자 판 시연 계정 (12/29 · dev_login · DEBUG 일 때만)


def team_url(name, fallback='allergy:dev_login'):
    """팀 주소(이소윤 님 로그인 · 아이 등록)가 있으면 그 주소 · 혼자 판처럼 없으면 시연 계정 들어가기 (12/29)
    팀 저장소에 합치면 member · child 주소가 있으니 저절로 팀 화면으로 감"""
    try:
        return reverse(name)
    except NoReverseMatch:
        return reverse(fallback)


def login_url():
    return team_url('member:login')


def child_register_url():
    return team_url('child:child_register')


def current_member(request):
    """로그인한 회원 (없거나 탈퇴 · 세션 값 모양이 틀리면 None)"""
    from member.models import Member
    member_id = request.session.get('session_id')
    if not member_id:
        return None
    try:
        return Member.objects.filter(member_id=member_id, is_active=True).first()
    except (ValueError, ValidationError):
        return None


def get_child(request, me):
    """고른 아이 (내 아이 중 · 없으면 None) · ?child_id= 가 내 아이가 아니면 404"""
    from child.utils import get_selected_child
    _, child = get_selected_child(request, me.member_id)
    return child


def is_parent(me, child):
    """부모 = 아이를 등록한 회원"""
    return me is not None and child is not None and child.member_id == me.member_id


def parent_only(request):
    """화면 맨 앞에서 부름 → (me, child, None) 또는 (None, None, 돌려보낼 응답)
    - 로그인 안 함 → 로그인 화면
    - 아이 없음 → 아이 등록 화면 (알레르기 기록은 아이별)
    - 부모가 아님 → 403 (지금은 내 아이만 고를 수 있어서 생기지 않지만, 가족 연결 뒤를 위해 남김)"""
    me = current_member(request)
    if me is None:
        return None, None, redirect(login_url())
    child = get_child(request, me)          # ?child_id= 가 내 아이가 아니면 404
    if child is None:
        return me, None, redirect(child_register_url())
    if not is_parent(me, child):
        raise PermissionDenied
    return me, child, None


def request_child(request):
    """이미 parent_only 를 지난 화면 안에서 쓰는 도우미용 (쉬는 재료 함수 등) · 없으면 None"""
    me = current_member(request)
    if me is None:
        return None, None
    child = get_child(request, me)
    return (me, child) if is_parent(me, child) else (me, None)


def dev_login(request):
    """혼자 판 전용 (12/29 · 팀 저장소에 합칠 때 이 함수와 urls.py 의 dev-login 줄을 지우기)
    로그인 화면이 없는 혼자 판에서 알레르기 DB 화면을 보려고 시연 계정으로 들어감 · DEBUG 가 아니면 404
    처음이면 시연 회원 + 아이 '예시' 를 만듦 → 예시 기록은 python manage.py allergy_demo --email demo@example.com"""
    if not settings.DEBUG:
        raise Http404
    from datetime import date
    from child.models import Child
    from member.models import Member
    if request.GET.get('who') == 'family':                     # ?who=family → 시연 가족(할머니) · 아이 없음 (가족 초대 확인용)
        me, _ = Member.objects.get_or_create(email=DEV_FAMILY_EMAIL, defaults={
            'password': '!', 'nickname': '시연할머니', 'signup_type': 'family'})
    else:
        me, _ = Member.objects.get_or_create(email=DEV_EMAIL, defaults={
            'password': '!', 'nickname': '시연엄마', 'signup_type': 'mother'})     # '!' = 비밀번호로는 못 들어감
    if request.GET.get('who') != 'family' and not Child.objects.filter(member=me).exists():
        Child.objects.create(member=me, name='예시', birth_date=date(2025, 5, 1), gender='female')
    request.session['session_id'] = str(me.member_id)
    from django.utils.http import url_has_allowed_host_and_scheme
    nxt = request.GET.get('next', '')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):   # 우리 사이트 주소만 (앨범 등)
        return redirect(nxt)
    return redirect('allergy:home')
