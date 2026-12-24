# ※ 이소윤 님 child 앱 models.py 복사본 (12/24 · album · allergy 표 연결용) — 고치지 않기
#   팀 저장소에 합칠 때는 이 폴더 대신 이소윤 님 원본을 씀
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from member.models import Member


def validate_not_future(value):
    if value > timezone.localdate():
        raise ValidationError('미래 날짜는 입력할 수 없습니다.')


class Child(models.Model):
    GENDERS = [('male', '남아'), ('female', '여아'), ('unknown', '미확인')]

    child_id = models.BigAutoField(primary_key=True)
    member = models.ForeignKey(Member, on_delete=models.PROTECT, verbose_name='등록 회원')
    name = models.CharField('아이 이름', max_length=50)
    birth_date = models.DateField('생년월일', validators=[validate_not_future])
    gender = models.CharField('성별', max_length=10, choices=GENDERS)
    photo = models.ImageField('프로필 사진', upload_to='children/', blank=True, null=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'child'
        verbose_name = verbose_name_plural = '아이 프로필'

    def clean(self):
        # 생년월일을 변경해도 기존 측정일이 출생 전이 되지 않도록 합니다.
        if self.pk and self.birth_date and self.growthmeasurement_set.filter(
            measured_date__lt=self.birth_date
        ).exists():
            raise ValidationError({'birth_date': '기존 측정일보다 늦은 생년월일입니다.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.name} (아이 번호 {self.pk})'


class GrowthMeasurement(models.Model):
    growth_id = models.BigAutoField(primary_key=True)
    child = models.ForeignKey(Child, on_delete=models.PROTECT, verbose_name='아이')
    measured_date = models.DateField('측정일', validators=[validate_not_future])
    height_cm = models.DecimalField('키(cm)', max_digits=5, decimal_places=2,
                                    null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))])
    weight_kg = models.DecimalField('몸무게(kg)', max_digits=5, decimal_places=2,
                                    null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))])
    head_cm = models.DecimalField('머리둘레(cm)', max_digits=5, decimal_places=2,
                                    null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        db_table = 'growth_measurement'
        verbose_name = verbose_name_plural = '성장기록'
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(height_cm__isnull=False) | models.Q(weight_kg__isnull=False)
                            | models.Q(head_cm__isnull=False)),
                name='growth_has_measurement',
                violation_error_message='키, 몸무게, 머리둘레 중 하나 이상 입력해 주세요.',
            ),
            models.CheckConstraint(
                condition=(models.Q(height_cm__gt=0) & models.Q(weight_kg__gt=0)
                            & models.Q(head_cm__gt=0)),
                name='growth_positive_values',
                violation_error_message='입력한 측정값은 0보다 커야 합니다.',
            ),
        ]

    def clean(self):
        # 출생일은 다른 테이블에 있어 모델에서 비교합니다.
        if self.child_id and self.measured_date and Child.objects.filter(
            pk=self.child_id, birth_date__gt=self.measured_date
        ).exists():
            raise ValidationError({'measured_date': '출생일 이전에는 측정할 수 없습니다.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.child} / {self.measured_date}'
