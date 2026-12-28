from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from django.conf import settings
from datetime import datetime

from record.models import SleepRecord,FeedingRecord,DiaperRecord
from .access import current_child   # 통합(임시 · 12/28): 공통 아이 · 가족 권한

# 수면 기록 화면
def sleep_data(request):
    return render (request,'sleep_data.html')

# 수유 기록 화면
def feeding_data(request):
    return render (request,'feeding_data.html')


#---------------------------------------------------------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------------------------------------------------------
# 수면 직접 입력 저장
def sleep_save(request):

    # 통합(임시 · 12/28): 테스트 환경 · 관리자 확인 → 로그인 회원 확인 (공통 세션 session_id)
    if not request.session.get('session_id'):
        return JsonResponse({
            'success': False,
            'message': '로그인이 필요합니다.'
        }, status=403)

    # POST 방식으로 요청을 받았을 경우
    if request.method == 'POST':

        # 1. HTML 데이터 가져오기
        start_date = request.POST.get('start_date')
        start_time = request.POST.get('start_time')

        end_date = request.POST.get('end_date')
        end_time = request.POST.get('end_time')

        memo = request.POST.get('memo', '')

        # 2. 날짜와 시간 합치기
        try:

            start_at = datetime.strptime(
                start_date + ' ' + start_time,
                '%Y-%m-%d %H:%M'
            )

            end_at = datetime.strptime(
                end_date + ' ' + end_time,
                '%Y-%m-%d %H:%M'
            )

            # 한국 시간 적용
            start_at = timezone.make_aware(start_at)
            end_at = timezone.make_aware(end_at)

        except (ValueError, TypeError):

            return JsonResponse({
                'success': False,
                'message': '날짜와 시간을 확인해 주세요.'
            }, status=400)

        # 3. 수면 시작시간과 종료시간 검사
        if start_at >= end_at:

            return JsonResponse({
                'success': False,
                'message': '종료시간은 시작시간보다 늦어야 합니다.'
            }, status=400)

        # 미래 시간 입력 방지
        if end_at > timezone.now():

            return JsonResponse({
                'success': False,
                'message': '미래 시간은 기록할 수 없습니다.'
            }, status=400)

        # 4. 테스트 아이 조회
        child = current_child(request)   # 통합(임시 · 12/28): 테스트 아이 → 로그인 회원이 고른 아이

        if child is None:

            return JsonResponse({
                'success': False,
                'message': '아이 정보를 찾을 수 없습니다.'
            }, status=404)

        # 5. 수면 기록 DB 저장
        SleepRecord.objects.create(
            child=child,
            start_at=start_at,
            end_at=end_at,
            source='manual',
            memo=memo
        )

        # 6. 저장 결과 반환
        return JsonResponse({
            'success': True,
            'message': '수면 기록을 저장했어요.'
        })

    else:

        return JsonResponse({
            'success': False,
            'message': '잘못된 요청입니다.'
        }, status=405)

# 실시간 수면 기록용 테스트 아이 확인
def timer_access(request):

    # 통합(임시 · 12/28): 테스트 환경 · 관리자 확인 → 로그인 회원 확인 · 테스트 아이 → 로그인 회원이 고른 아이
    if not request.session.get('session_id'):
        return None, JsonResponse({
            'success': False,
            'message': '로그인이 필요합니다.'
        }, status=403)

    child = current_child(request)

    if child is None:
        return None, JsonResponse({
            'success': False,
            'message': '아이 정보를 찾을 수 없습니다.'
        }, status=404)

    return child, None

# 실시간 수면 시작
def sleep_timer_start(request):

    if request.method == 'POST':

        # 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:
            return error

        # 이미 수면 중인지 확인
        sleep = SleepRecord.objects.filter(
            child=child,
            source='timer',
            end_at__isnull=True
        ).order_by('-start_at').first()

        # 기존 수면 기록이 있다면 새로운 기록을 만들지 않음
        if sleep is not None:

            return JsonResponse({
                'success': True,
                'sleep_id': sleep.sleep_id,
                'start_ms': int(sleep.start_at.timestamp() * 1000),
                'message': '이미 수면 중입니다.'
            })

        # 새로운 수면 기록 생성
        sleep = SleepRecord.objects.create(
            child=child,
            start_at=timezone.now(),
            source='timer'
        )

        return JsonResponse({
            'success': True,
            'sleep_id': sleep.sleep_id,
            'start_ms': int(sleep.start_at.timestamp() * 1000),
            'message': '수면 기록을 시작했습니다.'
        })

    else:

        return JsonResponse({
            'success': False,
            'message': '잘못된 요청입니다.'
        }, status=405)

# 실시간 수면 종료
def sleep_timer_end(request):

    if request.method == 'POST':

        child, error = timer_access(request)

        if error is not None:
            return error

        # HTML에서 수면 기록 번호 가져오기
        sleep_id = request.POST.get('sleep_id')

        try:
            sleep_id = int(sleep_id)

        except (ValueError, TypeError):

            return JsonResponse({
                'success': False,
                'message': '잘못된 기록 번호입니다.'
            }, status=400)

        if sleep_id < 1 or sleep_id > 9223372036854775807:
            return JsonResponse({
                'success': False,
                'message': '잘못된 기록 번호입니다.'
            }, status=400)

        # 종료할 수면 기록 조회
        sleep = SleepRecord.objects.filter(
            sleep_id=sleep_id,
            child=child,
            source='timer'
        ).first()

        if sleep is None:

            return JsonResponse({
                'success': False,
                'message': '수면 기록을 찾을 수 없습니다.'
            }, status=404)

        # 아직 종료하지 않은 기록인 경우
        if sleep.end_at is None:

            now = timezone.now()

            if now <= sleep.start_at:
                return JsonResponse({
                    'success': False,
                    'message': '종료시간을 확인해 주세요.'
                }, status=400)

            # 수면 종료시간 저장
            sleep.end_at = now
            sleep.save()

        return JsonResponse({
            'success': True,
            'sleep_id': sleep.sleep_id,
            'start_ms': int(sleep.start_at.timestamp() * 1000),
            'end_ms': int(sleep.end_at.timestamp() * 1000),
            'message': '수면 기록을 저장했어요.'
        })

    else:

        return JsonResponse({
            'success': False,
            'message': '잘못된 요청입니다.'
        }, status=405)

# 현재 수면 상태 조회
def sleep_timer_state(request):

    if request.method == 'GET':

        child, error = timer_access(request)

        if error is not None:
            return error

        # 진행 중인 수면 기록 조회
        sleep = SleepRecord.objects.filter(
            child=child,
            source='timer',
            end_at__isnull=True
        ).order_by('-start_at').first()

        # 현재 수면 중이 아닌 경우
        if sleep is None:

            return JsonResponse({
                'success': True,
                'running': False
            })

        # 현재 수면 중인 경우
        return JsonResponse({
            'success': True,
            'running': True,
            'sleep_id': sleep.sleep_id,
            'start_ms': int(sleep.start_at.timestamp() * 1000)
        })

    else:

        return JsonResponse({
            'success': False,
            'message': '잘못된 요청입니다.'
        }, status=405)
#---------------------------------------------------------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------------------------------------------------------
# 수유 직접 입력 저장
def feeding_save(request):
    print('수유 저장 함수 실행 성공!')
    if request.method == 'POST':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:
            return error


        # 2. HTML에서 입력 데이터 가져오기
        method = request.POST.get('method')

        protein_base = request.POST.get('protein_base')

        start_date = request.POST.get('start_date')
        start_time = request.POST.get('start_time')

        end_date = request.POST.get('end_date')
        end_time = request.POST.get('end_time')

        amount_ml = request.POST.get('amount_ml')

        memo = request.POST.get('memo', '')

        source = request.POST.get('source')


        # 3. 직접 입력인지 확인
        if source != 'manual':

            return JsonResponse({
                'success': False,
                'message': '수유 직접 입력 요청이 아닙니다.'
            }, status=400)


        # 4. 수유 방법 확인
        if method not in ['breast', 'formula']:

            return JsonResponse({
                'success': False,
                'message': '수유 방법을 선택해 주세요.'
            }, status=400)


        # 5. 분유 단백질 원료 확인
        if method == 'breast':

            protein_base = None

        elif not protein_base:

            protein_base = None

        elif protein_base not in [
            'cow',
            'goat',
            'soy',
            'rice',
            'amino',
            'other',
            'unknown'
        ]:

            return JsonResponse({
                'success': False,
                'message': '올바른 단백질 원료를 선택해 주세요.'
            }, status=400)


        # 6. 수유량 확인
        if not amount_ml:

            amount_ml = None

        else:

            try:

                amount_ml = int(amount_ml)

                if amount_ml < 1 or amount_ml > 9223372036854775807:

                    return JsonResponse({
                        'success': False,
                        'message': '올바른 수유량을 입력해 주세요.'
                    }, status=400)

            except ValueError:

                return JsonResponse({
                    'success': False,
                    'message': '수유량은 정수로 입력해 주세요.'
                }, status=400)


        # 7. 수유 시작시간 및 종료시간 변환
        try:

            start_at = datetime.strptime(
                start_date + ' ' + start_time,
                '%Y-%m-%d %H:%M'
            )

            start_at = timezone.make_aware(start_at)

            # 종료시간을 입력한 경우
            if end_date and end_time:

                end_at = datetime.strptime(
                    end_date + ' ' + end_time,
                    '%Y-%m-%d %H:%M'
                )

                end_at = timezone.make_aware(end_at)

            # 종료시간이 모두 비어 있는 경우
            elif not end_date and not end_time:

                end_at = None

            # 종료 날짜와 시간 중 하나만 존재하는 경우
            else:

                return JsonResponse({
                    'success': False,
                    'message': '종료 날짜와 시간을 확인해 주세요.'
                }, status=400)

        except (ValueError, TypeError):

            return JsonResponse({
                'success': False,
                'message': '날짜와 시간을 확인해 주세요.'
            }, status=400)


        # 8. 미래시간 검사
        now = timezone.now()

        if start_at > now:

            return JsonResponse({
                'success': False,
                'message': '미래 시간은 기록할 수 없습니다.'
            }, status=400)


        # 종료시간이 존재하는 경우에만 검사
        if end_at is not None:

            if start_at >= end_at:

                return JsonResponse({
                    'success': False,
                    'message': '종료시간은 시작시간보다 늦어야 합니다.'
                }, status=400)

            if end_at > now:

                return JsonResponse({
                    'success': False,
                    'message': '미래 시간은 기록할 수 없습니다.'
                }, status=400)


        # 9. 수유 기록 DB 저장
        FeedingRecord.objects.create(
            child=child,
            method=method,
            protein_base=protein_base,
            start_at=start_at,
            end_at=end_at,
            amount_ml=amount_ml,
            source='manual',
            status='completed',
            memo=memo
        )
        print('수유 기록 DB 저장 완료!')


        # 10. 저장 성공 응답
        return JsonResponse({
            'success': True,
            'message': '수유 기록을 저장했어요.'
        })


    else:

        return JsonResponse({
            'success': False,
            'message': '잘못된 요청입니다.'
        }, status=405)

# 실시간 수유 시작
def feeding_timer_start(request):

    print('실시간 수유 시작 함수 실행!')

    # POST 요청인지 확인
    if request.method == 'POST':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:

            return error


        # 2. 기존 실시간 수유 기록 조회
        feed = FeedingRecord.objects.filter(
            child=child,
            source='timer',
            status__in=['running', 'pending']
        ).order_by('-start_at').first()


        # 3. 기존 수유 기록이 없다면 새로 생성
        if feed is None:

            feed = FeedingRecord.objects.create(
                child=child,
                start_at=timezone.now(),
                source='timer',
                status='running'
            )

            print('실시간 수유 시작 DB 저장 완료!')


        # 4. 종료시간 확인
        end_ms = None

        if feed.end_at is not None:

            end_ms = int(feed.end_at.timestamp() * 1000)


        # 5. AJAX로 전달할 데이터
        data = {
            'success': True,
            'feed_id': feed.feed_id,
            'start_ms': int(feed.start_at.timestamp() * 1000),
            'end_ms': end_ms,
            'status': feed.status
        }


        # 6. 서버 응답 반환
        return JsonResponse(data)


    else:

        data = {
            'success': False,
            'message': '잘못된 요청입니다.'
        }

        return JsonResponse(data, status=405)

# 실시간 수유 종료
def feeding_timer_end(request):

    print('실시간 수유 종료 함수 실행!')

    # POST 요청인지 확인
    if request.method == 'POST':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:

            return error


        # 2. HTML에서 수유 기록 번호 가져오기
        feed_id = request.POST.get('feed_id')


        # 3. 수유 기록 번호를 정수로 변환
        try:

            feed_id = int(feed_id)

        except (ValueError, TypeError):

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        # 수유 기록 번호의 범위 확인
        if feed_id < 1 or feed_id > 9223372036854775807:

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        # 4. 종료할 수유 기록 조회
        feed = FeedingRecord.objects.filter(
            feed_id=feed_id,
            child=child,
            source='timer',
            status__in=['running', 'pending']
        ).first()


        # 수유 기록이 존재하지 않는 경우
        if feed is None:

            data = {
                'success': False,
                'message': '수유 기록을 찾을 수 없습니다.'
            }

            return JsonResponse(data, status=404)


        # 5. 현재 수유 중인지 확인
        if feed.status == 'running':

            # 현재시간 가져오기
            now = timezone.now()


            # 종료시간 검사
            if now <= feed.start_at:

                data = {
                    'success': False,
                    'message': '수유 종료시간을 확인해 주세요.'
                }

                return JsonResponse(data, status=400)


            # 6. 수유 종료시간 및 상태 수정
            feed.end_at = now

            feed.status = 'pending'

            feed.save()

            print('실시간 수유 종료 DB 저장 완료!')


        # 종료시간 존재 여부 확인
        if feed.end_at is None:

            data = {
                'success': False,
                'message': '수유 종료시간이 없습니다.'
            }

            return JsonResponse(data, status=400)


        # 7. AJAX로 전달할 데이터
        data = {
            'success': True,
            'feed_id': feed.feed_id,
            'start_ms': int(feed.start_at.timestamp() * 1000),
            'end_ms': int(feed.end_at.timestamp() * 1000),
            'status': feed.status,
            'message': '수유 상세정보를 입력해 주세요.'
        }

        return JsonResponse(data)


    else:

        data = {
            'success': False,
            'message': '잘못된 요청입니다.'
        }

        return JsonResponse(data, status=405)

# 실시간 수유 상태 조회
def feeding_timer_state(request):

    print('실시간 수유 상태 조회 함수 실행!')

    if request.method == 'GET':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:
            return error

        # 2. 현재 진행 중이거나 입력 대기 중인 수유 기록 조회
        feed = FeedingRecord.objects.filter(
            child=child,
            source='timer',
            status__in=['running', 'pending']
        ).order_by('-start_at').first()

        # 3. 진행 중인 수유 기록이 없는 경우
        if feed is None:

            data = {
                'success': True,
                'status': 'idle'
            }

            return JsonResponse(data)

        # 4. 수유 종료시간 확인
        end_ms = None

        if feed.end_at is not None:

            end_ms = int(feed.end_at.timestamp() * 1000)

        # 5. 현재 수유 상태 전달
        data = {
            'success': True,
            'feed_id': feed.feed_id,
            'start_ms': int(feed.start_at.timestamp() * 1000),
            'end_ms': end_ms,
            'status': feed.status
        }

        return JsonResponse(data)

    else:

        data = {
            'success': False,
            'message': '잘못된 요청입니다.'
        }

        return JsonResponse(data, status=405)

# 실시간 수유 최종 저장
def feeding_timer_complete(request):

    print('실시간 수유 최종 저장 함수 실행!')

    if request.method == 'POST':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:
            return error


        # 2. HTML에서 입력 데이터 가져오기
        feed_id = request.POST.get('feed_id')

        method = request.POST.get('method')

        protein_base = request.POST.get('protein_base')

        amount_ml = request.POST.get('amount_ml')

        memo = request.POST.get('memo', '')


        # 3. 수유 기록 번호 확인
        try:

            feed_id = int(feed_id)

        except (ValueError, TypeError):

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        if feed_id < 1 or feed_id > 9223372036854775807:

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        # 4. 상세정보 입력 대기 중인 수유 기록 조회
        feed = FeedingRecord.objects.filter(
            feed_id=feed_id,
            child=child,
            source='timer',
            status='pending'
        ).first()


        # 수유 기록이 존재하지 않는 경우
        if feed is None:

            data = {
                'success': False,
                'message': '저장할 수유 기록을 찾을 수 없습니다.'
            }

            return JsonResponse(data, status=404)


        # 수유 종료시간 확인
        if feed.end_at is None:

            data = {
                'success': False,
                'message': '수유 종료시간이 없습니다.'
            }

            return JsonResponse(data, status=400)


        if feed.end_at <= feed.start_at or feed.end_at > timezone.now():

            data = {
                'success': False,
                'message': '수유 시작시간과 종료시간을 확인해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 5. 수유 방법 확인
        if method not in ['breast', 'formula']:

            data = {
                'success': False,
                'message': '수유 방법을 선택해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 6. 분유 단백질 원료 확인
        if method == 'breast':

            protein_base = None

        elif not protein_base:

            protein_base = None

        elif protein_base not in [
            'cow',
            'goat',
            'soy',
            'rice',
            'amino',
            'other',
            'unknown'
        ]:

            data = {
                'success': False,
                'message': '올바른 단백질 원료를 선택해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 7. 수유량 확인
        if not amount_ml:

            amount_ml = None

        else:

            try:

                amount_ml = int(amount_ml)

                if amount_ml < 1 or amount_ml > 9223372036854775807:

                    data = {
                        'success': False,
                        'message': '올바른 수유량을 입력해 주세요.'
                    }

                    return JsonResponse(data, status=400)

            except ValueError:

                data = {
                    'success': False,
                    'message': '수유량은 정수로 입력해 주세요.'
                }

                return JsonResponse(data, status=400)


        # 8. 기존 수유 기록 수정
        feed.method = method

        feed.protein_base = protein_base

        feed.amount_ml = amount_ml

        feed.memo = memo

        feed.status = 'completed'


        # 9. DB에 수정된 내용 저장
        feed.save()

        print('실시간 수유 최종 DB 저장 완료!')


        # 10. 저장 성공 응답
        data = {
            'success': True,
            'feed_id': feed.feed_id,
            'status': feed.status,
            'message': '수유 기록을 저장했어요.'
        }

        return JsonResponse(data)


    else:

        data = {
            'success': False,
            'message': '잘못된 요청입니다.'
        }

        return JsonResponse(data, status=405)

# 실시간 수유 기록 삭제
def feeding_timer_discard(request):

    print('실시간 수유 기록 삭제 함수 실행!')

    if request.method == 'POST':

        # [필수 보안 검사]
        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:
            return error


        # [핵심 기능]
        # 2. HTML에서 수유 기록 번호 가져오기
        feed_id = request.POST.get('feed_id')


        # [필수 오류 방지]
        # 3. 수유 기록 번호 정수 변환
        try:

            feed_id = int(feed_id)

        except (ValueError, TypeError):

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        # 수유 기록 번호 범위 확인
        if feed_id < 1 or feed_id > 9223372036854775807:

            data = {
                'success': False,
                'message': '잘못된 수유 기록 번호입니다.'
            }

            return JsonResponse(data, status=400)


        # [핵심 기능 + 필수 보안 조건]
        # 4. 삭제할 수유 기록 조회
        feed = FeedingRecord.objects.filter(
            feed_id=feed_id,
            child=child,
            source='timer',
            status='pending'
        ).first()


        # [필수 오류 방지]
        # 5. 삭제할 기록 존재 여부 확인
        if feed is None:

            data = {
                'success': False,
                'message': '삭제할 수유 기록을 찾을 수 없습니다.'
            }

            return JsonResponse(data, status=404)


        # [핵심 기능]
        # 6. 수유 기록 DB 삭제
        feed.delete()

        print('실시간 수유 기록 DB 삭제 완료!')


        # [핵심 기능]
        # 7. 삭제 성공 응답
        data = {
            'success': True,
            'status': 'idle',
            'message': '수유 기록을 삭제했어요.'
        }

        return JsonResponse(data)


    else:

        data = {
            'success': False,
            'message': '잘못된 요청입니다.'
        }

        return JsonResponse(data, status=405)
# 기저귀 기록 저장
def diaper_save(request):

    print('기저귀 기록 저장 함수 실행!')

    if request.method == 'POST':

        # 1. 테스트 아이 및 권한 확인
        child, error = timer_access(request)

        if error is not None:

            return error


        # 2. HTML에서 입력 데이터 가져오기
        diaper_type = request.POST.get('diaper_type')

        record_date = request.POST.get('record_date')

        record_time = request.POST.get('record_time')

        stool_color = request.POST.get('stool_color')


        # 3. 배변 유형 확인
        if diaper_type not in ['urine', 'stool', 'both']:

            data = {
                'success': False,
                'message': '배변 유형을 선택해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 4. 대변 색상 확인
        if not stool_color:

            stool_color = None

        elif stool_color not in [
            'yellow', 'brown', 'green',
            'black', 'red', 'white'
        ]:

            data = {
                'success': False,
                'message': '올바른 대변 색상을 선택해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 소변만 선택한 경우 대변 색상 입력 불가
        if diaper_type == 'urine' and stool_color is not None:

            data = {
                'success': False,
                'message': '소변 기록에는 대변 색상을 입력할 수 없습니다.'
            }

            return JsonResponse(data, status=400)


        # 5. 날짜와 시간 입력 여부 확인
        if not record_date or not record_time:

            data = {
                'success': False,
                'message': '기록 날짜와 시간을 입력해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 6. 날짜와 시간을 합쳐 datetime으로 변환
        try:

            record_at = datetime.strptime(
                record_date + ' ' + record_time,
                '%Y-%m-%d %H:%M'
            )

            record_at = timezone.make_aware(record_at)

        except ValueError:

            data = {
                'success': False,
                'message': '올바른 날짜와 시간을 입력해 주세요.'
            }

            return JsonResponse(data, status=400)


        # 7. 미래시간 입력 방지
        if record_at > timezone.now():

            data = {
                'success': False,
                'message': '미래 시간은 기록할 수 없습니다.'
            }

            return JsonResponse(data, status=400)


        # 8. 기저귀 기록 DB 저장
        diaper = DiaperRecord.objects.create(

            child=child,

            record_at=record_at,

            diaper_type=diaper_type,

            stool_color=stool_color

        )


        print('기저귀 기록 DB 저장 완료!')


        # 9. 저장 성공 응답
        data = {

            'success': True,

            'diaper_id': diaper.diaper_id,

            'message': '기저귀 기록을 저장했어요.'

        }

        return JsonResponse(data)


    else:

        data = {

            'success': False,

            'message': '잘못된 요청입니다.'

        }

        return JsonResponse(data, status=405)
#-----------------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------
# 수면/수유 지속시간을 같은 형식으로 표시하는 함수
def history_duration_text(seconds):
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60

    if seconds < 60:
        return f'{seconds}초'
    elif hours == 0:
        return f'{minutes}분'
    else:
        return f'{hours}시간 {minutes}분'


# 정렬 기준: 수면·수유 시작시간 또는 기저귀 기록시간
def history_start_time(record):
    return record['start_at']


# 행동기록 페이지 - 수면·수유·기저귀 DB 조회
def record_list(request):

    # 1. 기존 테스트 아이 및 관리자 권한 확인
    child, error = timer_access(request)

    if error is not None:
        return error

    now = timezone.now()
    records = []

    # 2. 완료된 수면 기록 조회
    sleep_records = SleepRecord.objects.filter(
        child=child,
        end_at__isnull=False,
        end_at__lte=now
    ).order_by('-start_at', '-sleep_id')

    for sleep in sleep_records:
        start_at = timezone.localtime(sleep.start_at)
        end_at = timezone.localtime(sleep.end_at)

        if end_at <= start_at:
            continue

        seconds = int((end_at - start_at).total_seconds())

        records.append({
            'record_type': 'sleep',
            'record_id': sleep.sleep_id,
            'start_at': start_at,
            'end_at': end_at,
            'duration_text': history_duration_text(seconds),
            'source': sleep.get_source_display(),
            'memo': sleep.memo
        })

    # 3. 완료된 수유 기록 조회
    feed_records = FeedingRecord.objects.filter(
        child=child,
        status='completed',
        start_at__lte=now
    ).order_by('-start_at', '-feed_id')

    for feed in feed_records:
        start_at = timezone.localtime(feed.start_at)

        # 모유/직접 입력 등 종료시간 미입력 기록도 표시합니다.
        end_at = None
        duration_text = '미입력'

        if feed.end_at is not None:
            end_at = timezone.localtime(feed.end_at)

            if end_at <= start_at or end_at > now:
                continue

            seconds = int((end_at - start_at).total_seconds())
            duration_text = history_duration_text(seconds)

        # 미측정 수유량은 0mL로 변경하지 않습니다.
        if feed.amount_ml is None:
            amount_value = ''
            amount_text = '미측정'
        else:
            amount_value = str(feed.amount_ml)
            amount_text = f'{feed.amount_ml} mL'

        if feed.method == 'formula':
            protein = feed.get_protein_base_display() or '미입력'
        else:
            protein = '해당 없음'

        records.append({
            'record_type': 'feed',
            'record_id': feed.feed_id,
            'start_at': start_at,
            'end_at': end_at,
            'duration_text': duration_text,
            'method': feed.get_method_display() or '미입력',
            'protein': protein,
            'amount_value': amount_value,
            'amount_text': amount_text,
            'source': feed.get_source_display(),
            'memo': feed.memo
        })

    # 4. 기저귀 기록 조회 (보호자가 관찰/입력한 시각 기준)
    diaper_records = DiaperRecord.objects.filter(
        child=child,
        record_at__lte=now
    ).order_by('-record_at', '-diaper_id')

    for diaper in diaper_records:

        if diaper.diaper_type not in ['urine', 'stool', 'both']:
            continue

        record_at = timezone.localtime(diaper.record_at)

        # 소변만 기록한 경우 대변 색상은 해당 없음
        if diaper.diaper_type == 'urine':
            stool_color = '해당 없음'
        else:
            stool_color = diaper.get_stool_color_display() or '미입력'

        records.append({
            'record_type': 'diaper',
            'record_id': diaper.diaper_id,

            # 다른 행동과 함께 정렬하기 위해 공통 키에 기록시간을 저장
            # DB의 record_at 컬럼을 변경하는 것은 아닙니다.
            'start_at': record_at,

            'diaper_type': diaper.diaper_type,
            'diaper_type_text': diaper.get_diaper_type_display(),
            'stool_color': stool_color
        })

    # 5. 세 행동을 합쳐 최신순으로 정렬
    records.sort(key=history_start_time, reverse=True)

    # 6. 날짜별로 묶기
    record_groups = {}

    for record in records:
        day = record['start_at'].strftime('%Y-%m-%d')

        if day not in record_groups:
            record_groups[day] = []

        record_groups[day].append(record)

    # 7. HTML에 전달
    context = {
        'is_logged_in': True,
        'has_child': True,
        'show_sidebar': False,
        'child': child,
        'today': timezone.localdate().strftime('%Y-%m-%d'),
        'record_groups': record_groups
    }

    return render(request, 'record_list.html', context)



# 통합(임시 · 12/28): 육아 기록 대시보드 (나은철 님 home/index.html 의 기록 화면을 record 앱으로 옮김)
def dashboard(request):
    from django.shortcuts import redirect
    from child.utils import get_selected_child
    member_id = request.session.get('session_id')
    if not member_id:
        return redirect('member:login')
    children, child = get_selected_child(request, member_id)
    return render(request, 'record/dashboard.html', {
        'show_sidebar': True, 'children': children, 'child': child, 'has_child': child is not None,
        'age_days': (timezone.localdate() - child.birth_date).days if child else None,   # 오른쪽 프로필 '생후 N일'
    })
