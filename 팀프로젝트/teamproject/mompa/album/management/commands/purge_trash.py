"""휴지통에서 보관 일수(30일)가 지난 사진 · 알레르기 검사 · 반응 기록을 완전히 지우는 명령 (A12 · 12/22)

돌리기 (mompa 폴더에서)
    python manage.py purge_trash          ← 보기만: 지울 사진이 몇 장인지만 알려 줌 (아무것도 안 지움)
    python manage.py purge_trash --yes    ← 실제로 지움 (DB 줄 + 사진 파일 · 되돌릴 수 없음)

- 보관 일수는 views.TRASH_KEEP_DAYS 하나만 씀 (화면 안내 '30일 보관' 과 같은 값 · 바꿀 땐 거기만)
- 출력은 장수만 (사진 이름 · 아이 이름 · 올린 사람은 찍지 않음 · 서버 기록에 개인정보 안 남게)
- 하루 한 번 자동으로: 배포할 때 서버 예약에 걸기 (팀과 정하기)
    리눅스 cron 예)   10 3 * * *  cd /경로/mompa && python manage.py purge_trash --yes
    윈도우 작업 스케줄러: 매일 03:10 · 프로그램 python · 인수 manage.py purge_trash --yes · 시작 위치 mompa 폴더

지우는 것 (아래 TARGETS · 모델이 아직 없으면 그 줄은 건너뜀 → 월요일에 models 주석을 풀면 고칠 것 없이 바로 동작)
  - 사진 Photo: 파일 image · thumbnail → 같이 지워짐 PhotoTag · 비워짐 PhotoGroup.best_photo · FirstMoment.photo
  - 알레르기 검사 AllergyTest: 파일 masked_file (가린 사본) → 같이 지워짐 AllergyResult · 비워짐 ExcludedFood.source_test (쉬는 재료는 남음)
  - 반응 기록 Reaction: 파일 photo → 비워짐 ExcludedFood.source_reaction (쉬는 재료는 남음)
  - 지우는 순서: 파일 먼저 → DB 줄 (DB 를 먼저 지우면 파일 경로를 잃어 파일이 서버에 남음)

✍ 직접 쓸 부분 (모델 연결 후)
  - 코드 고칠 곳 없음. models 를 켠 뒤 `python manage.py purge_trash` 로 '아직 모델 없음' 이 안 나오는지만 확인
  - 모델 이름 · 파일 칸 이름이 바뀌면 TARGETS 만 고치기
  - 테스트 예 (album/tests.py 에 추가):
        def test_purge_trash(self):
            old = Photo.objects.create(..., deleted_at=timezone.now() - timedelta(days=31))
            new = Photo.objects.create(..., deleted_at=timezone.now() - timedelta(days=3))
            call_command('purge_trash')                       # 보기만 → 그대로
            self.assertTrue(Photo.objects.filter(pk=old.pk).exists())
            call_command('purge_trash', '--yes')              # 지우기 → 오래된 것만
            self.assertFalse(Photo.objects.filter(pk=old.pk).exists())
            self.assertTrue(Photo.objects.filter(pk=new.pk).exists())
"""
from datetime import timedelta

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from album.views import TRASH_KEEP_DAYS

# (보여 줄 이름, '앱.모델', 지울 파일 칸들) — 모두 deleted_at 칸이 있는 모델
TARGETS = [
    ('사진', 'album.Photo', ('image', 'thumbnail')),
    ('알레르기 검사', 'allergy.AllergyTest', ('masked_file',)),
    ('반응 기록', 'allergy.Reaction', ('photo',)),
]


class Command(BaseCommand):
    help = f'휴지통에서 {TRASH_KEEP_DAYS}일이 지난 사진 · 검사 · 반응 기록을 완전히 지움 (--yes 가 없으면 보기만)'

    def add_arguments(self, parser):
        parser.add_argument('--yes', action='store_true', help='실제로 지움 (없으면 몇 개인지 보기만)')

    def handle(self, *args, **options):
        limit = timezone.now() - timedelta(days=TRASH_KEEP_DAYS)   # 이 시각보다 먼저 휴지통에 간 것
        for label, model_name, file_fields in TARGETS:
            try:
                model = apps.get_model(model_name)
            except LookupError:
                self.stdout.write(f'{label}: 아직 모델 없음 (건너뜀)')   # 모델 연결 전 (지금)
                continue
            rows = model.objects.filter(deleted_at__isnull=False, deleted_at__lte=limit)
            count = rows.count()
            if not options['yes']:
                self.stdout.write(f'{label}: 지울 것 {count}개 (보관 {TRASH_KEEP_DAYS}일 지남) · 실제로 지우려면 --yes')
                continue
            done = 0
            for row in rows.iterator():      # 많아도 메모리 적게
                for name in file_fields:     # 파일 먼저 · save=False: 지울 줄이라 다시 저장 안 함
                    f = getattr(row, name)
                    if f:
                        f.delete(save=False)
                with transaction.atomic():
                    row.delete()             # 연결된 줄은 models 의 on_delete 대로 (위 설명)
                done += 1
            self.stdout.write(self.style.SUCCESS(f'{label}: {done}개를 완전히 지웠어요 (보관 {TRASH_KEEP_DAYS}일 지남)'))
