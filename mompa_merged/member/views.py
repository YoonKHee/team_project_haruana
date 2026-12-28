from django.shortcuts import render,redirect
from django.conf import settings
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.views.decorators.http import require_http_methods
from django.core.mail import send_mail
from django.http import JsonResponse
from django.utils import timezone
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
import string
import secrets
import time

from child.models import Child
from .models import Member

from . import invitations

RELATIONS = ('엄마', '아빠', '외할머니', '외할아버지', '친할머니', '친할아버지',
                '이모', '고모', '삼촌', '외삼촌', '직접 입력')

def signup_page(request, context=None):
    return render(request, 'signup.html', {
        'signup_types': Member.SIGNUP_TYPES, 'relations': RELATIONS,
        **(context or {}),
    })

@require_http_methods(['POST'])
def invite_check(request):
    # 아이 정보는 응답에 포함하지 않습니다.
    code = request.POST.get('invite_code', '').strip()
    if not invitations.is_connected():
        return JsonResponse({'valid': False, 'message': '가족 초대 기능이 아직 연결되지 않았습니다.'})
    valid = bool(code and invitations.is_valid(code))
    return JsonResponse({
        'valid': valid,
        'message': '확인되었습니다. 승인 후 아이 정보를 볼 수 있습니다.' if valid else '사용할 수 없는 초대코드입니다.',
    })


# 1. 로그인
def login(request):
    # 기존 로그인 상태 확인
    member_id = request.session.get('session_id')
    if member_id:
        # 실제 회원이 존재하면 로그인 상태 유지
        if Member.objects.filter(member_id=member_id, is_active=True).exists():
            return redirect('home:Member_id', member_id=member_id)

        # 삭제 또는 비활성화된 회원이면 세션 초기화
        request.session.flush()
    if request.method == 'GET':
        return render(request, 'login.html')
    elif request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')
        member = Member.objects.filter(email=email,is_active=True).first()

        if member and check_password(password, member.password):
            request.session.clear()
            request.session['session_id']=str(member.member_id)
            request.session['session_nickname']=member.nickname
            # 로그인 상태 30일 유지
            request.session.set_expiry(60 * 60 * 24 * 30)
            temp=1
        else:
            temp=0
        context={'temp':temp}
        return render(request,'login.html',context)

# 2. 로그아웃
def logout(request):
    request.session.clear()
    context={'temp':2}
    return render(request,'login.html',context)


# 마이페이지에서 로그인 회원과 본인이 등록한 아이만 조회
@require_http_methods(['GET', 'HEAD'])
def mypage(request):
    member_id = request.session.get('session_id')
    if not member_id:
        return redirect('member:login')

    try:
        member = Member.objects.filter(member_id=member_id, is_active=True).values('nickname', 'email').first()
    except ValidationError:
        member = None

    if not member:
        request.session.flush()
        return redirect('member:login')

    # 아이 선택 세션을 변경하지 않고 프로필 관리에 필요한 정보만 조회
    children = Child.objects.filter(member_id=member_id).order_by('created_at', 'child_id').values('child_id', 'name')
    return render(request, 'member/mypage.html', {'member': member, 'children': children})


# 재인증과 수정 화면은 세션의 활성 회원만 사용
def _profile_member(request):
    member_id = request.session.get('session_id')
    if not member_id:
        return None
    try:
        member = Member.objects.filter(pk=member_id, is_active=True).first()
    except ValidationError:
        member = None
    if not member:
        request.session.flush()
    return member


# 현재 비밀번호 확인 후 5분 동안만 회원정보 수정 허용
@sensitive_post_parameters('current_password')
@never_cache
@require_http_methods(['GET', 'POST'])
def password_check(request):
    member = _profile_member(request)
    if not member:
        return redirect('member:login')

    request.session.pop('profile_auth', None)
    error = request.session.pop('profile_auth_notice', '')
    if request.method == 'POST':
        # 비밀번호 비교 전에 회원별 시도 횟수를 올리고 성공하면 초기화
        key = f'profile_failures:{member.pk}'
        cache.add(key, 0, timeout=300)
        try:
            attempts = cache.incr(key)
        except ValueError:
            # 카운터가 요청 도중 만료된 경우
            cache.add(key, 0, timeout=300)
            attempts = cache.incr(key)
        if attempts > 5:
            error = '입력 횟수를 초과했습니다. 5분 후 다시 시도해주세요.'
        elif check_password(request.POST.get('current_password', ''), member.password):
            cache.delete(key)
            request.session.cycle_key()
            request.session['profile_auth'] = {'member_id': str(member.pk), 'expires': time.time() + 300}
            return redirect('member:profile_edit')
        else:
            error = '현재 비밀번호가 일치하지 않습니다.'
    return render(request, 'member/password_check.html', {'error': error})


# DB 세션에서 비밀번호를 변경한 회원의 다른 로그인만 종료
def _end_other_sessions(request, member):
    sessions = Session.objects.filter(expire_date__gt=timezone.now()).exclude(pk=request.session.session_key)
    keys = [item.pk for item in sessions.iterator() if item.get_decoded().get('session_id') == str(member.pk)]
    if keys:
        Session.objects.filter(pk__in=keys).delete()


# 회원정보 수정과 취소 모두 재인증 회원과 만료시간 확인
@sensitive_post_parameters('password', 'password_confirm')
@sensitive_variables('password')
@never_cache
@require_http_methods(['GET', 'POST'])
def profile_edit(request):
    check_only = request.method == 'POST' and request.POST.get('action') == 'check_nickname'
    member = _profile_member(request)
    if not member:
        if check_only:
            return JsonResponse({'message': '로그인이 필요합니다.'}, status=401)
        return redirect('member:login')
    auth = request.session.get('profile_auth', {})
    if auth.get('member_id') != str(member.pk) or time.time() >= auth.get('expires', 0):
        request.session.pop('profile_auth', None)
        notice = '비밀번호 재확인이 필요합니다. 다시 인증해주세요.'
        if check_only:
            return JsonResponse({'message': notice}, status=403)
        request.session['profile_auth_notice'] = notice
        return redirect('member:password_check')

    template = 'member/profile_edit.html'
    context = {'nickname': member.nickname, 'original_nickname': member.nickname,
               'email': member.email, 'relations': RELATIONS}
    if request.method == 'GET':
        return render(request, template, context)
    if request.POST.get('action') == 'cancel':
        request.session.pop('profile_auth', None)
        return redirect('member:mypage')

    nickname = request.POST.get('nickname', '').strip()
    context['nickname'] = nickname
    if check_only:
        auth.pop('checked_nickname', None)
        request.session.modified = True

    def invalid(message):
        if check_only:
            return JsonResponse({'temp': 0, 'message': message})
        return render(request, template, {**context, 'error': message})

    # 이메일과 가입 유형은 수정 대상에서 제외
    if request.POST.get('email', member.email) != member.email or request.POST.get('action') == 'send_code':
        return invalid('이메일은 변경할 수 없습니다.')
    # 중복 확인과 최종 저장 모두 로그인한 본인을 제외하고 다시 검사
    if not nickname:
        return invalid('닉네임을 입력해 주세요.')
    if len(nickname) > 50:
        return invalid('닉네임은 50자 이내로 입력해주세요.')
    if nickname == member.nickname:
        if check_only:
            return JsonResponse({'temp': 1, 'unchanged': True, 'message': '기존 닉네임과 동일합니다.'})
    else:
        if Member.objects.exclude(pk=member.pk).filter(nickname=nickname).exists():
            return invalid('이미 사용 중인 닉네임입니다.')
        if check_only:
            auth['checked_nickname'] = nickname
            return JsonResponse({'temp': 1, 'message': '사용 가능한 닉네임입니다.'})
        if auth.get('checked_nickname') != nickname:
            return invalid('닉네임 중복 확인을 완료해 주세요.')
        context['checked_nickname'] = nickname

    password = request.POST.get('password', '')
    if password != request.POST.get('password_confirm', ''):
        return invalid('새 비밀번호가 일치하지 않습니다.')
    changes = {'nickname': nickname}
    if password:
        try:
            validate_password(password, user=Member(email=member.email, nickname=nickname))
        except ValidationError as error:
            return invalid(' '.join(error.messages))
        changes['password'] = make_password(password)

    # 초대 신청이 거절되면 회원정보 변경도 함께 취소
    code = request.POST.get('invite_code', '').strip()
    try:
        relation = _invite_relation(request, code)
        with transaction.atomic():
            updated = Member.objects.filter(pk=member.pk, is_active=True, password=member.password).update(
                **changes, updated_at=timezone.now())
            if not updated:
                request.session.pop('profile_auth', None)
                return redirect('member:password_check')
            if code:
                invitations.request_access(member, code, relation)
            if password:
                _end_other_sessions(request, member)
    except ValidationError as error:
        return invalid(error.messages[0])
    except invitations.InvalidInvite:
        return invalid('사용할 수 없는 초대코드입니다.')
    except IntegrityError:
        return invalid('회원정보를 저장하지 못했습니다. 중복 정보를 확인해주세요.')

    request.session.pop('profile_auth', None)
    request.session['session_nickname'] = nickname
    if password:
        request.session.cycle_key()
    return redirect('member:mypage')


# 가입과 수정에서 동일한 가족 초대 관계 검증
def _invite_relation(request, invite_code):
    relation = request.POST.get('relation', '')
    custom = request.POST.get('custom_relation', '').strip()
    if invite_code:
        if not invitations.is_connected():
            raise ValidationError('가족 초대 기능이 아직 연결되지 않았습니다.')
        if len(request.POST.getlist('relation')) != 1 or relation not in RELATIONS:
            raise ValidationError('아이와의 관계를 하나 선택해 주세요.')
        if relation == '직접 입력':
            if not custom or len(custom) > 30 or custom == '직접 입력':
                raise ValidationError('관계를 1~30자로 입력해 주세요.')
            relation = custom
        elif custom:
            raise ValidationError('관계를 하나만 입력해 주세요.')
    elif relation or custom:
        raise ValidationError('초대코드를 확인해 주세요.')
    return relation


# 3. 회원가입
@require_http_methods(['GET', 'POST'])
def signup(request):
    # 1. 회원가입 화면 접속
    if request.method=="GET":
        return signup_page(request)
    #2. 회원가입 정보 제출
    elif request.method=="POST":
        nickname = request.POST.get('nickname', '').strip()
        email_id = request.POST.get('email_id', '').strip()
        email_domain = request.POST.get('email_domain', '').strip().lower()
        email = email_id + '@' + email_domain
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')

        # 가족 초대코드
        invite_code = request.POST.get('invite_code', '').strip()

        # 약관 동의 여부
        terms_agreed = request.POST.get('terms_agreed') == '1'
        age_confirmed = request.POST.get('age_confirmed') == '1'
        marketing_agreed = request.POST.get('marketing_agreed') == '1'

        # 3. 필수 입력값 확인
        if not nickname or not email_id or not email_domain or not password or not password_confirm:
            context = {'error': '필수 항목을 모두 입력해주세요.'}
            return signup_page(request, context)

        # 4. 입력값 길이 검사
        if len(nickname) > 50:
            context = {'error': '닉네임은 50자 이내로 입력해주세요.'}
            return signup_page(request, context)

        # 5. 비밀번호 일치 여부 확인
        if password != password_confirm:
            context = {'error': '비밀번호가 일치하지 않습니다.'}
            return signup_page(request, context)

        # 6. 이메일 형식 검사 : Django에서 제공하는 이메일 형식 검사 함수(validate_email)
        try:
            validate_email(email)
        except ValidationError:
            context = {'error': '올바른 이메일 형식을 입력해주세요.'}
            return signup_page(request, context)

        # 이메일 길이 검사
        if len(email) > 254:
            context = {'error': '이메일은 254자 이내로 입력해주세요.'}
            return signup_page(request, context)

        # 8. 비밀번호 보안 조건 검사
        try:
            validate_password(
                password,
                user=Member(email=email, nickname=nickname)
            )
        except ValidationError as e:
            context = {'error': ' '.join(e.messages)}
            return signup_page(request, context)

        # 9. 이메일 중복 확인
        if Member.objects.filter(email=email).exists():
            context = {'error': '이미 가입된 이메일입니다.'}
            return signup_page(request, context)

        # 10. 닉네임 중복 확인
        if Member.objects.filter(nickname=nickname).exists():
            context = {'error': '이미 사용 중인 닉네임입니다.'}
            return signup_page(request, context)

        # 11. 필수 약관 동의 확인
        if not terms_agreed:
            context = {'error': '서비스 이용약관에 동의해주세요.'}
            return signup_page(request, context)

        if not age_confirmed:
            context = {'error': '만 14세 이상 여부를 확인해주세요.'}
            return signup_page(request, context)

        # 가입 유형과 아이별 관계는 독립적으로 검사합니다.
        signup_type = request.POST.get('signup_type')
        if len(request.POST.getlist('signup_type')) != 1 or signup_type not in dict(Member.SIGNUP_TYPES):
            return signup_page(request, {'error': '가입 유형을 하나 선택해 주세요.'})

        try:
            relation = _invite_relation(request, invite_code)
        except ValidationError as error:
            return signup_page(request, {'error': error.messages[0]})

        # 13. 이메일 인증 완료 여부 확인
        if request.session.get('verified_email') != email:
            context = {'error': '이메일 인증을 완료해주세요.'}
            return signup_page(request, context)

        # 14. 비밀번호 해시 처리
        hashed_password = make_password(password)

        # 15. 회원정보 DB 저장
        try:
            # 초대가 만료되면 회원 저장도 함께 취소합니다.
            with transaction.atomic():
                member = Member.objects.create(
                    email=email, password=hashed_password, nickname=nickname, signup_type=signup_type,
                    terms_agreed=terms_agreed, age_confirmed=age_confirmed, marketing_agreed=marketing_agreed)
                if invite_code:
                    invitations.request_access(member, invite_code, relation)
        except invitations.InvalidInvite:
            return signup_page(request, {'error': '사용할 수 없는 초대코드입니다.'})
        except IntegrityError:
            context = {'error': '회원정보 저장에 실패했습니다. 중복 정보를 확인해주세요.'}
            return signup_page(request, context)

        # 16. 회원가입 성공 → 로그인 페이지 이동
        return redirect('member:login')


# 4. 닉네임 실시간 중복 확인
@require_http_methods(['GET'])
def nickname_check(request):

    # 1. 사용자가 입력한 닉네임 가져오기
    nickname = request.GET.get('nickname', '').strip()

    # 2. 빈 문자열 검사
    if not nickname:
        return JsonResponse({'temp': 0,'message': '닉네임을 입력해주세요.'})

    # 3. 닉네임 길이 검사
    if len(nickname) > 50:
        return JsonResponse({'temp': 0,'message': '닉네임은 50자 이내로 입력해주세요.'})

    # 4. DB에서 닉네임 중복 확인
    if Member.objects.filter(nickname=nickname).exists():
        return JsonResponse({'temp': 0,'message': '이미 사용 중인 닉네임입니다.'})

    # 5. 사용 가능한 닉네임
    return JsonResponse({'temp': 1,'message': '사용 가능한 닉네임입니다.'})


# 회원가입 인증번호 생성 및 메일 발송
def _send_email_code(email):
    chars = string.digits + string.ascii_lowercase
    verification_code = "".join(secrets.choice(chars) for _ in range(10))
    send_mail(
        subject='[mompa] 이메일 인증번호',
        message=f'이메일 확인 인증키 : {verification_code}',
        from_email=settings.EMAIL_HOST_USER,
        recipient_list=[email],
        fail_silently=False,
    )
    return verification_code


# 5. 회원가입 이메일 전송
@require_http_methods(['POST'])
def emailsend(request):
    email = request.POST.get('email', '').strip()
    verification_code = _send_email_code(email)

    # 6. 이전 인증 완료 상태 초기화
    request.session.pop('verified_email', None)
    request.session.pop('verified_until', None)

    # 7. 인증번호와 이메일 저장
    request.session['session_e_key'] = verification_code
    request.session['session_email'] = email

    # 8. 인증번호 만료시간 설정 (5분)
    request.session['expire_time'] = time.time() + (60 * 5)

    # 9. 인증 실패 횟수 초기화
    request.session['fail_count'] = 0

    # 10. 발송 결과 반환
    context = {'temp': 1,'expire_time': request.session['expire_time'],
    'server_time': time.time()}
    return JsonResponse(context)



# 6. 이메일전송 후 인증키확인
def verification_code(request):
    # 1. 사용자가 입력한 인증번호
    email_key = request.POST.get('verification_code', '').strip()

    # 2. 인증번호 입력값과 세션 정보 가져오기
    verification_code = request.session.get('session_e_key')
    email = request.session.get('session_email')
    expire_time = request.session.get('expire_time', 0)     #인증 번호 만료 시간 설정
    fail_count = request.session.get('fail_count', 0)       #인증 실패 횟수

    # print(f'데이터확인:{email},{verification_code}')

    # 3. 인증번호 발송 여부 확인
    if not verification_code or not email:
        context = {'temp': 0, 'message': '인증번호를 먼저 발송해주세요.'}
        return JsonResponse(context)

    # 4. 인증번호 유효시간 검사
    if time.time() >= expire_time:
        context = {'temp': 0, 'message': '인증시간이 만료되었습니다.'}
        return JsonResponse(context)

    # 5. 인증 실패 횟수 검사
    if fail_count >= 5:
        context = {'temp': 0, 'message': '인증번호를 다시 발송해주세요.'}
        return JsonResponse(context)

    # 6. 인증번호 비교
    if email_key==verification_code:
        # 인증 완료 이메일 저장
        request.session['verified_email'] = email
        # 인증 완료 상태의 만료시간 저장
        request.session['verified_until'] = expire_time
        # 사용한 인증번호 삭제
        request.session.pop('session_e_key', None)

        context = {'temp':1, 'message': '이메일 인증이 완료되었습니다.'}
    else:
        # 인증 실패 횟수 1 증가
        request.session['fail_count'] = fail_count + 1
        context = {'temp':0,'message': '인증번호가 일치하지 않습니다.'}

    return JsonResponse(context)
