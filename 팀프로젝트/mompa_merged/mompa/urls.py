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
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('home.urls')),
    path('child/', include('child.urls')),
    path('member/', include('member.urls')),
    path('schedule/', include('schedule.urls')),
    path('family/', include('family.urls')),
    # ── 통합(임시 · 12/28) ──
    path('community/', include('community.urls')),   # 이나경
    path('record/', include('record.urls')),         # 나은철
    path('album/', include('album.urls')),           # 윤건희
    path('allergy/', include('allergy.urls')),       # 윤건희
]


# 업로드된 파일을 URL을 통해 조회할 수 있도록 설정
urlpatterns += static(
    settings.MEDIA_URL,
    document_root=settings.MEDIA_ROOT
)
