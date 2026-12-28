from unittest.mock import patch

from django.contrib.auth.hashers import check_password, make_password
from django.core import mail
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from child.models import Child
from . import invitations
from .models import Member


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ProfileEditTests(TestCase):
    def setUp(self):
        self.url = reverse('member:profile_edit')
        self.member = Member.objects.create(email='me@example.com', nickname='원래닉네임', signup_type='mother',
                                            password=make_password('old-pass'), terms_agreed=True)
        self.other = Member.objects.create(email='other@example.com', nickname='다른회원', signup_type='father')
        self.client = Client(enforce_csrf_checks=True)
        session = self.client.session
        session['session_id'] = str(self.member.pk)
        session.save()
        self.check_url = reverse('member:password_check')
        self.client.get(self.check_url)
        self.data = {'nickname': self.member.nickname, 'email': self.member.email,
                     'csrfmiddlewaretoken': self.client.cookies['csrftoken'].value}

    def submit(self, **fields):
        return self.client.post(self.url, {**self.data, **fields})

    def confirm(self, password='old-pass'):
        return self.client.post(self.check_url, {
            'current_password': password, 'csrfmiddlewaretoken': self.data['csrfmiddlewaretoken'],
        })

    # 직접 접근, 다른 회원의 인증 상태, CSRF 없는 요청 차단
    def test_access(self):
        for url in [self.url, self.check_url]:
            self.assertRedirects(Client().get(url), reverse('member:login'))
            self.assertRedirects(Client().post(url), reverse('member:login'))
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertRedirects(self.client.get(self.url), self.check_url)
        self.assertRedirects(self.submit(nickname='무단수정', current_password='old-pass'), self.check_url)
        session = self.client.session
        session['profile_auth'] = {'member_id': str(self.other.pk), 'expires': 9999999999}
        session.save()
        self.assertRedirects(self.submit(nickname='무단수정'), self.check_url)
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])

    def test_success(self):
        self.assertRedirects(self.confirm(), self.url)
        page = self.client.get(self.url)
        self.assertContains(page, self.member.email)
        self.assertContains(page, self.member.nickname)
        self.assertContains(page, 'name="invite_code"')
        self.assertNotContains(page, 'name="current_password"')
        self.assertNotContains(page, self.member.password)
        self.assertNotContains(page, 'old-pass')
        self.assertNotContains(page, self.other.email)
        self.assertNotIn('old-pass', str(dict(self.client.session)))
        self.assertEqual(self.client.session['profile_auth']['member_id'], str(self.member.pk))
        self.assertEqual(self.client.post(self.url, {'nickname': '변경'}).status_code, 403)

    def test_failure_limit(self):
        for _ in range(5):
            result = self.confirm('wrong-secret')
            self.assertContains(result, '일치하지 않습니다')
            self.assertNotContains(result, 'wrong-secret')
        self.assertContains(self.confirm(), '입력 횟수를 초과')
        self.assertNotIn('profile_auth', self.client.session)
        self.assertRedirects(self.submit(), self.check_url)

    def test_expiry(self):
        for method in ['GET', 'POST']:
            self.assertRedirects(self.confirm(), self.url)
            session = self.client.session
            state = session['profile_auth']
            self.assertAlmostEqual(state['expires'], timezone.now().timestamp() + 300, delta=3)
            state['expires'] -= 301
            session['profile_auth'] = state
            session.save()
            response = self.client.get(self.url) if method == 'GET' else self.submit(nickname='만료수정')
            self.assertRedirects(response, self.check_url, fetch_redirect_response=False)
            self.assertNotIn('profile_auth', self.client.session)
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])

    def test_cancel_and_logout(self):
        self.confirm()
        self.assertRedirects(self.submit(action='cancel', nickname='취소'), reverse('member:mypage'))
        self.assertNotIn('profile_auth', self.client.session)
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])
        self.confirm()
        self.client.get(reverse('member:logout'))
        self.assertNotIn('profile_auth', self.client.session)

    # 회원가입과 같은 닉네임 항목에 본인 값을 표시하고 그대로 저장할 수 있음
    def test_keep_own_nickname(self):
        self.confirm()
        self.page = self.client.get(self.url)
        self.assertContains(self.page, '<label for="nickname">닉네임</label>')
        self.assertContains(self.page, f'name="nickname" value="{self.member.nickname}"')
        self.assertNotContains(self.page, 'name="name"')
        self.assertRedirects(self.submit(), reverse('member:mypage'))
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])

    # 사전 확인 뒤 다른 회원이 먼저 사용한 닉네임은 최종 저장 시 거절
    def test_nickname_check(self):
        expired = self.submit(action='check_nickname')
        self.assertEqual(expired.status_code, 403)
        self.assertIn('비밀번호 재확인', expired.json()['message'])
        self.confirm()
        page = self.client.get(self.url)
        self.assertContains(page, 'id="nicknameCheck">중복 확인')
        self.assertContains(page, 'autocomplete="new-password"', count=2)
        self.assertNotContains(page, 'autofocus')
        self.assertContains(page, f'fetch("{self.url}"')
        self.assertNotContains(page, 'fetch(profileForm.action')
        self.assertContains(self.submit(nickname='새이름'), '중복 확인을 완료')
        for name, expected, message in [
            (self.member.nickname, 1, '기존 닉네임과 동일합니다.'),
            (self.other.nickname, 0, '이미 사용 중인 닉네임입니다.'),
            (' ', 0, '닉네임을 입력해 주세요.'),
            ('새이름', 1, '사용 가능한 닉네임입니다.'),
        ]:
            result = self.submit(action='check_nickname', nickname=name)
            self.assertEqual(result.json()['temp'], expected)
            self.assertEqual(result.json()['message'], message)
        self.assertContains(self.submit(nickname='다른값'), '중복 확인을 완료')
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])
        self.other.nickname = '새이름'
        self.other.save()
        self.assertContains(self.submit(nickname='새이름'), '이미 사용 중인 닉네임입니다.')

    # 닉네임만 변경해도 비밀번호, 가입 유형, 약관, 다른 회원은 유지
    def test_nickname(self):
        self.confirm()
        self.assertContains(self.submit(nickname=self.other.nickname), '이미 사용 중')
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])
        old_hash = self.member.password
        self.submit(action='check_nickname', nickname='새닉네임')
        result = self.submit(nickname='새닉네임', member_id=self.other.pk, signup_type='family', terms_agreed='0')
        self.assertRedirects(result, reverse('member:mypage'))
        self.member.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.other.nickname, '다른회원')
        self.assertEqual(self.member.password, old_hash)
        self.assertEqual(self.member.signup_type, 'mother')
        self.assertTrue(self.member.terms_agreed)
        self.assertEqual(self.client.session['session_nickname'], '새닉네임')
        self.assertContains(self.client.get(result.url), '새닉네임님', count=2)
        self.assertEqual(len(mail.outbox), 0)

        self.assertNotIn('profile_auth', self.client.session)
        self.assertRedirects(self.submit(), self.check_url)

    # 비밀번호 변경 시 로그인한 기기만 유지하고 다른 회원의 세션은 보존
    def test_password(self):
        child = Child.objects.create(member=self.member, name='테스트아이', birth_date=timezone.localdate(), gender='unknown')
        session = self.client.session
        session['selected_child_id'] = child.pk
        session.save()
        second = Client()
        unrelated = Client()
        for client, member in [(second, self.member), (unrelated, self.other)]:
            session = client.session
            session['session_id'] = str(member.pk)
            session.save()
        self.confirm()
        old_key = self.client.session.session_key
        password = 'Lake!74Birch'
        self.assertContains(self.submit(password=password, password_confirm='wrong'), '일치하지 않습니다')
        weak = self.submit(password='123', password_confirm='123')
        self.assertTrue(weak.context['error'])
        self.assertRedirects(self.submit(password=password, password_confirm=password), reverse('member:mypage'))
        self.member.refresh_from_db()
        self.assertTrue(check_password(password, self.member.password))
        self.assertFalse(check_password('old-pass', self.member.password))
        self.assertNotEqual(self.client.session.session_key, old_key)
        self.assertEqual(self.client.session['selected_child_id'], child.pk)
        self.assertNotIn('profile_auth', self.client.session)
        self.assertNotIn('session_id', second.session)
        self.assertEqual(unrelated.session['session_id'], str(self.other.pk))

    def test_email_readonly(self):
        self.confirm()
        self.assertContains(self.submit(email='new@example.com'), '이메일은 변경할 수 없습니다.')
        self.assertContains(self.submit(action='send_code'), '이메일은 변경할 수 없습니다.')
        self.member.refresh_from_db()
        self.assertEqual(self.member.email, self.data['email'])
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(FAMILY_INVITE_BACKEND='test.Backend')
    @patch('member.invitations._backend')
    def test_invite(self, backend):
        self.confirm()
        backend.return_value.create_pending.return_value = False
        data = {'nickname': '변경', 'invite_code': 'sample', 'relation': '이모'}
        self.submit(action='check_nickname', nickname='변경')
        self.assertContains(self.submit(**data), '사용할 수 없는 초대코드')
        self.member.refresh_from_db()
        self.assertEqual(self.member.nickname, self.data['nickname'])
        backend.return_value.create_pending.return_value = True
        self.assertRedirects(self.submit(**data), reverse('member:mypage'))
        backend.return_value.create_pending.assert_called_with(self.member, 'sample', '이모')


class MyPageTests(TestCase):
    def setUp(self):
        self.url = reverse('member:mypage')
        self.login_url = reverse('member:login')
        self.member = Member.objects.create(email='mypage@example.com', nickname='내닉네임',
                                            signup_type='mother', password=make_password('test-only'))

    # 비로그인, 잘못된 세션 및 이용 중지 회원은 로그인 화면으로 이동
    def test_access(self):
        self.assertRedirects(self.client.get(self.url), self.login_url)
        self.member.is_active = False
        self.member.save()
        for member_id in ['invalid', str(self.member.pk)]:
            session = self.client.session
            session['session_id'] = member_id
            session.save()
            self.assertRedirects(self.client.get(self.url), self.login_url)
            self.assertNotIn('session_id', self.client.session)

    # 실제 로그인 후 회원 정보, 아이별 링크, 선택 세션과 로그아웃 확인
    def test_profile_and_links(self):
        self.client.post(self.login_url, {'email': self.member.email, 'password': 'test-only'})
        home = reverse('home:Member_id', args=[self.member.pk])
        self.assertContains(self.client.get(home), f'href="{self.url}">내 정보</a>')
        page = self.client.get(self.url)
        register = reverse('child:child_register')
        self.assertContains(page, f'href="{register}"')
        self.assertEqual(self.client.get(register).status_code, 200)
        self.assertContains(page, '준비 중', count=3)
        self.assertContains(page, reverse('member:password_check'))

        other = Member.objects.create(email='other@example.com', nickname='다른회원', signup_type='father')
        birth = timezone.localdate()
        first = Child.objects.create(member=self.member, name='첫째', birth_date=birth, gender='unknown')
        second = Child.objects.create(member=self.member, name='둘째', birth_date=birth, gender='unknown')
        foreign = Child.objects.create(member=other, name='다른아이', birth_date=birth, gender='unknown')
        self.client.get(home, {'child_id': second.pk})
        page = self.client.get(self.url, {'member_id': other.pk, 'child_id': foreign.pk})
        self.assertEqual(self.client.session['selected_child_id'], second.pk)
        self.assertContains(page, self.member.nickname)
        self.assertContains(page, self.member.email)
        for value in [other.nickname, other.email, foreign.name, self.member.password]:
            self.assertNotContains(page, value)
        for child in [first, second]:
            update = reverse('child:child_update', args=[child.pk])
            self.assertContains(page, f'href="{update}"')
            self.assertEqual(self.client.get(update).status_code, 200)
        foreign_url = reverse('child:child_update', args=[foreign.pk])
        self.assertNotContains(page, foreign_url)
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        logout = reverse('member:logout')
        self.assertContains(page, f'href="{logout}"')
        self.client.get(logout)
        self.assertRedirects(self.client.get(self.url), self.login_url)


class MemberHomeTests(TestCase):
    # 회원 홈에서 아이 등록 전후와 선택한 아이의 세션 유지 확인
    def test_home_states(self):
        member = Member.objects.create(email='home@example.com', nickname='테스트회원', signup_type='mother')
        url = reverse('home:Member_id', args=[member.pk])
        self.assertRedirects(self.client.get(url), reverse('member:login'))

        session = self.client.session
        session['session_id'] = str(member.pk)
        session.save()
        response = self.client.get(url)
        self.assertIsNone(response.context['child'])
        self.assertContains(response, '아이 등록하기')
        self.assertContains(response, reverse('child:child_register'))

        first = Child.objects.create(member=member, name='첫째', birth_date=timezone.localdate(), gender='unknown')
        response = self.client.get(url)
        self.assertEqual(response.context['child'], first)
        self.assertContains(response, first.name)
        self.assertNotContains(response, '아이 등록하기')

        second = Child.objects.create(member=member, name='둘째', birth_date=timezone.localdate(), gender='unknown')
        response = self.client.get(url, {'child_id': second.pk})
        self.assertContains(response, second.name)
        self.assertEqual(self.client.session['selected_child_id'], second.pk)
        self.assertEqual(self.client.get(url).context['child'], second)


@override_settings(FAMILY_INVITE_BACKEND=None, DEBUG=True)
class SignupScreenTests(SimpleTestCase):
    def test_pages(self):
        for path in ['/', '/member/login/']:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        response = self.client.get('/member/signup/')
        self.assertContains(response, 'name="signup_type"', count=3)
        self.assertContains(response, 'name="relation"', count=11)
        self.assertContains(response, 'id="relations" hidden disabled')

    def test_no_provider(self):
        response = self.client.post('/member/invite_check/', {'invite_code': 'invalid'})
        self.assertFalse(response.json()['valid'])
        with self.assertRaises(invitations.InvalidInvite):
            invitations.request_access(None, 'invalid', '이모')

    @override_settings(FAMILY_INVITE_BACKEND='test.Backend')
    @patch('member.invitations._backend')
    def test_code_check_discloses_no_child(self, backend):
        backend.return_value.is_valid.return_value = True
        result = self.client.post('/member/invite_check/', {'invite_code': 'sample'}).json()
        self.assertEqual(set(result), {'valid', 'message'})
        self.assertTrue(result['valid'])
        backend.return_value.create_pending.assert_not_called()

    def test_restore_after_error(self):
        response = self.client.post('/member/signup/', {
            'signup_type': 'family', 'invite_code': 'sample', 'relation': '이모',
        })
        self.assertContains(response, 'value="sample"')
        self.assertContains(response, 'checked>', count=2)

    @override_settings(FAMILY_INVITE_BACKEND='test.Backend')
    @patch('member.views.Member.objects.filter')
    def test_invalid_choices(self, query):
        query.return_value.exists.return_value = False
        data = dict(nickname='test', email_id='test', email_domain='example.org',
                    password='River!37Plum', password_confirm='River!37Plum',
                    terms_agreed='1', age_confirmed='1')
        for fields, error in [
            ({}, '가입 유형을 하나'),
            ({'signup_type': ['mother', 'father']}, '가입 유형을 하나'),
            ({'signup_type': 'family', 'relation': '이모'}, '초대코드를 확인'),
            ({'signup_type': 'family', 'invite_code': 'sample'}, '관계를 하나 선택'),
            ({'signup_type': 'family', 'invite_code': 'sample', 'relation': '직접 입력',
              'custom_relation': '   '}, '관계를 1~30자'),
        ]:
            with self.subTest(fields=fields):
                response = self.client.post('/member/signup/', {**data, **fields})
                self.assertIn(error, response.context['error'])
