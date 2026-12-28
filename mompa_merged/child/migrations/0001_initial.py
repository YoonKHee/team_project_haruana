import django.core.validators
import django.db.models.deletion
import child.models
from decimal import Decimal
from django.db import migrations, models


def move_labels(apps, schema_editor, source, target):
    # 원래 ID를 유지해 권한과 관리자 로그의 FK를 보존합니다.
    types = apps.get_model('contenttypes', 'ContentType').objects.using(
        schema_editor.connection.alias
    ).filter(model__in=['child', 'growthmeasurement'])
    if types.filter(app_label=target).exists():
        raise RuntimeError('대상 앱의 ContentType이 이미 있습니다. 권한 연결을 확인하세요.')
    types.filter(app_label=source).update(app_label=target)


def forwards(apps, schema_editor):
    move_labels(apps, schema_editor, 'home', 'child')


def backwards(apps, schema_editor):
    move_labels(apps, schema_editor, 'child', 'home')


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ('home', '0002_transfer_to_child'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='Child',
            fields=[
                ('child_id', models.BigAutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=50, verbose_name='아이 이름')),
                ('birth_date', models.DateField(validators=[child.models.validate_not_future], verbose_name='생년월일')),
                ('gender', models.CharField(choices=[('male', '남아'), ('female', '여아'), ('unknown', '미확인')], max_length=10, verbose_name='성별')),
                ('photo', models.ImageField(blank=True, upload_to='children/', verbose_name='프로필 사진')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='member.member', verbose_name='등록 회원')),
            ],
            options={
                'verbose_name': '아이 프로필',
                'verbose_name_plural': '아이 프로필',
                'db_table': 'child',
            },
        ),
        migrations.CreateModel(
            name='GrowthMeasurement',
            fields=[
                ('growth_id', models.BigAutoField(primary_key=True, serialize=False)),
                ('measured_date', models.DateField(validators=[child.models.validate_not_future], verbose_name='측정일')),
                ('height_cm', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='키(cm)')),
                ('weight_kg', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='몸무게(kg)')),
                ('head_cm', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='머리둘레(cm)')),
                ('child', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='child.child', verbose_name='아이')),
            ],
            options={
                'verbose_name': '성장기록',
                'verbose_name_plural': '성장기록',
                'db_table': 'growth_measurement',
                'constraints': [models.CheckConstraint(condition=models.Q(('height_cm__isnull', False), ('weight_kg__isnull', False), ('head_cm__isnull', False), _connector='OR'), name='growth_has_measurement', violation_error_message='키, 몸무게, 머리둘레 중 하나 이상 입력해 주세요.'), models.CheckConstraint(condition=models.Q(('height_cm__gt', 0), ('weight_kg__gt', 0), ('head_cm__gt', 0)), name='growth_positive_values', violation_error_message='입력한 측정값은 0보다 커야 합니다.')],
            },
        ),
        migrations.RunPython(forwards, backwards),
    ]
