from django.core.exceptions import ValidationError
from django.db import models
from child.models import Child
from member.models import Member


# 1. 가족 그룹
class FamilyGroup(models.Model):
    group_id = models.BigAutoField(primary_key=True)
    child = models.OneToOneField(Child, on_delete=models.PROTECT, related_name='family_group', verbose_name='공유 대상 아이')
    owner = models.ForeignKey(Member, on_delete=models.PROTECT, related_name='owned_family_groups', verbose_name='그룹 소유 회원')
    name = models.CharField('그룹 이름', max_length=50)
    created_at = models.DateTimeField('그룹 생성 일시', auto_now_add=True)

    class Meta:
        db_table = 'family_group'
        verbose_name = verbose_name_plural = '가족 그룹'

    def clean(self):
        # 그룹의 소유자는 해당 아이를 등록한 회원으로 제한합니다.
        if self.child_id and self.owner_id and Child.objects.filter(pk=self.child_id).exclude(member_id=self.owner_id).exists():
            raise ValidationError({'owner': '아이를 등록한 회원만 가족 그룹을 생성할 수 있습니다.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


# 2. 가족 참여자 및 접근 권한
class FamilyMember(models.Model):
    STATUSES = [('pending', '승인 대기'), ('approved', '승인'), ('rejected', '거절'), ('removed', '내보냄')]

    fm_id = models.BigAutoField(primary_key=True)
    group = models.ForeignKey(FamilyGroup, on_delete=models.PROTECT, related_name='memberships', verbose_name='가족 그룹')
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name='family_memberships', verbose_name='참여 회원')
    relation = models.CharField('아이와의 관계', max_length=20)
    status = models.CharField('참여 상태', max_length=10, choices=STATUSES, default='pending')
    perm_album_view = models.BooleanField('앨범 조회 권한', default=False)
    perm_album_upload = models.BooleanField('앨범 업로드 권한', default=False)
    perm_record_view = models.BooleanField('육아 기록 조회 권한', default=False)
    perm_allergy_view = models.BooleanField('알레르기 정보 조회 권한', default=False)
    joined_at = models.DateTimeField('참여 일시', auto_now_add=True)
    approved_at = models.DateTimeField('승인 일시', null=True, blank=True)
    last_seen_at = models.DateTimeField('최근 확인 일시', null=True, blank=True)

    class Meta:
        db_table = 'family_member'
        verbose_name = verbose_name_plural = '가족 참여자'
        constraints = [
            # 같은 그룹에 같은 회원의 참여 기록을 중복 저장하지 않습니다.
            models.UniqueConstraint(fields=['group', 'member'], name='family_unique_membership'),
            models.CheckConstraint(condition=models.Q(status__in=['pending', 'approved', 'rejected', 'removed']), name='family_status_valid'),
            # 승인 상태에는 승인 일시가 필요합니다.
            models.CheckConstraint(condition=(~models.Q(status='approved') | models.Q(approved_at__isnull=False)), name='family_approved_has_date'),
            # 승인되지 않은 참여자에게 권한을 부여하지 않습니다.
            models.CheckConstraint(condition=(models.Q(status='approved') | models.Q(perm_album_view=False, perm_album_upload=False, perm_record_view=False, perm_allergy_view=False)), name='family_permissions_require_approval'),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.group_id} / {self.member_id} ({self.status})'


# 3. 가족 초대코드 (원문은 저장하지 않습니다.)
class InviteCode(models.Model):
    code_id = models.BigAutoField(primary_key=True)
    group = models.ForeignKey(FamilyGroup, on_delete=models.PROTECT, related_name='invite_codes', verbose_name='초대 대상 그룹')
    code_hash = models.CharField('초대코드 해시', max_length=128, unique=True)
    # 만료일을 비워 두면 활성 상태인 동안 같은 코드를 재사용할 수 있습니다.
    expires_at = models.DateTimeField('초대코드 만료 일시', null=True, blank=True)
    is_active = models.BooleanField('초대코드 활성 여부', default=False)
    created_at = models.DateTimeField('생성 일시', auto_now_add=True)

    class Meta:
        db_table = 'invite_code'
        verbose_name = verbose_name_plural = '초대코드'
        constraints = [
            # 새 코드를 활성화하려면 기존 활성 코드를 먼저 비활성화해야 합니다.
            models.UniqueConstraint(fields=['group'], condition=models.Q(is_active=True), name='family_one_active_invite'),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        # 코드 해시를 화면에 노출하지 않습니다.
        return f'초대코드 {self.code_id}'
