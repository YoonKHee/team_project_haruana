"""가족 초대 연결부 (FAM-001 · FAM-003 · FAM-004 · 12/24)

이소윤 님 member 앱의 `member/invitations.py` 가 settings 의
    FAMILY_INVITE_BACKEND = 'album.invite_backend.FamilyInviteBackend'
를 보고 이 클래스를 불러 씀. 회원가입 화면의 '초대 코드' 칸 → 여기서 확인 · 대기 등록.

함수 3개 (member/invitations.py 가 정한 이름 그대로)
  is_valid(code)                       → 지금 쓸 수 있는 코드인지 (켜져 있고 + 만료 전)
  create_pending(member, code, relation) → 가족을 '대기(wait)' 로 등록 · 성공 True / 못 하면 False
  is_approved(member_id, child_id)     → 이 아이를 볼 수 있는 사람인지 (부모 또는 승인된 가족)

- 코드 원문은 저장 안 함 → 같은 규칙(hash_code)으로 해시해서 InviteCode.code_hash 와 비교
- 초대 코드를 만드는 화면(A05 · views.family_manage)도 꼭 hash_code() 로 저장하기

통합(임시 · 12/28): album 의 가족 표 → 이소윤 님 family 앱 표 (family.models)
  상태 wait/ok/no/out → pending/approved/rejected/removed · 승인 전 권한은 모두 False (family 표 규칙)
  초대 코드: 켜져 있고(is_active) 만료일이 비었거나 안 지남 · 친가/외가는 album.AlbumMemberInfo
"""
import hashlib
import uuid

from django.db import transaction


def normalize_code(code):
    """사람이 넣은 코드 → 비교용 모양 (앞뒤 빈칸 빼고 대문자 · 예: ' haru-7k2p-q9 ' → 'HARU-7K2P-Q9')"""
    return (code or '').strip().upper()


def hash_code(code):
    """초대 코드 → 저장 · 비교용 해시 (sha256 · 64자)"""
    return hashlib.sha256(normalize_code(code).encode('utf-8')).hexdigest()


class FamilyInviteBackend:
    def _usable(self, code):
        """쓸 수 있는 InviteCode 한 줄 또는 None"""
        from django.utils import timezone
        from family.models import InviteCode
        if not normalize_code(code):
            return None
        ic = InviteCode.objects.select_related('group').filter(code_hash=hash_code(code)).first()
        if not ic or not ic.is_active:
            return None
        return ic if ic.expires_at is None or ic.expires_at > timezone.now() else None

    def is_valid(self, code):
        return self._usable(code) is not None

    def create_pending(self, member, code, relation):
        """가족을 대기로 등록 (같은 그룹에 한 사람 한 줄 · 두 번 불러도 한 줄)
        - 이미 승인(approved) · 대기(pending) → 그대로 두고 True (승인된 사람을 대기로 되돌리지 않음)
        - 거절(rejected) · 내보냄(removed) → 새 코드로 다시 오면 대기로 (부모가 다시 승인)
        - 그룹을 만든 부모 본인 · 관계가 비어 있음 · 코드가 안 맞음 → False
        """
        from family.models import FamilyMember
        from .models import AlbumMemberInfo
        from .views import RELATION_SIDE
        relation = (relation or '').strip()[:20]
        ic = self._usable(code)
        if not ic or not relation or ic.group.owner_id == member.pk:
            return False
        side = RELATION_SIDE.get(relation, 'other')
        with transaction.atomic():
            fm = FamilyMember.objects.select_for_update().filter(group=ic.group, member=member).first()
            if fm is None:
                fm = FamilyMember.objects.create(group=ic.group, member=member, relation=relation, status='pending')
            elif fm.status in ('rejected', 'removed'):
                fm.relation, fm.status, fm.approved_at = relation, 'pending', None
                # 예전 권한은 모두 끔 (승인 전 권한 False · family 표 규칙 · 다시 승인할 때 부모가 새로 켬)
                fm.perm_album_view, fm.perm_album_upload, fm.perm_record_view, fm.perm_allergy_view = False, False, False, False
                fm.save(update_fields=['relation', 'status', 'approved_at', 'perm_album_view',
                                       'perm_album_upload', 'perm_record_view', 'perm_allergy_view'])
            else:
                return True
            info, _ = AlbumMemberInfo.objects.get_or_create(member=fm)
            if info.side != side:
                info.side = side
                info.save(update_fields=['side'])
        # ✍ 부모 알림 (이소윤 님 알림 앱이 생기면): '새 가족이 승인을 기다려요'
        return True

    def is_approved(self, member_id, child_id):
        """부모(아이 등록 회원 · 그룹 주인) 또는 승인된 가족이면 True
        ※ '이 아이에 들어올 수 있나' 만 봄 → 앨범 · 알레르기 화면은 perm_album_view 등 권한을 따로 확인 (permissions.py)"""
        from child.models import Child
        from family.models import FamilyGroup, FamilyMember
        try:
            member_id = uuid.UUID(str(member_id))      # 세션 글자 → UUID (모양이 틀리면 False)
            child_id = int(child_id)
        except (TypeError, ValueError):
            return False
        if Child.objects.filter(pk=child_id, member_id=member_id).exists():
            return True
        if FamilyGroup.objects.filter(child_id=child_id, owner_id=member_id).exists():
            return True
        return FamilyMember.objects.filter(group__child_id=child_id, member_id=member_id, status='approved').exists()
