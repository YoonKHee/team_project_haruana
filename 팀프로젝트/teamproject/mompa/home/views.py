from django.shortcuts import render
from django.conf import settings
from django.http import Http404


# 비로그인 홈
def index(request):
    return render(request, 'home/landing.html')


# 로그인 상태 시연 - 아이 미등록
def demo_no_child(request):
    if not settings.DEBUG:
        raise Http404
    context = {
        'is_logged_in': True,
        'show_sidebar': True,
        'has_child': False,
    }
    return render(request, 'home/index.html', context)


# 로그인 상태 시연 - 아이 등록 완료
def demo_with_child(request):
    if not settings.DEBUG:
        raise Http404
    context = {
        'is_logged_in': True,
        'show_sidebar': True,
        'has_child': True,
    }
    return render(request, 'home/index.html', context)
