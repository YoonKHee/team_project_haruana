from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('home', '0001_initial')]

    # 먼저 성장기록을 삭제한 뒤 참조 대상인 아이 테이블을 삭제합니다.
    operations = [
        migrations.DeleteModel(name='GrowthMeasurement'),
        migrations.DeleteModel(name='Child'),
    ]
