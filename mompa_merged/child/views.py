from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from family.utils import ensure_family_group
from member.models import Member
from .forms import ChildForm, InitialGrowthForm
from .models import Child


# 두 화면에서 공통으로 로그인한 활성 회원을 확인합니다.
def _get_active_member_id(request):
    member_id = request.session.get('session_id')
    if not member_id:
        return None
    if not Member.objects.filter(pk=member_id, is_active=True).exists():
        request.session.flush()
        return None
    return member_id


# 1. 아이 등록 및 선택 사항인 최초 성장기록 저장
@require_http_methods(['GET', 'POST'])
def child_register(request):
    member_id = _get_active_member_id(request)
    if not member_id:
        return redirect('member:login')

    child = Child(member_id=member_id)
    data = request.POST if request.method == 'POST' else None
    form = ChildForm(data, request.FILES or None, instance=child)
    # 측정 항목과 날짜가 모두 비어 있으면 성장기록은 생략합니다.
    growth_form = InitialGrowthForm(data, empty_permitted=True, use_required_attribute=False)

    if request.method == 'POST':
        profile_valid = form.is_valid()
        growth_valid = growth_form.is_valid()
        if profile_valid and growth_valid:
            # 아직 아이 PK가 없어 모델에서 비교할 수 없는 출생일을 확인합니다.
            measured_date = growth_form.cleaned_data.get('measured_date')
            if measured_date and measured_date < child.birth_date:
                growth_form.add_error('measured_date', '출생일 이전에는 측정할 수 없습니다.')
            else:
                with transaction.atomic():
                    form.save()
                    if growth_form.has_changed():
                        growth_form.instance.child = child
                        growth_form.save()
                    # 그룹 생성에 실패하면 아이와 최초 성장기록도 함께 취소합니다.
                    ensure_family_group(child)
                return redirect('home:Member_id', member_id=member_id)

    children = Child.objects.filter(member_id=member_id).order_by('created_at', 'child_id')
    context = {'form': form,'growth_form': growth_form,'children': children,'member_id': member_id,}

    return render(request, 'child/child_register.html', context)


# 2. 아이 기본 정보 수정 및 새 성장기록 추가
@require_http_methods(['GET', 'POST'])
def child_update(request, child_id):
    member_id = _get_active_member_id(request)
    if not member_id:
        return redirect('member:login')

    # 다른 회원의 아이는 주소를 직접 입력해도 조회하거나 수정할 수 없습니다.
    children = Child.objects.filter(member_id=member_id).order_by('created_at', 'child_id')
    child = get_object_or_404(children, pk=child_id)

    data = request.POST if request.method == 'POST' else None
    form = ChildForm(data, request.FILES or None, instance=child)
    # 기존 측정기록을 연결하지 않아 입력할 때마다 새 행이 생성됩니다.
    growth_form = InitialGrowthForm(data, empty_permitted=True, use_required_attribute=False)

    if request.method == 'POST':
        profile_valid = form.is_valid()
        growth_valid = growth_form.is_valid()
        if profile_valid and growth_valid:
            # 생년월일도 함께 수정했다면 변경된 날짜를 기준으로 검증합니다.
            measured_date = growth_form.cleaned_data.get('measured_date')
            if measured_date and measured_date < child.birth_date:
                growth_form.add_error('measured_date', '출생일 이전에는 측정할 수 없습니다.')
            else:
                # 한쪽 저장에 실패하면 두 변경 모두 취소합니다.
                with transaction.atomic():
                    if form.has_changed():
                        form.save()
                    if growth_form.has_changed():
                        growth_form.instance.child = child
                        growth_form.save()
                return redirect('home:Member_id', member_id=member_id)

    context = {
        'form': form,
        'growth_form': growth_form,
        'children': children,
        'member_id': member_id,
    }

    return render(request, 'child/child_update.html', context)
