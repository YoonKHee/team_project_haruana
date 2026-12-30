"""'검사 중'으로 남은 사진 다시 검사 + 그날 다시 묶기 (12/29 DB 연결 ①)

언제 쓰나
- AI 패키지(opencv · CLIP)를 나중에 설치했을 때 → 그동안 올린 사진은 '검사 중'(부모만 보임)으로 남아 있음
- 서버를 껐다 켜서 뒤쪽 작업이 멈췄을 때

    python manage.py album_recheck            # 검사 중 사진 전부
    python manage.py album_recheck --days 7   # 최근 7일에 올린 것만
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from album import photo_jobs


class Command(BaseCommand):
    help = "'검사 중'으로 남은 사진을 다시 검사하고 그날 사진을 다시 묶어요"

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, help='최근 N일에 올린 사진만')

    def handle(self, *args, **opts):
        from album.models import Photo
        qs = Photo.objects.filter(review_status='checking', deleted_at=None).select_related('child')
        if opts.get('days'):
            qs = qs.filter(uploaded_at__gte=timezone.now() - timedelta(days=opts['days']))
        if not photo_jobs.can_inspect():
            self.stdout.write(f"AI 패키지(opencv · CLIP)가 없어서 검사하지 못해요 · 검사 중 {qs.count()}장은 그대로 "
                              "(부모만 보임) · requirements-ai.txt 설치 후 다시 실행해 주세요")
            return
        days, done = set(), 0
        for photo in qs.iterator():
            photo_jobs.inspect_photo(photo)
            days.add((photo.child, photo_jobs.photo_day(photo)))
            done += 1
        for child, day in days:                        # 사진마다가 아니라 아이 + 날짜마다 한 번
            photo_jobs.regroup_day(child, day)
        self.stdout.write(f'다시 검사 {done}장 · 다시 묶은 날 {len(days)}일')
