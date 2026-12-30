"""앨범 화면 공통: 로그인 회원 · 고른 아이 · 부모 / 가족 권한 · 볼 수 있는 사진 (12/29 DB 연결 ①)

- 회원: 이소윤 님 member 앱 로그인 → request.session['session_id'] = Member UUID (request.user 안 씀)
- 부모: 아이를 등록한 회원 (Child.member) — 알레르기와 같은 기준 (12/28 결정)
- 가족: album.FamilyMember 가 승인(status='ok')이고 perm_album_view=True 인 회원
    · 검사를 통과한 사진(review_status='pass')만 · 공개 범위가 '가족 모두' 또는 내 쪽(친가 · 외가)인 사진만
    · 올리기는 perm_album_upload=True 일 때만
- 아이 고르기: 내 아이(child.utils.get_selected_child) 가 먼저 · 내 아이가 없으면 가족으로 볼 수 있는 아이
- 혼자 판엔 로그인 · 아이 등록 화면이 없음 → 알레르기의 시연 계정 들어가기로 (팀 저장소에 합치면 팀 화면으로 저절로)
"""
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect

from allergy.access import child_register_url, current_member, login_url   # 같은 로그인 · 같은 주소 규칙


def family_group(child):
    """아이의 가족 그룹 (없으면 만듦 · 주인 = 아이를 등록한 부모) — AI 동의 · 베스트 기준이 여기 있음"""
    from .models import FamilyGroup
    group, _ = FamilyGroup.objects.get_or_create(
        child=child, defaults={'owner_id': child.member_id, 'name': f'{child.name}네 가족'})
    return group


def family_memberships(me):
    """내가 가족으로 승인받아 앨범을 볼 수 있는 그룹들 (아이 · 그룹 같이)"""
    from .models import FamilyMember
    return (FamilyMember.objects.filter(member=me, status='ok', perm_album_view=True)
            .select_related('group__child'))


@dataclass
class AlbumAccess:
    """앨범 화면이 쓰는 값 묶음 — me(회원) · child(아이) · role('parent' | 'family') · membership(가족일 때)"""
    me: object
    child: object
    role: str
    membership: object = None

    @property
    def is_parent(self):
        return self.role == 'parent'

    @property
    def side(self):
        """가족의 쪽 (paternal · maternal · '') — '그 외'(other)는 '가족 모두' 사진만"""
        side = getattr(self.membership, 'side', '') if self.membership else ''
        return side if side in ('paternal', 'maternal') else ''

    @property
    def can_upload(self):
        return self.is_parent or bool(self.membership and self.membership.perm_album_upload)


def album_access(request):
    """화면 맨 앞에서 부름 → (AlbumAccess, None) 또는 (None, 돌려보낼 응답)
    - 로그인 안 함 → 로그인 화면 (혼자 판: 시연 계정 들어가기)
    - 내 아이도, 가족으로 볼 아이도 없음 → 아이 등록 화면
    - ?child_id= 가 볼 수 없는 아이 → 404"""
    from child.utils import get_selected_child
    me = current_member(request)
    if me is None:
        from urllib.parse import urlencode
        return None, redirect(f"{login_url()}?{urlencode({'next': request.get_full_path()})}")   # 들어간 뒤 이 화면으로
    raw = request.GET.get('child_id')
    fams = list(family_memberships(me))
    fam = next((fm for fm in fams if raw and str(fm.group.child_id) == raw), None)
    if fam is not None:                                               # 가족으로 보는 아이를 고름
        request.session['album_family_child_id'] = fam.group.child_id
        seen(fam)
        return AlbumAccess(me, fam.group.child, 'family', fam), None
    _, child = get_selected_child(request, me.member_id)             # 내 아이가 아닌 child_id 면 여기서 404
    if child is not None:
        return AlbumAccess(me, child, 'parent'), None
    if fams:                                                          # 내 아이가 없고 가족으로 볼 아이만
        chosen = request.session.get('album_family_child_id')
        fm = next((f for f in fams if f.group.child_id == chosen), fams[0])
        seen(fm)
        return AlbumAccess(me, fm.group.child, 'family', fm), None
    from .models import FamilyMember
    if FamilyMember.objects.filter(member=me).exclude(status='out').exists():
        return None, redirect('album:wait')                           # 승인 대기 · 거절 · 앨범 보기 꺼짐 → A09 안내
    return None, redirect(child_register_url())


def seen(fm):
    """가족이 앨범을 본 시각 (A05 '마지막 방문') · 10분에 한 번만 저장"""
    from datetime import timedelta
    from django.utils import timezone
    now = timezone.now()
    if fm.last_seen_at is None or now - fm.last_seen_at > timedelta(minutes=10):
        fm.last_seen_at = now
        fm.save(update_fields=['last_seen_at'])


def parent_required(acc):
    """부모만 쓰는 버튼 · 화면 (가족이면 404 — 있는지조차 알리지 않음)"""
    if acc is None or not acc.is_parent:
        raise Http404


def visible_photos(acc):
    """이 사람이 볼 수 있는 사진 (휴지통 빼고)
    부모 = 전부 (검사 중 · 확인 필요 · 나만 보기 포함) / 가족 = 통과 + (가족 모두 · 내 쪽)"""
    from .models import Photo
    qs = Photo.objects.filter(child=acc.child, deleted_at=None)
    if acc.is_parent:
        return qs
    scopes = ['family'] + ([acc.side] if acc.side else [])
    return qs.filter(review_status='pass', visibility__in=scopes)


def photo_for(request, public_id):
    """사진 주소(public_id) → (사진, AlbumAccess) · 볼 수 없으면 404 (다른 집 · 검사 중 사진을 가족이 열 때 등)
    고른 아이와 상관없이: 내 아이 사진이면 부모로, 승인된 가족 아이 사진이면 가족 규칙으로"""
    from .models import Photo
    me = current_member(request)
    if me is None:
        raise Http404
    try:
        photo = Photo.objects.select_related('child').filter(public_id=public_id, deleted_at=None).first()
    except ValidationError:
        photo = None
    if photo is None:
        raise Http404
    if photo.child.member_id == me.member_id:
        return photo, AlbumAccess(me, photo.child, 'parent')
    fm = next((f for f in family_memberships(me) if f.group.child_id == photo.child_id), None)
    if fm is None:
        raise Http404
    acc = AlbumAccess(me, photo.child, 'family', fm)
    if not visible_photos(acc).filter(pk=photo.pk).exists():
        raise Http404
    return photo, acc
