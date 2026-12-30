"""
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""


from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.http import Http404


PRIVATE_MEDIA = ('photo/', 'allergy/')   # 아기 사진 · 알레르기 사진 폴더


def media_file(request, path):
    """업로드 파일 (DEBUG 개발 서버용) · 아기 사진 · 알레르기 사진은 /media/ 주소로 바로 열지 않음 (12/29)
    → 권한을 확인하는 주소로만: 앨범 /album/photo/<UUID>/file/ · 알레르기 /allergy/reaction/<UUID>/photo/ 등
    //photo · ./photo · x/../photo · PHOTO(윈도우는 대소문자 구분 안 함) 처럼 돌려 쓴 주소도 막음 (reviewer 12/30)"""
    import posixpath
    from django.views.static import serve
    clean = posixpath.normpath('/' + path.replace('\\', '/')).lstrip('/').lower()
    if clean.startswith(PRIVATE_MEDIA) or clean in ('photo', 'allergy'):
        raise Http404
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('home.urls')),
    path('test1/', include('test1.urls')),
    path('album/', include('album.urls')),
    path('allergy/', include('allergy.urls')),
]


# 업로드된 파일을 URL을 통해 조회할 수 있도록 설정 (DEBUG 때만 · 배포 때는 웹 서버가 /media/photo · allergy 를 막아야 함)
if settings.DEBUG:
    urlpatterns += [re_path(r'^%s(?P<path>.*)$' % settings.MEDIA_URL.lstrip('/'), media_file)]
