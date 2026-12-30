"""사진 담기 저장 · 뒤에서 검사 · 하루 묶기 (12/29 DB 연결 ① · 혼자 판 표 기준: AI 동의 · 베스트 기준 = FamilyGroup)

① 올릴 때 (요청 안 · 빠름)  save_upload()   → GPS 지운 사본 · 512px 사본 · 지문 · 찍은 시간 → Photo(review_status='checking')
② 뒤에서 (사진마다 1~2초)   inspect_photo() → 검사 결과(통과 / 확인 필요 + 이유) · 선명도 · 얼굴 점수 · 장면 태그
③ 뒤에서 (아이 + 날짜마다) regroup_day()   → 비슷한 사진 묶음 · 베스트 컷 (부모가 직접 고른 묶음은 그대로)

- 뒤에서 돌리기: 서버 안 스레드 하나가 줄(queue)을 차례로 처리 (알레르기 OCR 과 같은 간단한 방식)
    한계: 서버 프로세스가 하나일 때만 · 서버를 끄면 남은 일은 멈춤 → python manage.py album_recheck 로 다시
- AI 패키지가 없는 PC (12/28 결정): 장면 분류(목욕 찾기)를 못 하면 검사하지 않고 'checking' 그대로
    → 부모에게만 보이고 가족에게는 안 보임 (목욕 사진이 검사 없이 공유되지 않게) · 설치 뒤 album_recheck
- 모두 우리 서버에서만 계산 · 사진으로 학습하지 않음 · 원본은 저장하지 않음 (GPS · 기기 정보 지운 사본만)
"""
import hashlib
import io
import logging
import queue
import threading
from datetime import datetime

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import close_old_connections, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

UPLOAD_TYPES = ('image/jpeg', 'image/png', 'image/heic', 'image/heif')
UPLOAD_EXTS = ('.jpg', '.jpeg', '.png', '.heic', '.heif')
UPLOAD_MAX_MB = 10
UPLOAD_MAX_COUNT = 30          # JS 가 꺼진 브라우저에서 한 번에 받는 장수 (JS 는 한 장씩)
THUMB_SIDE = 512


# ── ① 올릴 때 ───────────────────────────────────
def prepare_light(data):
    """opencv 가 없는 PC 용 (pipeline.prepare 와 같은 모양 · 사진 지문 dhash 만 빈 값) · 못 읽으면 None"""
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 50_000_000:
                return None
            ex = im.getexif()
            raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)        # 찍은 시간 (DateTimeOriginal → DateTime)
            full = ImageOps.exif_transpose(im).convert('RGB')
    except Exception:
        return None
    try:
        taken = datetime.strptime(str(raw).strip(), '%Y:%m:%d %H:%M:%S') if raw else None
    except ValueError:
        taken = None

    def jpeg(img):
        out = io.BytesIO()
        img.save(out, 'JPEG', quality=90)                               # exif 를 안 넘기면 모두 빠짐
        return out.getvalue()
    thumb = full.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE))
    return {'file_hash': hashlib.sha256(data).hexdigest(), 'dhash': '', 'taken_at': taken,
            'image_bytes': jpeg(full), 'thumb_bytes': jpeg(thumb)}


def heic_on():
    """heic(아이폰 사진) 읽기 켜기 · pillow-heif 가 없으면 heic 는 '사진을 읽지 못했어요' (requirements-ai.txt)"""
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass


def prepare(data):
    """사진 bytes → Photo 칸 값 + 사본 (album/ml/pipeline.prepare · opencv 가 없으면 prepare_light)"""
    heic_on()
    try:
        from .ml import pipeline
    except ImportError:
        return prepare_light(data)
    return pipeline.prepare(data)


def check_file(f):
    """올린 파일 한 장 검사 → 안내 문구 또는 '' (브라우저 검사와 같은 규칙을 서버에서도 한 번 더)
    heic 는 브라우저마다 형식 이름이 달라(빈 값 등) 확장자로도 봄 · 실제로 사진인지는 prepare 가 열어 보고 판단"""
    name = (f.name or '').lower()
    if f.content_type not in UPLOAD_TYPES and not name.endswith(UPLOAD_EXTS):
        return 'jpg · png · heic 사진만 올릴 수 있어요'
    if f.size > UPLOAD_MAX_MB * 1024 * 1024:
        return f'한 장에 {UPLOAD_MAX_MB}MB 까지 올릴 수 있어요'
    return ''


def save_upload(acc, f, visibility):
    """사진 한 장 저장 → ('done' | 'dup' | 'fail', 안내 문구, Photo 또는 None)
    visibility: 부모가 고른 공개 범위 · 가족이 올리면 그 가족의 쪽(친가 · 외가)으로 자동"""
    from .models import Photo
    msg = check_file(f)
    if msg:
        return 'fail', msg, None
    got = prepare(f.read())
    if got is None:
        return 'fail', '사진을 읽지 못했어요', None
    if Photo.objects.filter(child=acc.child, file_hash=got['file_hash'], deleted_at=None).exists():
        return 'dup', '이미 있는 사진이에요', None
    if not acc.is_parent:
        visibility = acc.side if acc.side in ('paternal', 'maternal') else 'family'
    elif visibility not in dict(Photo.VISIBILITY_CHOICES):
        visibility = 'family'
    taken = got['taken_at']
    photo = Photo(child=acc.child, uploader=acc.me, visibility=visibility, review_status='checking',
                  file_hash=got['file_hash'], dhash=got['dhash'],
                  taken_at=timezone.make_aware(taken) if taken and timezone.is_naive(taken) else taken)
    photo.image.save(f'{photo.public_id}.jpg', ContentFile(got['image_bytes']), save=False)   # GPS 지운 사본
    photo.thumbnail.save(f'{photo.public_id}.jpg', ContentFile(got['thumb_bytes']), save=False)
    photo.save()
    enqueue(process_photo, photo.pk)
    return 'done', '', photo


# ── 뒤에서 돌리기 (서버 안 스레드 하나 · 줄 세우기) ──────────────
_jobs = queue.Queue()
_worker = None
_worker_lock = threading.Lock()


def enqueue(fn, *args):
    """뒤에서 할 일 넣기 · settings.ALBUM_JOBS_SYNC=True 면 바로 실행 (테스트 · 관리 명령)"""
    if getattr(settings, 'ALBUM_JOBS_SYNC', False):
        fn(*args)
        return
    global _worker
    _jobs.put((fn, args))
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name='album-jobs', daemon=True)
            _worker.start()


def _run():
    while True:
        fn, args = _jobs.get()
        close_old_connections()
        try:
            fn(*args)
        except Exception:
            logger.exception('앨범 뒤쪽 작업 실패')          # 사진 내용은 로그에 남기지 않음
        finally:
            close_old_connections()
            _jobs.task_done()


# ── ② 검사 ─────────────────────────────────────
def can_inspect():
    """목욕 찾기(장면 분류)까지 할 수 있는지 — 못 하면 검사하지 않고 'checking' 그대로 (12/28 결정)"""
    try:
        from .ml import scene
        return scene.available()
    except ImportError:                                     # opencv · torch 가 없는 PC
        return False


def inspect_photo(photo):
    """사진 한 장 검사 → Photo 칸 · 장면 태그 저장 (AI 가 지우거나 막지 않음 · 걸리면 A08 에서 부모에게 물어봄)"""
    from .ml import pipeline
    from .models import PhotoTag
    with photo.image.open('rb') as fh:
        r = pipeline.inspect(fh.read())
    photo.review_status, photo.review_reason = r['review_status'], r['review_reason']
    photo.face_score, photo.sharpness = r['face_score'], r['sharpness']
    photo.save(update_fields=['review_status', 'review_reason', 'face_score', 'sharpness'])
    if r['scene']:                                          # 집 · 외출 = 장소 / 그 밖(식사 · 놀이 · 잠 · 목욕) = 활동
        kind = 'place' if r['scene'] in ('home', 'out') else 'activity'
        if not PhotoTag.objects.filter(photo=photo, kind=kind, is_auto=False).exists():   # 부모가 고친 태그는 그대로
            PhotoTag.objects.update_or_create(photo=photo, kind=kind, is_auto=True,
                                              defaults={'code': r['scene'], 'confidence': r['scene_conf']})


def process_photo(photo_pk):
    """뒤쪽 일 하나: 검사(할 수 있으면) → 그날 다시 묶기"""
    from .models import Photo
    photo = Photo.objects.filter(pk=photo_pk, deleted_at=None).select_related('child').first()
    if photo is None:
        return
    if photo.review_status == 'checking' and can_inspect():
        inspect_photo(photo)
    regroup_day(photo.child, photo_day(photo))


def photo_day(photo):
    """사진이 보이는 날 (찍은 날 · 없으면 올린 날) — DB 시간은 UTC 라 한국 날짜로 바꿈"""
    return timezone.localtime(photo.shown_date()).date()


def day_photos(child, day):
    """그 아이 · 그날 사진 (휴지통 빼고)"""
    from .models import Photo
    return [p for p in Photo.objects.filter(child=child, deleted_at=None).order_by('taken_at', 'uploaded_at')
            if photo_day(p) == day]


# ── ③ 하루 묶기 · 베스트 컷 ────────────────────────
def can_group():
    try:
        from .ml import pipeline   # noqa: F401  (opencv 가 있어야 묶기 · 얼굴 · 선명도 계산)
        return True
    except ImportError:
        return False


def regroup_day(child, day):
    """그날 사진을 다시 묶음
    - 부모가 직접 고른 묶음(is_user_pick=True)은 그대로 (그 사진은 다시 묶지 않음)
    - 나머지 자동 묶음은 지우고 새로 · AI 를 못 쓰는 PC 면 시간 순 한 묶음 (베스트 = 첫 사진)
    - 1 · 2등이 비슷하면 선정 이유 한 줄 (동의 + 통과한 사진만 밖으로 · 아니면 규칙 문장 · album/ml/reason.py)"""
    from .access import family_group
    from .models import Photo, PhotoGroup
    photos = day_photos(child, day)
    kept = set(PhotoGroup.objects.filter(child=child, group_date=day, is_user_pick=True).values_list('pk', flat=True))
    free = [p for p in photos if p.photo_group_id not in kept]
    group = family_group(child)
    if can_group() and free:
        from .ml import detail, pipeline
        groups = pipeline.group_day([{'key': str(p.public_id), 'data': p.image.path, 'taken_at': p.taken_at}
                                     for p in free], weights=detail.weights_for(group.bestcut_moments or None))
    else:
        groups = [{'keys': [str(p.public_id) for p in free], 'best': str(free[0].public_id), 'close': False,
                   'second': None, 'scores': {}}] if free else []
    by_key = {str(p.public_id): p for p in free}
    with transaction.atomic():
        PhotoGroup.objects.filter(child=child, group_date=day, is_user_pick=False).delete()   # 사진의 묶음은 SET_NULL
        for g in groups:
            for k, s in g.get('scores', {}).items():        # 세부 점수 저장 → 기준을 바꿔도 사진을 다시 안 읽음
                Photo.objects.filter(public_id=k).update(detail_scores=s.get('detail'))
            best, reason_text = by_key[g['best']], ''
            if g.get('close') and g.get('second'):
                from .ml import reason
                one = lambda k: dict(g['scores'][k], key=k, data=by_key[k].image.path,      # noqa: E731
                                     review_status=by_key[k].review_status,               # 목욕 · 검사 중 사진은
                                     review_reason=by_key[k].review_reason)               #   동의해도 밖으로 안 보냄
                r = reason.best_reason(one(g['best']), one(g['second']), consent=group.ai_photo_consent,
                                       weights=g.get('weights'))
                best, reason_text = by_key[r['best']], r['reason']
            pg = PhotoGroup.objects.create(child=child, group_date=day, best_photo=best, best_reason=reason_text)
            Photo.objects.filter(public_id__in=g['keys']).update(photo_group=pg)
    return groups
