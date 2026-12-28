"""통합(임시 · 12/28): 지금 기록할 아이 — 로그인 회원(session_id)이 고른 아이

- 내 아이: child.utils.get_selected_child 와 같은 순서 (세션 selected_child_id → 첫째)
- 가족은 아직 안 됨: family 표엔 '보기' 권한(perm_record_view)만 있고 '쓰기' 권한이 없음
  → 저장 · 삭제까지 열리지 않게 임시로 내 아이만 (확정할 때 나은철 · 이소윤 님과 정하기)
- 못 찾으면 None (뷰가 404 · '아이 정보를 찾을 수 없습니다')
"""
from django.core.exceptions import ValidationError
from child.models import Child


def current_child(request):
    member_id = request.session.get('session_id')
    if not member_id:
        return None
    try:
        mine = Child.objects.filter(member_id=member_id)
        picked = request.session.get('selected_child_id')
        child = mine.filter(child_id=picked).first() if picked else None
        return child or mine.order_by('created_at', 'child_id').first()
    except (ValueError, TypeError, ValidationError):   # 세션 값 모양이 틀림
        return None
