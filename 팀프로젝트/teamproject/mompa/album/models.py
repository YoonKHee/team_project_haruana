from django.db import models
from datetime import timedelta
from django.utils import timezone
import uuid 

# ─────────────────────────────────────────────
# 가족 구성원 (family_member)
# - 초대 코드로 들어온 가족 1명 = 한 줄
# - 부모가 승인해야 열람 시작 (FAM-004)
# - 권한 4개로 가족마다 볼 수 있는 범위를 조절 (FAM-006)
# ─────────────────────────────────────────────
class FamilyMember(models.Model):
    # 상태값: (DB에 저장되는 값, 화면에 보이는 이름)
    # DB에는 짧은 영어 값이 저장되고, 화면에는 한글 이름이 나옴
    STATUS_CHOICES = [
        ('wait', '대기'),    # 코드 입력 직후. A09 승인 대기 화면만 보임
        ('ok', '승인'),      # 부모가 승인 → 권한만큼 열람 가능
        ('no', '거절'),      # 부모가 거절
        ('out', '내보냄'),   # 승인됐다가 부모가 내보낸 경우
    ]
    SIDE_CHOICES = [('paternal', '친가'), ('maternal', '외가'), ('other', '그 외')]   # 12/22

    # 기본키(PK): 자동으로 1, 2, 3… 번호가 붙음
    fm_id = models.BigAutoField(primary_key=True)
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)   # 주소에 쓰는 번호 (A05 · 12/24)

    # 어느 가족 그룹에 속하는지 (FK → family_group)
    group = models.ForeignKey(
        'FamilyGroup',                 # 같은 파일 위쪽에 정의된 모델
        on_delete=models.CASCADE,      # 그룹이 없어지면 구성원도 삭제
        related_name='members',        # group.members.all() 로 조회
    )

    # 가족도 회원가입을 하므로 회원 테이블과 연결 (FK → member)
    member = models.ForeignKey(
        'member.Member',   # 이소윤 님 member 앱 (12/24)
        on_delete=models.CASCADE,      # 회원 탈퇴하면 구성원 정보도 삭제
        related_name='family_memberships',  # member.family_memberships.all() 로 내가 속한 그룹들 조회
    )

    # 아이와의 관계 (가입할 때 고르거나 직접 입력, FAM-003)
    relation = models.CharField(max_length=20)   # 외할머니, 이모 등
    side = models.CharField(max_length=10, choices=SIDE_CHOICES, default='other')   # 관계로 자동 · 부모가 A05 에서 고침 (12/22)

    # 승인 상태. 처음 들어오면 '대기'
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='wait')

    # 부모가 A05 가족 관리 화면에서 켜고 끔
    # 권한 4개 (앨범 보기만 True, 나머지는 부모가 켜야 함)
    perm_album_view = models.BooleanField(default=True)     # 앨범 보기
    perm_album_upload = models.BooleanField(default=False)  # 앨범에 사진 올리기 (FAM-007)
    perm_record_view = models.BooleanField(default=False)    # 생활기록 간단히 보기 (다른 팀 화면에서도 확인)
    perm_allergy_view = models.BooleanField(default=False)   # 쉬는 재료 보기 (결과지·수치는 항상 부모만)

    # 날짜 기록
    joined_at = models.DateTimeField(auto_now_add=True)          # 코드 입력한 시각 (처음 저장될 때 자동)
    approved_at = models.DateTimeField(null=True, blank=True)    # 부모가 승인한 시각 (승인 전엔 비어 있음)
    last_seen_at = models.DateTimeField(null=True, blank=True)   # 마지막으로 앨범을 본 시각 (A05 목록에 표시)

    class Meta:
        db_table = 'family_member'                 # ERD 테이블 이름 그대로
        unique_together = [('group', 'member')]    # 같은 그룹에 같은 사람 두 번 불가

    # 관리자 화면 등에서 이 객체를 글자로 보여줄 때 쓰는 이름
    # 예: "외할머니 (대기)"
    def __str__(self):
        return f'{self.relation} ({self.get_status_display()})'




#------------------------------------------------
# 가족그룹(family_group)
# 아이 1명당 가족 그룹 1개 (부모가 만듦)
# - 초대코드, 가족 구성원이 이 그룹에 연결됨
#------------------------------------------------
class FamilyGroup(models.Model):
    # 기본키(PK) : 자동번호
    group_id = models.BigAutoField(primary_key=True)

    # 어느 아이의 가족 그룹인지(아이 1명당 그룹도 1개)
    child = models.OneToOneField('child.Child',   # 이소윤 님 child 앱 (12/24)
                                on_delete= models.CASCADE, # 아이 정보가 지워지면 그룹도 삭제,
                                related_name = 'family_group',) # child.family_group으로 조회

    # 그룹을 만든 부모(FK -> member)
    owner = models.ForeignKey(
        'member.Member',   # 이소윤 님 member 앱 (12/24)
        on_delete=models.CASCADE, #  부모가 탈퇴하면 그룹도 삭제
        related_name= 'owner_groups',
    )

    # 사진 AI 검사 동의 (베스트 컷 선정 이유 · 통과한 사진 2장 512px 사본을 GPT 로 · 12/24)
    ai_photo_consent = models.BooleanField(default=False)
    ai_photo_consent_at = models.DateTimeField(null=True, blank=True)
    bestcut_moments = models.JSONField(default=list, blank=True)   # 베스트 고르는 기준 (보고 싶은 순간 · 누른 순서 · 최대 3 · album/ml/moments.py)

    # 그룹 이름 (A07 가족 참여 화면에 표시)
    name = models.CharField(max_length=50) # 예 : 하늘이네 가족

    # 만들 날 ( 처음 저장될 때 자동)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'family_group'  # ERD 테이블 이름 그대로

    def __str__(self):
        return self.name



#---------------------------------------------------
# 초대 코드 (invite_code)
# - 부모가 발급하는 가족 초대코드 (FAM-001)
# - 코드 원문은 저장하지 않고 해시값만 저장
# - 새코드를 만들면 이전 코드는 막힘 (is_active=False)
#---------------------------------------------------

# 초대 코드 기본 유효시간 : 지금부터 24시간
# (default 에 바로 계산식을 쓰면 서버 켤때 시간으로 고정돼서, 함수로 따로 만듦
def default_expires():
    return timezone.now() + timedelta(hours=24)


class InviteCode(models.Model):
    # 유효 시간 선택지 ( 화면에서 고름, 단위: 시간)
    EXPIRE_CHOICES = [
        (1, '1시간'),
        (24, '24시간'),
        (168, '7일'),
    ]

    # 기본키(PK) : 자동번호
    code_id = models.BigAutoField(primary_key=True)

    # 어느 가족 그룹의 코드인지(FK -> family_group)
    group = models.ForeignKey(
        'FamilyGroup',
        on_delete=models.CASCADE, #  그룹ㅇ이 없어지면 코드도 삭제
        related_name='invite_codes', # group.invite_codes.all()로 조회
    )

    # 코드 해시값 (원문은 발급할 때 부모 화면에 한 번만 보여줌)
    code_hash = models.CharField(max_length=128, unique=True)

    # 만료시각 (기본 24시간 뒤)
    expires_at = models.DateTimeField(default=default_expires)

    # 사용 가능 여부 (새 코드 발급하면 이전 코드는 False)
    is_active = models.BooleanField(default=True)

    # 발급한 시각(처음 저장될 때 자동)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'invite_code' 

    # 지금 쓸 수 있는 코드인지 확인(켜져있고 + 만료 전)
    def is_usable(self):
        return self.is_active and self.expires_at > timezone.now()

    def __str__(self):
        return f'{self.group.name} 초대코드 (~{self.expires_at:%m/%d %H:%M})'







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
