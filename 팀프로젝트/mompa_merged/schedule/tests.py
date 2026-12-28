from datetime import timedelta

import csv
from pathlib import Path

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from child.models import Child
from member.models import Member
from .models import ChildSchedule, ScheduleRule
from .utils import get_standard_rule_ids


class ScheduleTestBase(TestCase):
    # 실제 DB와 분리된 테스트용 회원, 아이 두 명, 검진 기준
    def setUp(self):
        self.today = timezone.localdate()
        member = Member.objects.create(email='test@example.com', nickname='tester', signup_type=Member.SIGNUP_TYPES[0][0])
        self.home = reverse('home:Member_id', args=[member.pk])
        self.page = reverse('schedule:child_schedule')
        self.url = reverse('schedule:schedule_complete')
        self.client = Client(enforce_csrf_checks=True)
        session = self.client.session
        session['session_id'] = str(member.pk)
        session.save()
        birth = self.today - timedelta(days=20)
        self.first = Child.objects.create(member=member, name='첫째', birth_date=birth, gender='unknown')
        self.child = Child.objects.create(member=member, name='둘째', birth_date=birth, gender='unknown')
        self.initial = self.client.get(self.page, {'child_id': self.child.pk})
        self.data = {'child_id': self.child.pk,
                     'csrfmiddlewaretoken': self.client.cookies['csrftoken'].value}


class ScheduleCancelTests(ScheduleTestBase):
    def setUp(self):
        super().setUp()
        self.rule = ScheduleRule.objects.create(pk=1, display_mode='standard_reference', category='checkup',
                                               name='검진', round_no=1, age_from=14, age_to=35, age_unit='day')
        self.data['rule_id'] = self.rule.pk

    # 등록과 수정 후 취소하면 둘째의 일정과 홈에 다시 표시되는지 확인
    def test_cancel_and_reload(self):
        ChildSchedule.objects.create(child=self.first, rule=self.rule, completed_date=self.today)
        records = ChildSchedule.objects.filter(child=self.child, rule=self.rule)
        for day in [self.today - timedelta(days=1), self.today]:
            response = self.client.post(self.url, {**self.data, 'completed_date': day})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(records.get().completed_date, day)
        self.assertContains(self.client.get(self.page), 'status done')
        self.assertEqual(self.client.get(self.home).context['upcoming_events'], [])

        # 다른 탭에서 첫째를 선택했더라도 취소한 둘째로 복귀
        self.client.get(self.page, {'child_id': self.first.pk})
        response = self.client.post(self.url, {**self.data, 'cancel_date': self.today}, follow=True)
        for page in [response, self.client.get(self.page)]:
            self.assertEqual(page.context['child'], self.child)
            self.assertContains(page, '미완료')
        self.assertFalse(records.exists())
        self.assertEqual(ChildSchedule.objects.get().child, self.first)
        self.assertEqual(self.client.get(self.home).context['upcoming_events'][0]['id'], self.rule.pk)

    # 잘못된 취소 요청과 허용 범위 밖의 완료일은 기존 기록 유지
    def test_rejected_requests(self):
        record = ChildSchedule.objects.create(child=self.child, rule=self.rule, completed_date=self.today)
        data = {**self.data, 'cancel_date': self.today}
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, {**data, 'csrfmiddlewaretoken': ''}).status_code, 403)
        for field, value, status in [('rule_id', 'abc', 400), ('rule_id', 0, 404),
                                     ('cancel_date', '', 400), ('cancel_date', self.child.birth_date, 404)]:
            self.assertEqual(self.client.post(self.url, {**data, field: value}).status_code, status)
        for day in [self.child.birth_date - timedelta(days=1), self.today + timedelta(days=1)]:
            self.assertEqual(self.client.post(self.url, {**self.data, 'completed_date': day}).status_code, 400)
        other = Member.objects.create(email='other@example.com', nickname='other', signup_type=Member.SIGNUP_TYPES[0][0])
        session = self.client.session
        session['session_id'] = str(other.pk)
        session.save()
        self.assertEqual(self.client.post(self.url, data).status_code, 404)
        self.client.logout()
        self.assertRedirects(Client().post(self.url, data), reverse('member:login'), fetch_redirect_response=False)
        record.refresh_from_db()
        self.assertEqual(record.completed_date, self.today)


class InfluenzaTests(ScheduleTestBase):
    @classmethod
    def setUpTestData(cls):
        cls.rule = ScheduleRule.objects.create(pk=60, display_mode='seasonal', category='annual_vaccination', name='인플루엔자(독감)',
                                              round_no=0, age_from=6, age_unit='month')

    def setUp(self):
        super().setUp()
        self.data.update(rule_id=60, completed_date=self.today)
        self.past = self.today - timedelta(days=7)

    def submit(self, **fields):
        return self.client.post(self.url, {**self.data, **fields})

    # 실제 완료일과 기록 번호가 각각 유지되고 메인에는 예정일을 만들지 않음
    def test_history(self):
        self.assertContains(self.initial, '등록된 인플루엔자 접종 기록이 없습니다.')
        self.assertEqual(self.submit().status_code, 302)
        latest = ChildSchedule.objects.get()
        self.assertRedirects(self.submit(completed_date=self.past), f'{self.page}?child_id={self.child.pk}')
        page = self.client.get(self.page)
        history = page.context['influenza_history']
        self.assertEqual([row['completed_date'] for row in history], [self.today.isoformat(), self.past.isoformat()])
        self.assertEqual(history[0]['schedule_id'], latest.pk)
        self.assertEqual(len({row['id'] for row in history}), 2)
        self.assertEqual(page.context['schedule_events'], history)
        self.assertTrue(all(not row.get('date') and not row.get('range_start') for row in history))
        self.assertEqual(self.client.get(self.home).context['upcoming_events'], [])
        self.assertEqual(self.client.session['selected_child_id'], self.child.pk)

    # 중복 등록·수정 차단 및 선택한 한 건만 정정·취소
    def test_edit_cancel(self):
        self.submit()
        first = ChildSchedule.objects.get()
        self.assertEqual(self.submit().status_code, 400)
        self.submit(completed_date=self.past)
        second = ChildSchedule.objects.get(completed_date=self.past)
        self.assertEqual(self.submit(schedule_id=second.pk).status_code, 400)
        day = self.past + timedelta(days=1)
        self.assertEqual(self.submit(schedule_id=second.pk, completed_date=day).status_code, 302)
        second.refresh_from_db()
        self.assertEqual(second.completed_date, day)
        self.assertEqual(self.submit(cancel_date=day).status_code, 400)
        self.assertEqual(self.submit(schedule_id=second.pk, cancel_date=self.past).status_code, 404)
        self.assertEqual(self.submit(schedule_id=second.pk, cancel_date=day).status_code, 302)
        self.assertEqual(ChildSchedule.objects.get(), first)
        first.refresh_from_db()
        self.assertEqual(first.completed_date, self.today)

    def test_protection(self):
        self.submit()
        record = ChildSchedule.objects.get()
        self.assertEqual(self.submit(child_id=self.first.pk).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.submit(csrfmiddlewaretoken='').status_code, 403)
        self.assertEqual(self.submit(schedule_id='invalid').status_code, 400)
        for day in [self.today + timedelta(days=1), self.child.birth_date - timedelta(days=1)]:
            self.assertEqual(self.submit(completed_date=day).status_code, 400)
            self.assertEqual(self.submit(schedule_id=record.pk, completed_date=day).status_code, 400)
        for fields in [{'completed_date': self.past}, {'cancel_date': self.today}]:
            self.assertEqual(self.submit(child_id=self.first.pk, schedule_id=record.pk, **fields).status_code, 404)
        other = Member.objects.create(email='other@example.com', nickname='다른회원', signup_type='father')
        session = self.client.session
        session['session_id'] = str(other.pk)
        session.save()
        self.assertEqual(self.submit(schedule_id=record.pk, completed_date=self.past).status_code, 404)
        self.assertEqual(self.submit(schedule_id=record.pk, cancel_date=self.today).status_code, 404)
        self.assertEqual(ChildSchedule.objects.filter(completed_date=self.today).count(), 2)


class ProductScheduleTests(ScheduleTestBase):
    # 별도 테스트 DB에서만 기준 CSV를 읽어 실제 회차와 그룹을 검증
    @classmethod
    def setUpTestData(cls):
        path = Path(__file__).parent / 'data' / 'mompa_schedule_rule_guide_v0.4.csv'
        with open(path, encoding='utf-8-sig') as file:
            # 가이드의 첫 두 행은 설명입니다. 화면 테스트에는 연령과 표시 조건만 사용합니다.
            next(file)
            next(file)
            for row in csv.DictReader(file):
                ScheduleRule.objects.create(
                    rule_id=row['rule_id'], category=row['category'], name=row['name'], round_no=row['round_no'],
                    age_from=row['recommended_age_from'] or None, age_to=row['recommended_age_to'] or None,
                    age_unit=row['recommended_age_unit'] or None, display_mode=row['display_mode'],
                    selection_group=row['selection_group'] or None,
                )

    def setUp(self):
        super().setUp()
        for child in [self.child, self.first]:
            child.birth_date = self.today - timedelta(days=1000)
            child.save()
        self.data.update(group='rotavirus', product='RV1', dose=2, rule_id=42,
                         completed_date=self.child.birth_date + timedelta(days=123))

    def submit(self, **fields):
        return self.client.post(self.url, {**self.data, **fields})

    def product_ids(self, child):
        response = self.client.get(self.page, {'child_id': child.pk})
        return [row['id'] for row in response.context['schedule_events'] if row.get('group')]

    # 첫 기록이 2차여도 아이별로 확인된 제품 경로만 표시
    def test_paths(self):
        self.assertEqual(len(self.initial.context['schedule_events']), 37)
        self.assertContains(self.initial, '제품 확인 필요', count=2)
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.submit(child_id=self.first.pk, product='RV5', rule_id=44).status_code, 302)
        self.assertEqual(self.product_ids(self.child), [41, 42])
        self.assertContains(self.client.get(self.page), '로타바이러스 표준 참고 · 1차 2개월 · 2차 4개월')
        self.assertEqual(self.product_ids(self.first), [43, 44, 45])
        for child, product, rule_id in [(self.child, 'IJEV', 49), (self.first, 'LJEV', 54)]:
            response = self.submit(child_id=child.pk, group='japanese_encephalitis', product=product,
                                   rule_id=rule_id, completed_date=child.birth_date + timedelta(days=740))
            self.assertRedirects(response, f'{self.page}?child_id={child.pk}')
            self.assertEqual(self.client.session['selected_child_id'], child.pk)
        self.assertEqual(self.product_ids(self.child), [41, 42, 48, 49, 50, 51, 52])
        self.assertEqual(self.product_ids(self.first), [43, 44, 45, 53, 54])

    def test_edit_cancel_and_mixed(self):
        self.submit()
        record = ChildSchedule.objects.get()
        self.assertEqual(record.completed_date, self.data['completed_date'])
        day = record.completed_date + timedelta(days=1)
        self.assertEqual(self.submit(record_id=record.pk, completed_date=day).status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.completed_date, day)
        self.submit(product='RV5', rule_id=43, dose=1, completed_date=day - timedelta(days=60))
        self.assertEqual(self.product_ids(self.child), [42, 43])
        self.assertContains(self.client.get(self.page), '여러 제품 기록')
        self.assertNotContains(self.client.get(self.page), '로타바이러스 표준 참고')
        self.assertEqual(ChildSchedule.objects.count(), 2)
        self.assertEqual(self.submit(record_id=record.pk, cancel_date=day).status_code, 302)
        self.assertEqual(self.product_ids(self.child), [43, 44, 45])
        last = ChildSchedule.objects.get()
        self.submit(product='RV5', rule_id=43, dose=1, record_id=last.pk, cancel_date=last.completed_date)
        self.assertEqual(self.product_ids(self.child), [])
        self.assertContains(self.client.get(self.page), '제품 확인 필요', count=2)
        self.assertEqual(ScheduleRule.objects.count(), 61)

    def test_reject_invalid(self):
        for fields in [{'product': 'unknown'}, {'product': 'RV5'}, {'dose': 1}, {'group': 'japanese_encephalitis'},
                       {'rule_id': 1}, {'record_id': 999}, {'completed_date': self.today + timedelta(days=1)},
                       {'completed_date': self.child.birth_date - timedelta(days=1)}]:
            with self.subTest(fields=fields):
                self.assertEqual(self.submit(**fields).status_code, 400)
        self.assertEqual(self.submit(csrfmiddlewaretoken='').status_code, 403)
        for rule_id in [37, 38, 39, 47, 55, 60, 61]:
            self.assertEqual(self.submit(rule_id=rule_id).status_code, 404)
        other = Member.objects.create(email='foreign@example.com', nickname='타회원', signup_type='father')
        session = self.client.session
        session['session_id'] = str(other.pk)
        session.save()
        self.assertEqual(self.submit().status_code, 404)
        self.assertFalse(ChildSchedule.objects.exists())

    def test_home_unchanged(self):
        before = self.client.get(self.home).context['upcoming_events']
        self.submit()
        self.assertEqual(self.client.get(self.home).context['upcoming_events'], before)
        self.assertEqual(len(before), 2)
        self.assertTrue(all(item['id'] in get_standard_rule_ids() for item in before))
