from django.shortcuts import get_object_or_404
from django.http import Http404
from .models import Child

# 로그인 회원의 아이 목록 및 선택한 아이 조회
def get_selected_child(request, member_id):
    children = Child.objects.filter(member_id=member_id).order_by('created_at', 'child_id')
    child_id = request.GET.get('child_id')

    if child_id:
        try:
            child_id = int(child_id)
        except ValueError:
            raise Http404

        child = get_object_or_404(children, child_id=child_id)
    else:
        child = children.filter(child_id=request.session.get('selected_child_id')).first()

        if not child:
            child = children.first()

    if child:
        request.session['selected_child_id'] = child.child_id
    else:
        request.session.pop('selected_child_id', None)

    return children, child      #children : 해당 회원의 전체 아이 목록 / child : 현재 선택된 아이