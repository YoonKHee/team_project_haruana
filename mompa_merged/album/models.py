from django.db import models
from datetime import timedelta
from django.utils import timezone
import uuid 

# ─────────────────────────────────────────────
# 통합(임시 · 12/28): 가족 표(FamilyGroup · FamilyMember · InviteCode)는 이소윤 님 family 앱 것을 씀
#   (같은 표 이름 family_group · family_member · invite_code 를 두 앱이 만들면 migrate 가 깨짐)
#   family 표에 없는 앨범 전용 칸만 아래 두 표에 둠 (family 앱은 고치지 않음 · 칸 추가는 이소윤 님께 요청)
# ─────────────────────────────────────────────
class AlbumSetting(models.Model):
    """가족 그룹(아이) 하나에 한 줄: 사진 AI 검사 동의 · 베스트 컷 기준 (전: album.FamilyGroup 칸)"""
    group = models.OneToOneField('family.FamilyGroup', on_delete=models.CASCADE, related_name='album_setting')
    # 사진 AI 검사 동의 (베스트 컷 선정 이유 · 통과한 사진 2장 512px 사본을 GPT 로 · 12/24)
    ai_photo_consent = models.BooleanField(default=False)
    ai_photo_consent_at = models.DateTimeField(null=True, blank=True)
    bestcut_moments = models.JSONField(default=list, blank=True)   # 베스트 고르는 기준 (보고 싶은 순간 · 누른 순서 · 최대 3 · album/ml/moments.py)

    class Meta:
        db_table = 'album_setting'

    @classmethod
    def of_child(cls, child):
        """아이의 앨범 설정 (가족 그룹이 없으면 만듦 · family.utils.ensure_family_group)"""
        from family.utils import ensure_family_group
        group, _ = ensure_family_group(child)
        return cls.objects.get_or_create(group=group)[0]


class AlbumMemberInfo(models.Model):
    """가족 구성원 한 명에 한 줄: 주소용 UUID · 친가/외가 (전: album.FamilyMember 칸 · family 표에 없음)"""
    SIDE_CHOICES = [('paternal', '친가'), ('maternal', '외가'), ('other', '그 외')]   # 12/22
    member = models.OneToOneField('family.FamilyMember', on_delete=models.CASCADE, related_name='album_info')
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)   # 주소에 쓰는 번호 (A05 · 12/24)
    side = models.CharField(max_length=10, choices=SIDE_CHOICES, default='other')   # 관계로 자동 · 부모가 A05 에서 고침

    class Meta:
        db_table = 'album_member_info'



# ----------------------------------------------------
# 비슷한 사진 묶음(photo_group)
# - KMeams DBSCAN 으로 묶은 결과(ALB-012)
# - 묶음머다 베스트 컷 1장(ALB-013)
#-----------------------------------------------------
class PhotoGroup(models.Model):
    pgroup_id = models.BigAutoField(primary_key=True)

    # 어느 아이의 사진 묶음 인지
    child = models.ForeignKey(
        'child.Child',   # 이소윤 님 child 앱 (12/24)
        on_delete=models.CASCADE,
        related_name='photo_groups',) # child.photo_groups.all()

    # 묶음 날짜 (하루 단위로 묶음)
    group_date = models.DateField()

    # 베스트 컷(자동 선정, 계산 전에는 비어있음)
    best_photo = models.ForeignKey(
        'Photo',
        on_delete=models.SET_NULL, # 베스트컷 사진이 지워지면 비워둠(묶음은 남김)
        null=True, blank=True,
        related_name='+' #  사진쪽에서 거꾸로 조회할 일 없음
    )

    # 부모가 직접 골랐는지(True면 다음 계산 때도 유지)
    is_user_pick = models.BooleanField(default=False)

    # 선정 이유 (로컬 규칙 문장 · GPT 는 동의 + ALBUM_REASON_GPT 켤 때만)
    best_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = 'photo_group'

    def __str__(self):
        return f'{self.group_date} 묶음 #{self.pgroup_id}'


#---------------------------------------------------------------
# 사진(photo)
# - 업로드 아기 사진 1장 = 한줄
# - 검사 통과 + 가족 공개 일때만 가족에게 보임(ALB-005, ALB-023)
# - 삭제하면 휴지통에 30일 보관 (값은 views TRASH_KEEP_DAYS · 12/22)(ALB-007)
#---------------------------------------------------------------

class Photo(models.Model):
    # 검사 상태
    REVIEW_CHOICES = [
        ('checking','검사 중'), # 올린 직후(부모에게만 보임)
        ('pass','통과'), # 가족에게 공개 가능
        ('flagged','확인 필요'), # A08 확인이 필요한 사진으로 감
    ]
    # 공개범위
    VISIBILITY_CHOICES = [          # 12/22 친가 · 외가
        ('family', '가족 모두'),
        ('paternal', '친가만'),
        ('maternal', '외가만'),
        ('private', '나만 보기'),
    ]

    photo_id = models.BigAutoField(primary_key=True)

    # 주소에 쓰는 무작위 번호 (자동 번호는 밖에 보이지 않게)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    # 어느 아이의 사진인지
    child = models.ForeignKey(
        'child.Child',   # 이소윤 님 child 앱 (12/24)
        on_delete=models.CASCADE,
        related_name='photos', #child.photo.all()
    )

    # 올린 회원(부모 또는 올리기 권한이 있는 가족)
    uploader = models.ForeignKey(
        'member.Member',   # 이소윤 님 member 앱 (12/24)
        on_delete=models.SET_NULL, null=True, blank=True,  # 올린 가족이 탈퇴해도 사진은 남김 (사진은 아이 것 · 12/21)
        related_name='uploaded_photos', # member.uploaded_photos.all()
    )


    # 사진파일 / 썸네일 (둘다 GPS 지운 뒤 저장)
    image = models.ImageField(upload_to='photo/')
    thumbnail = models.ImageField(upload_to='photo/thumb/',null=True, blank=True) # 512px 사본

    # 날짜 
    taken_at = models.DateTimeField(null=True, blank=True) # EXIF 활영일 (없으면 비움)
    uploaded_at = models.DateTimeField(auto_now_add= True) # 업로드일 (자동)

    # 비슷한 사진 묶음 (베스트 컷 계산 후 채음)
    photo_group = models.ForeignKey(
        'PhotoGroup',
        on_delete=models.SET_NULL, # 묶음이 지워져도 사진은 남김
        null=True, blank=True,
        related_name='photos'     # photo_group.photos.all()
    )

    # 베스트컷 계산용 값 (화면에 표시 안 함)
    sharpness = models.FloatField(null=True, blank=True) # 선명도 ( 라플라시안 분산 )
    face_score = models.FloatField(null=True, blank=True)  # 얼굴점수
    detail_scores = models.JSONField(null=True, blank=True)   # 베스트 컷 세부 점수 (album/ml/detail.py · 기준을 바꿔도 사진을 다시 안 읽음)
    feature_file = models.CharField(max_length=200, blank=True) # CNN특징, .npy 경로

    file_hash = models.CharField(max_length=64, db_index=True, blank=True)  # 파일 지문 예) 'a3f5…'(64자) · 완전 중복 막기
    dhash = models.CharField(max_length=16, blank=True)                      # 사진 지문 예) 'f0e1c3a2b4d59687' · 비슷한 사진 1차 비교


    # 업로드 검사
    review_status = models.CharField(max_length=10 , choices=REVIEW_CHOICES,default='checking')
    review_reason = models.CharField(max_length=100, blank=True) # 모더레이션 분류

    # 공개 범위 (기본: 가족 공개)
    visibility = models.CharField(max_length=10,choices=VISIBILITY_CHOICES, default='family')

    # 휴지통(delete_at이 있으면 휴지통에 있는 사진)
    deleted_by = models.ForeignKey(
        'member.Member',   # 이소윤 님 member 앱 (12/24)
        on_delete = models.SET_NULL, # 지운 사람이 탈퇴해도 기록만 비움
        null=True, blank=True,
        related_name = 'deleted_photos', # uploader와 이름이 겹치면 안됨
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'photo' # ERD 테이블 이름 그대로

    # 화면에 보여줄 날짜 : 촬영일이 업으면 업로드일(ALB-002)
    def shown_date(self):
        return self.taken_at or self.uploaded_at

    def __str__(self):
        return f'사진 # {self.photo_id}({self.get_review_status_display()})'



class PhotoTag(models.Model):
    KIND_CHOICES = [('place', '장소'), ('activity', '활동')]
    photo = models.ForeignKey('Photo', on_delete=models.CASCADE, related_name='tags')  # photo.tags.all()
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    code = models.CharField(max_length=20)        # 예) 'out', 'meal' · 첫 순간은 'roll_over'
    name = models.CharField(max_length=30, blank=True)  # 첫 순간 이름 예) '첫 뒤집기'
    is_auto = models.BooleanField(default=True)   # AI가 붙였으면 True, 부모가 고르면 False
    confidence = models.FloatField(null=True, blank=True)  # AI 확신도 0~1
    edited = models.BooleanField(default=False)   # 부모가 고쳤는지 (재학습용)
    class Meta:
        db_table = 'photo_tag'



class FirstMoment(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    child = models.ForeignKey('child.Child', on_delete=models.CASCADE, related_name='first_moments')  # 이소윤 님 앱 (12/24)
    photo = models.ForeignKey('Photo', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='first_moments')   # 사진 없이 남기면 비움 · 사진을 지워도 첫 순간은 남음
    name = models.CharField(max_length=20)          # 예) '첫 뒤집기'
    day = models.DateField()                        # 그 순간이 있었던 날
    memo = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey('member.Member', on_delete=models.SET_NULL, null=True,
                                   related_name='first_moments')  # 이소윤 님 앱 (12/24)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = 'first_moment'


# ─────────────────────────────────────────────
# 하루 메모 · 신문 (12/22 확정 · DB_관계도_1221.md 6번)
# ─────────────────────────────────────────────
class DayMemo(models.Model):                       # 하루 메모 (ALB-008 · A03-1 "오늘 한 줄")
    child = models.ForeignKey('child.Child', on_delete=models.CASCADE, related_name='day_memos')   # 이소윤 님 child 앱
    day = models.DateField()                       # 그날
    text = models.CharField(max_length=100)        # 한 줄 (100자)
    written_by = models.ForeignKey('member.Member', on_delete=models.SET_NULL, null=True,
                                   related_name='+')   # 마지막으로 쓴 부모
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'day_memo'
        unique_together = [('child', 'day')]       # 아이 + 날짜당 1개


class Newspaper(models.Model):                     # 오늘의 신문 (A06 부모 · A06-1 가족)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)   # 주소 · 알림 링크
    child = models.ForeignKey('child.Child', on_delete=models.CASCADE, related_name='newspapers')   # 이소윤 님 child 앱
    day = models.DateField()                       # 어느 날 신문인지
    headline = models.CharField(max_length=60)
    body = models.TextField()                      # 문단은 줄바꿈(\n)으로 구분
    photo = models.ForeignKey('Photo', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+')    # 신문 사진 (가족 공개 사진만 · 지우면 비움)
    caption = models.CharField(max_length=60, blank=True)
    draft_source = models.CharField(max_length=10, blank=True)   # 'ai' · 'template' · '' (부모가 직접 씀)
    sent_at = models.DateTimeField(null=True, blank=True)        # 비어 있음 = 초안 · 값 있음 = 가족에게 보냄
    created_by = models.ForeignKey('member.Member', on_delete=models.SET_NULL, null=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'newspaper'
        unique_together = [('child', 'day')]       # 하루 1부
        ordering = ['-day']
