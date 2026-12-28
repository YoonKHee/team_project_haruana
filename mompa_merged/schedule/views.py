from django.shortcuts import render, redirect
from django.utils import timezone
from child.models import Child, GrowthMeasurement
from .utils import get_checkup_events, get_vaccination_events, get_standard_rule_ids, get_product_events, get_product_rules
from .utils import INFLUENZA_RULE_ID, get_influenza_history
from django.db import IntegrityError, transaction
from datetime import date
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponseBadRequest
from member.models import Member
from .models import ScheduleRule, ChildSchedule
from django.urls import reverse
from child.utils import get_selected_child

# Create your views here.

# 유아 일정표
def child_schedule(request):
    session_id = request.session.get('session_id')

    if not session_id or not Member.objects.filter(member_id=session_id, is_active=True).exists():
        request.session.flush()
        return redirect('member:login')

    # 로그인 회원의 전체 아이 목록 및 선택된 아이 조회
    children, child = get_selected_child(request, session_id)

    # 아이별 건강 일정 조회
    schedule_events = []
    product_groups = []
    influenza_history = []

    if child:
        schedule_events = get_checkup_events(child) + get_vaccination_events(child)

        product_groups, product_events = get_product_events(child)
        schedule_events.extend(product_events)
        influenza_history = get_influenza_history(child)
        schedule_events.extend(influenza_history)

    age_days = None
    latest_height = None
    latest_weight = None

    if child:
        age_days = (timezone.localdate() - child.birth_date).days

        records = GrowthMeasurement.objects.filter(child=child).order_by('-measured_date', '-growth_id')

        latest_height = records.filter(height_cm__isnull=False).first()

        latest_weight = records.filter(weight_kg__isnull=False).first()

    context = {
        'show_sidebar': True,
        'children': children,
        'child': child,
        'age_days': age_days,
        'latest_height': latest_height,
        'latest_weight': latest_weight,
        'schedule_events': schedule_events,
        'product_groups': product_groups,
        'influenza_history': influenza_history,
        'influenza_rule_id': INFLUENZA_RULE_ID,
    }

    return render(request, 'child_schedule.html', context)


# ---------------------------------------------

# 건강 일정 완료 기록 등록, 수정 및 취소
@require_POST
def schedule_complete(request):
    session_id = request.session.get('session_id')

    # 1. 로그인 회원 확인
    if not session_id or not Member.objects.filter(member_id=session_id, is_active=True).exists():
        request.session.flush()
        return redirect('member:login')

    # 2. 전달받은 데이터 확인
    try:
        child_id = int(request.POST.get('child_id', ''))
        rule_id = int(request.POST.get('rule_id', ''))
        cancel = 'cancel_date' in request.POST
        date_field = 'cancel_date' if cancel else 'completed_date'
        completed_date = date.fromisoformat(request.POST.get(date_field, ''))
    except (ValueError, TypeError):
        return HttpResponseBadRequest('입력값을 다시 확인해주세요.')

    # 3. 로그인 회원이 관리하는 아이인지 확인
    child = get_object_or_404(Child, child_id=child_id, member_id=session_id)

    # 4. 인플루엔자는 개별 기록 번호로만 수정 및 취소
    product_fields = ('group', 'product', 'dose', 'record_id')
    if rule_id == INFLUENZA_RULE_ID:
        if any(field in request.POST for field in product_fields):
            raise Http404
        return _save_influenza(request, child, completed_date, cancel)
    if 'schedule_id' in request.POST:
        return HttpResponseBadRequest('일정 종류를 다시 확인해주세요.')

    # 일반 일정과 제품별 접종 기록의 허용 범위를 분리
    product_record = rule_id not in get_standard_rule_ids()
    if product_record:
        choice = get_product_rules().get(rule_id)
        if not choice:
            raise Http404
        rule, group, product, _, _ = choice
        if (request.POST.get('group') != group or request.POST.get('product') != product
                or request.POST.get('dose') != str(rule.round_no)):
            return HttpResponseBadRequest('접종 제품과 차수를 다시 확인해주세요.')
    else:
        if any(field in request.POST for field in product_fields):
            return HttpResponseBadRequest('일정 종류를 다시 확인해주세요.')
        rule = get_object_or_404(ScheduleRule, rule_id=rule_id, category__in=['checkup', 'dental', 'vaccination'])

    records = ChildSchedule.objects.filter(child=child, rule=rule)
    record = records.first()
    if product_record:
        record_id = request.POST.get('record_id', '')
        if record_id != (str(record.pk) if record else ''):
            return HttpResponseBadRequest('접종 기록이 변경되었습니다. 새로고침 후 다시 확인해주세요.')

    # 팝업을 열었을 때의 완료일과 일치하는 해당 아이의 기록만 취소
    if cancel:
        if not record:
            raise Http404
        deleted, _ = records.filter(pk=record.pk, completed_date=completed_date).delete()
        if not deleted:
            raise Http404
        return redirect(f"{reverse('schedule:child_schedule')}?child_id={child.pk}")

    # 5. 신규 등록 또는 기존 기록 수정
    if not record:
        record = ChildSchedule(child=child, rule=rule)

    record.completed_date = completed_date

    try:
        record.save()
    except ValidationError as error:
        return HttpResponseBadRequest(' / '.join(error.messages), content_type='text/plain; charset=utf-8')

    # 6. 제품별 기록은 해당 아이의 최신 경로를 다시 조회
    if product_record:
        return redirect(f"{reverse('schedule:child_schedule')}?child_id={child.pk}")
    return redirect('schedule:child_schedule')


# 소유권 검증을 마친 아이의 실제 접종 이력만 처리
def _save_influenza(request, child, completed_date, cancel):
    rule = get_object_or_404(ScheduleRule, pk=INFLUENZA_RULE_ID, category='annual_vaccination')
    records = ChildSchedule.objects.filter(child=child, rule=rule)
    schedule_id = request.POST.get('schedule_id', '')
    if schedule_id:
        try:
            schedule_id = int(schedule_id)
            if not 0 < schedule_id < 2**63:
                raise ValueError
        except ValueError:
            return HttpResponseBadRequest('접종 기록 번호를 확인해주세요.')
        record = get_object_or_404(records, pk=schedule_id)
    elif cancel:
        return HttpResponseBadRequest('취소할 접종 기록을 선택해주세요.')
    else:
        record = ChildSchedule(child=child, rule=rule)

    if cancel:
        deleted, _ = records.filter(pk=record.pk, completed_date=completed_date).delete()
        if not deleted:
            raise Http404
    else:
        # 같은 날짜에 다른 기록이 있는지 확인하고 동시 등록은 DB 제약조건으로 방지
        duplicate = '해당 날짜에 이미 인플루엔자 접종 기록이 있습니다.'
        if records.filter(completed_date=completed_date).exclude(pk=record.pk).exists():
            return HttpResponseBadRequest(duplicate)
        record.completed_date = completed_date
        try:
            with transaction.atomic():
                record.save(update_fields=['completed_date', 'updated_at'] if record.pk else None)
        except ValidationError as error:
            return HttpResponseBadRequest(' / '.join(error.messages), content_type='text/plain; charset=utf-8')
        except IntegrityError:
            return HttpResponseBadRequest(duplicate)
    return redirect(f"{reverse('schedule:child_schedule')}?child_id={child.pk}")
