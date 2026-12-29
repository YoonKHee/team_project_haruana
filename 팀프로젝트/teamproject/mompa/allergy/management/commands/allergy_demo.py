"""시연용 알레르기 기록 넣기 (12/28 DB 연결 ①) — 실제 결과지 · 사진 없이 글자만 (모두 예시 값)

    python manage.py allergy_demo --email test@example.com          # 그 회원의 첫 아이에게
    python manage.py allergy_demo --email test@example.com --reset  # 그 아이의 알레르기 기록을 지우고 다시 넣기

- 넣는 것: 검사 2건(직접 입력 · 결과 줄) · 반응 기록 4건(증상 연결 · 사진 없음) · 쉬는 재료 3개(1개는 지난 것)
- 재료 · 증상 사전(allergy_seed.json)이 비어 있으면 먼저 넣음
- 이미 기록이 있으면 --reset 없이는 넣지 않음 (실수로 섞이지 않게)
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from allergy.models import Allergen, AllergyResult, AllergyTest, ExcludedFood, Reaction, Symptom
from allergy.views import find_allergen, value_to_class


# (재료 이름, 수치 글자) — 앞 검사 → 뒤 검사 (예시 값 · 실제 결과지 아님)
DEMO_TESTS = [
    (100, [('달걀흰자', '5.12'), ('우유', '0.82'), ('밀', '<0.35'), ('땅콩', '2.10'), ('대두', '<0.35')]),
    (38, [('달걀흰자', '8.40'), ('우유', '0.51'), ('밀', '0.40'), ('땅콩', '4.02'), ('대두', '<0.35'), ('Total IgE', '120')]),
]
# (며칠 전, 먹은 시각, 반응까지 분, 음식, 묶을 재료(사전 이름), 증상 코드, 처음, 메모)
DEMO_REACTIONS = [
    (10, (10, 50), 30, '땅콩버터 빵', '땅콩', ['rash', 'swell', 'vomit'], True, '처음 먹어 봄. 30분쯤 뒤 입 주변이 빨개지고 한 번 토함'),
    (15, (17, 50), 15, '땅콩', '땅콩', ['rash'], False, '소량, 1시간 안에 가라앉음'),
    (26, (8, 40), 60, '밀가루 죽', '밀', ['cough'], True, ''),
    (30, (11, 50), 20, '달걀죽', '알류', ['hives'], True, '배와 팔에 두드러기 몇 개'),
]


class Command(BaseCommand):
    help = '시연용 알레르기 기록(예시 값)을 회원의 아이에게 넣어요'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True, help='회원 이메일 (예) test@example.com')
        parser.add_argument('--child', help='아이 이름 (없으면 처음 등록한 아이)')
        parser.add_argument('--reset', action='store_true', help='그 아이의 알레르기 기록을 지우고 다시 넣기')

    def handle(self, *args, **opts):
        from child.models import Child
        from member.models import Member
        me = Member.objects.filter(email=opts['email']).first()
        if me is None:
            raise CommandError('그 이메일의 회원이 없어요.')
        children = Child.objects.filter(member=me).order_by('created_at', 'child_id')
        if opts['child']:
            children = children.filter(name=opts['child'])
        child = children.first()
        if child is None:
            raise CommandError('아이가 없어요. 먼저 아이를 등록해요.')

        if not Allergen.objects.exists() or not Symptom.objects.exists():
            call_command('loaddata', 'allergy_seed', verbosity=0)

        has = (AllergyTest.objects.filter(child=child).exists() or Reaction.objects.filter(child=child).exists()
               or ExcludedFood.objects.filter(child=child).exists())
        if has and not opts['reset']:
            raise CommandError(f'{child.name} 에게 이미 알레르기 기록이 있어요. 지우고 다시 넣으려면 --reset')

        with transaction.atomic():
            if opts['reset']:
                for r in Reaction.objects.filter(child=child).exclude(photo=''):
                    r.photo.delete(save=False)               # 파일(media/)도 같이 지움
                for t in AllergyTest.objects.filter(child=child).exclude(masked_file=''):
                    t.masked_file.delete(save=False)
                ExcludedFood.objects.filter(child=child).delete()
                Reaction.objects.filter(child=child).delete()
                AllergyTest.objects.filter(child=child).delete()
            today = timezone.localdate()
            tests = [self.add_test(child, me, today - timedelta(days=ago), rows) for ago, rows in DEMO_TESTS]
            reactions = [self.add_reaction(child, me, today, *r) for r in DEMO_REACTIONS]

            ExcludedFood.objects.create(
                child=child, created_by=me, name='달걀흰자', allergen=find_allergen('달걀흰자'), reason='test',
                detail='Class 3', start_date=tests[0].test_date, source_test=tests[0])
            ExcludedFood.objects.create(
                child=child, created_by=me, name='땅콩', allergen=find_allergen('땅콩'), reason='reaction',
                detail='입 주변 발진', start_date=timezone.localtime(reactions[0].occurred_at).date(), source_reaction=reactions[0])
            ExcludedFood.objects.create(
                child=child, created_by=me, name='우유', allergen=find_allergen('우유'), reason='test',
                detail='Class 2', start_date=tests[0].test_date, end_date=tests[1].test_date,
                memo='다음 검사에서 낮아져 다시 먹기 시작', source_test=tests[0])

        self.stdout.write(self.style.SUCCESS(
            f'{child.name}: 검사 {len(tests)}건 · 반응 {len(reactions)}건 · 쉬는 재료 3개를 넣었어요 (모두 예시 값).'))

    def add_test(self, child, me, day, rows):
        test = AllergyTest.objects.create(child=child, created_by=me, test_date=day, source='manual',
                                          status=AllergyTest.Status.DONE)
        for name, text in rows:
            mark = text[0] if text[0] in '<>' else ''
            value = Decimal(text.lstrip('<>'))
            AllergyResult.objects.create(test=test, allergen=find_allergen(name), item_name=name,
                                         value_mark=mark, value=value, klass=None if name == 'Total IgE' else 0 if mark == '<' else value_to_class(value))   # Total IgE 는 Class 없음 · '<0.35' = 0
        return test

    def add_reaction(self, child, me, today, ago, ate_hm, after_min, food, allergen, codes, is_new, memo):
        tz = timezone.get_current_timezone()
        ate = timezone.make_aware(datetime.combine(today - timedelta(days=ago), time(*ate_hm)), tz)
        r = Reaction.objects.create(child=child, created_by=me, food_name=food, allergen=Allergen.objects.filter(name_ko=allergen).first(),
                                    is_new_food=is_new, ate_at=ate, occurred_at=ate + timedelta(minutes=after_min),
                                    memo=memo)
        r.symptoms.set(Symptom.objects.filter(code__in=codes))
        return r
