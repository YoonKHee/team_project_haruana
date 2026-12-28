from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from child.models import Child, validate_not_future

# Create your models here.

UNIT_CODES = ('day', 'week', 'month', 'year')
DISPLAY_MODES = [
    ('standard_reference', '표준 참고'), ('clinician_confirmed', '의료진 확인'),
    ('product_selection', '제품 선택'), ('risk_opt_in', '위험군 선택'), ('seasonal', '절기별'),
]
SELECTION_GROUPS = [
    ('dtap_booster', 'DTaP 추가 접종'), ('pneumococcal_risk', '폐렴구균 위험군'),
    ('rotavirus', '로타바이러스'), ('japanese_encephalitis', '일본뇌염'), ('hpv', 'HPV'),
]


# 1. 공통 건강 일정 기준
class ScheduleRule(models.Model):
    CATEGORIES = [('checkup', '건강검진'),('dental', '구강검진'),('vaccination', '예방접종'),
                ('annual_vaccination', '연간 반복 예방접종'),('risk_vaccination', '고위험군 예방접종'),]

    UNITS = [('day', '일'),('week', '주'),('month', '개월'),('year', '년'),]

    rule_id = models.BigAutoField(primary_key=True)
    category = models.CharField('일정 분류', max_length=20, choices=CATEGORIES)
    name = models.CharField('일정 이름', max_length=100)
    round_no = models.PositiveIntegerField('회차')
    age_from = models.PositiveIntegerField('시작 연령', null=True, blank=True)
    age_to = models.PositiveIntegerField('종료 연령', null=True, blank=True)
    age_unit = models.CharField('연령 단위', max_length=10, choices=UNITS, null=True, blank=True)
    interval_from = models.PositiveIntegerField('권장 간격 시작', null=True, blank=True, validators=[MinValueValidator(1)])
    interval_to = models.PositiveIntegerField('권장 간격 종료', null=True, blank=True, validators=[MinValueValidator(1)])
    interval_unit = models.CharField('권장 간격 단위', max_length=10, choices=UNITS, null=True, blank=True)
    previous_rule = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, verbose_name='선행 일정')
    display_mode = models.CharField('표시 방식', max_length=30, choices=DISPLAY_MODES)
    selection_group = models.CharField('백신 선택 그룹', max_length=50, choices=SELECTION_GROUPS, null=True, blank=True)

    class Meta:
        db_table = 'schedule_rule'
        verbose_name = verbose_name_plural = '건강 일정 기준'

        constraints = [
            # 고정 연령이 없는 경우 세 필드를 모두 비웁니다.
            models.CheckConstraint(
                condition=(
                    models.Q(age_from__isnull=True, age_to__isnull=True, age_unit__isnull=True) |
                    (models.Q(age_from__isnull=False, age_unit__isnull=False, age_unit__in=UNIT_CODES) &
                    (models.Q(age_to__isnull=True) | models.Q(age_to__gte=models.F('age_from'))))
                ),
                name='schedule_valid_age_range'
            ),
            # 선행 일정이 있어도 조건부 간격은 비워 둘 수 있습니다.
            models.CheckConstraint(
                condition=(
                    models.Q(interval_from__isnull=True, interval_to__isnull=True, interval_unit__isnull=True) |
                    models.Q(previous_rule__isnull=False, interval_from__isnull=False, interval_to__isnull=False,
                            interval_unit__isnull=False, interval_unit__in=UNIT_CODES,
                            interval_from__gte=1, interval_to__gte=models.F('interval_from'))
                ),
                name='schedule_valid_interval'
            ),
            models.CheckConstraint(
                condition=models.Q(display_mode__in=[code for code, label in DISPLAY_MODES]),
                name='schedule_valid_display_mode'
            ),
            models.CheckConstraint(
                condition=models.Q(selection_group__isnull=True) |
                        models.Q(selection_group__in=[code for code, label in SELECTION_GROUPS]),
                name='schedule_valid_selection_group'
            ),
            models.UniqueConstraint(
                fields=['category', 'name', 'round_no'],name='schedule_unique_rule'
            ),
        ]

    def __str__(self):
        return f'{self.category},{self.name} ({self.round_no}회차)'


# 2. 아이별 일정 완료 기록
class ChildSchedule(models.Model):
    schedule_id = models.BigAutoField(primary_key=True)
    child = models.ForeignKey(Child, on_delete=models.PROTECT, verbose_name='대상 아이')
    rule = models.ForeignKey(ScheduleRule, on_delete=models.PROTECT, verbose_name='일정 기준')
    completed_date = models.DateField('완료일', validators=[validate_not_future])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'child_schedule'
        verbose_name = verbose_name_plural = '건강 일정 완료 기록'

        constraints = [
            # 동일한 아이·일정·완료일의 중복 저장 방지
            models.UniqueConstraint(
                fields=['child', 'rule', 'completed_date'],
                name='child_schedule_unique_completion'
            )
        ]

    def clean(self):

        # 출생일 이전 완료 기록 방지
        if self.child_id and self.completed_date:
            if Child.objects.filter(
                pk=self.child_id,
                birth_date__gt=self.completed_date
            ).exists():
                raise ValidationError({
                    'completed_date':'아이의 출생일 이전에는 기록할 수 없습니다.'
                })

        if self.child_id and self.rule_id:
            rule = ScheduleRule.objects.filter(pk=self.rule_id).first()

            if rule:
                # 정보 안내 전용 일정은 완료 기록 생성 금지
                if (
                    rule.round_no == 0
                    and rule.category != 'annual_vaccination'
                ):
                    raise ValidationError({
                        'rule': '안내 전용 일정입니다.'
                    })

                # 일반 회차는 중복 완료 기록 방지
                if rule.category != 'annual_vaccination':
                    if ChildSchedule.objects.filter(
                        child_id=self.child_id,
                        rule_id=self.rule_id
                    ).exclude(pk=self.pk).exists():
                        raise ValidationError({
                            'rule': '이미 완료된 일정입니다.'
                        })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.child.name} / {self.rule.name}'