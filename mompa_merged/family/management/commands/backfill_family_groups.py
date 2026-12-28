from django.core.management.base import BaseCommand
from django.db import transaction

from child.models import Child
from family.utils import ensure_family_group


class Command(BaseCommand):
    help = '가족 그룹이 없는 기존 아이에게만 기본 그룹을 생성합니다.'

    @transaction.atomic
    def handle(self, *args, **options):
        # 도중에 오류가 발생하면 이번 실행에서 생성한 그룹을 모두 되돌립니다.
        children = Child.objects.filter(family_group__isnull=True).order_by('child_id')
        count = 0
        for child in children:
            _, created = ensure_family_group(child)
            if created:
                count += 1
        self.stdout.write(f'가족 그룹 생성 {count}건')
