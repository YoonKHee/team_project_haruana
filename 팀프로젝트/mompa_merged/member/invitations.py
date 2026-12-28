"""가족 앱의 초대 확인, 승인 대기 등록, 접근 권한 조회를 한 곳에서 연결합니다."""
from django.conf import settings
from django.utils.module_loading import import_string


class InvalidInvite(Exception):
    pass


def _backend():
    path = getattr(settings, 'FAMILY_INVITE_BACKEND', None)
    return import_string(path)() if path else None


def is_connected():
    return bool(getattr(settings, 'FAMILY_INVITE_BACKEND', None))


def is_valid(code):
    backend = _backend()
    return backend is not None and backend.is_valid(code)


def request_access(member, code, relation):
    # 가족 앱에서 초대를 다시 검사하고 (회원, 아이)별 대기 관계를 한 번만 저장합니다.
    backend = _backend()
    if not backend or not backend.create_pending(member, code, relation):
        raise InvalidInvite


def can_access_child(request, child_id):
    member_id = request.session.get('session_id')
    backend = _backend()
    return bool(member_id and backend and backend.is_approved(member_id, child_id))
