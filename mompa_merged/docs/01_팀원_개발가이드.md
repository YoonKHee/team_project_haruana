# mompa(맘빠) 팀원 개발 가이드

- 최초 기준일: 2026-12-17
- 수정일: 2026-12-21
- 버전: 1.1
- 기준 소스: mompa_2026_12_21_02.zip
- 적용 대상: 팀원 전체
- 목적: 각 담당 앱을 동일한 Django 프로젝트 구조와 공통 템플릿으로 개발하고 추후 충돌 없이 통합하기 위함.

> 일반 회원가입·세션 로그인, 아이 프로필 등록·수정, 성장기록 누적 저장 및 메인페이지 실제 DB 조회가 구현된 상태입니다. AI 예측, 실제 생활기록·일정, 가족 공유 권한은 아직 연동 전입니다. 시연 데이터와 실제 데이터는 구분합니다.

## 1. 프로젝트를 처음 받은 경우

공통 ZIP 압축을 해제하고, `manage.py`가 있는 폴더를 IDE에서 열어 터미널을 실행합니다. Python 3.13.15, Django 5.2.18, Pillow 12.3.0 및 requirements.txt를 기준으로 합니다.

Windows PowerShell의 예시:

```powershell
# 선택: 프로젝트별 가상환경 생성 및 활성화
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 공통 의존성 설치 및 초기 DB 구성
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py check
python manage.py runserver
```

가상환경을 이미 만들었다면 재생성할 필요가 없습니다. PowerShell에서 활성화가 차단되면 IDE에서 해당 가상환경의 Python을 선택하거나 CMD에서 `.venv\Scripts\activate.bat`를 실행합니다. 포트가 사용 중이면 `python manage.py runserver 8001`로 실행 후 접속 주소의 포트도 바꿉니다.

| 확인 주소 | 화면 |
|---|---|
| http://127.0.0.1:8000/ | 비로그인 홈 |
| http://127.0.0.1:8000/member/signup/ | 회원가입 |
| http://127.0.0.1:8000/member/login/ | 실제 로그인 |
| /home/<member_id>/ | 실제 회원 홈(UUID), 아이 등록/미등록 분기 |
| /child/child_register/ | 아이 등록 |
| /child/child_update/<child_id>/ | 아이 수정(정수 ID) |
| http://127.0.0.1:8000/admin/ | Django 관리자 |

실제 회원은 로그인 후 자신의 홈에서 아이 등록 여부를 확인합니다. 새 로컬 DB에는 migrate 후 필요 시 createsuperuser로 관리자 계정을 생성하고 서비스 회원은 별도로 가입합니다. 기존 DB 적용 시 8절의 삭제 주의사항을 먼저 확인하세요.

### 공유 전 공통 담당자가 처리할 사항

- 최신 ZIP의 db.sqlite3에는 개발용 회원·아이 데이터가 있으므로 기본 공유본에서 제외하고 각자 migrate 하도록 권장합니다. 시연용 이메일 설정은 README의 환경변수 안내를 따르고 비밀번호는 문서나 Git에 기록하지 않습니다.


## 2. 프로젝트 구조 기준

하나의 Django 프로젝트 `mompa` 안에 기능별 Django 앱을 추가합니다. 팀원마다 별도 프로젝트를 새로 생성할 필요가 없습니다.

```text
mompa/                       # manage.py가 있는 최상위 폴더
├─ manage.py
├─ requirements.txt
├─ README.md
├─ mompa/                   # 프로젝트 공통 설정
│  ├─ settings.py
│  ├─ urls.py
│  ├─ asgi.py
│  └─ wsgi.py
├─ home/                    # 기존 공통 홈 앱
│  ├─ views.py
│  ├─ urls.py
│  ├─ models.py
│  ├─ migrations/
│  └─ templates/home/
│     ├─ base.html
│     ├─ landing.html
│     └─ index.html
├─ member/                  # 회원 및 세션 인증
│  ├─ models.py
│  ├─ views.py
│  ├─ urls.py
│  └─ templates/            # 기존 login.html, signup.html 경로 유지
├─ child/                   # 아이 프로필 및 성장기록
│  ├─ models.py
│  ├─ forms.py
│  ├─ views.py
│  ├─ urls.py
│  ├─ admin.py
│  ├─ migrations/
│  └─ templates/child/
│     ├─ child_register.html
│     └─ child_update.html
├─ album/                   # 담당 앱 추가 예시 (현재 미구현)
│  ├─ views.py
│  ├─ urls.py
│  ├─ models.py
│  ├─ migrations/
│  └─ templates/album/
│     └─ index.html
├─ static/                  # 공통 및 앱별 정적 파일
│  ├─ home/
│  │  ├─ fonts/
│  │  │  ├─ pretendard-variable.woff2
│  │  │  └─ OFL.txt
│  │  └─ images/
│  │     ├─ logo.png
│  │     └─ hero.jpg
│  └─ album/                # 담당 앱 전용 static 예시
│     └─ images/
├─ media/                   # 사용자 업로드 파일 (필요 시 생성)
└─ docs/                    # 공통 문서
   ├─ 01_팀원_개발가이드.md
   ├─ 02_공통_UIUX_디자인가이드.md
   └─ 2026-12-16_DB설계도.md
```

- 신규 앱은 `templates/앱이름/파일명.html` 구조를 유지합니다. 기존 member/templates 경로는 유지합니다. 각 앱에 index.html이 있어도 경로가 다르면 구분할 수 있습니다.
- static 폴더는 manage.py와 같은 위치에 하나를 두고, 앱 이름별 하위 폴더를 사용합니다.
- media 폴더는 static과 다른 역할입니다. 업로드 결과는 static이 아닌 media에 저장합니다.
- 예시 앱명은 설명용입니다. 실제 앱 이름 및 URL 이름은 팀에서 확정한 목록을 사용합니다.

## 3. 담당 앱 추가 순서

예를 들어 앨범 앱을 개발한다고 가정합니다.

### 3.1 앱 만들기

```powershell
python manage.py startapp album
```

`mompa/settings.py`의 기존 INSTALLED_APPS 목록에 `'album',`을 추가합니다. 기존 항목은 삭제하지 않습니다.

### 3.2 담당 뷰 작성 — album/views.py

```python
from django.shortcuts import render, redirect
from member.models import Member
from child.models import Child

def index(request):
    member_id = request.session.get('session_id')
    if not member_id:
        return redirect('member:login')
    if not Member.objects.filter(pk=member_id, is_active=True).exists():
        request.session.flush()
        return redirect('member:login')

    child = Child.objects.filter(member_id=member_id).order_by(
        'created_at', 'child_id'
    ).first()
    context = {
        'child': child,
        'has_child': child is not None,
        'show_sidebar': False,
    }
    return render(request, 'album/index.html', context)
```

이 예시는 등록 회원 본인의 아이만 조회하는 단일 영역 화면입니다. 가족 공유는 별도 권한 로직을 연결해야 합니다. 우측 영역을 표시하려면 홈의 실제 컨텍스트 계약(4절)을 사용하고 연결 동작을 확인합니다. has_child를 True로 고정해 권한을 우회하지 않습니다.

### 3.3 담당 URL 작성 — album/urls.py

startapp으로 생성되지 않는 파일이므로 직접 추가합니다.

```python
from django.urls import path
from . import views

app_name = 'album'

urlpatterns = [
    path('', views.index, name='index'),
]
```

### 3.4 프로젝트 URL 연결 — mompa/urls.py

이미 존재하는 urlpatterns에 아래 한 줄을 추가합니다. 기존 admin, home, media 구성은 유지합니다.

```python
path('album/', include('album.urls')),
```

### 3.5 HTML 작성 — album/templates/album/index.html

```django
{% extends "home/base.html" %}
{% load static %}
{% block title %}mompa(맘빠) | 앨범{% endblock %}

{% block extra_css %}
<style>
    .album-page { padding: 24px; }
    .album-page h1 { font-size: 22px; margin-bottom: 16px; }
</style>
{% endblock %}

{% block content %}
<section class="panel album-page">
    <h1>앨범</h1>
    <p class="muted">등록된 사진이 없습니다.</p>
    <a class="btn" href="#" data-placeholder="사진 등록 기능은 개발 중입니다.">사진 등록</a>
</section>
{% endblock %}

{% block extra_js %}
<script>
    // 앨범 화면에서만 사용하는 JavaScript
</script>
{% endblock %}
```

`http://127.0.0.1:8000/album/`에서 확인합니다. 실제 링크를 연결할 때는 `{% url 'album:index' %}` 형태로 작성합니다.

> % extends %는 템플릿 최상단, static 태그를 사용할 경우 해당 템플릿에서 load static을 선언합니다. html/head/body/header/main/footer를 다시 만들지 않습니다.

## 4. 공통 base.html 사용 계약

| 블록 | 사용 목적 |
|---|---|
| title | 브라우저 제목 |
| content | 담당 기능 본문 (필수) |
| extra_css | 담당 페이지 전용 CSS. style 태그 포함 |
| extra_js | 담당 페이지 전용 JS. script 태그 포함 |
| full_width_class | show_sidebar=False일 때 main에 추가할 클래스 (선택) |

| 전달 값 | 역할 | 실제 사용 기준 |
|---|---|---|
| show_sidebar | 우측 프로필+육아 요약 표시 | True/False |
| has_child | 등록 상태 분기 | 권한 있는 실제 아이 조회 결과 |
| child | 표시 대상 | Child 인스턴스 또는 None |
| age_days | 생후 경과 일수 | 출생일 0일 기준 |
| latest_height / latest_weight / latest_head | 항목별 최신 성장기록 | GrowthMeasurement 또는 None |

- 헤더의 로그인 표시 기준은 request.session.session_id입니다. 해당 값 자체는 권한이 아니며 서버에서 활성 회원과 접근 권한을 확인합니다.
- 공통 우측 영역을 사용하면 base.html이 왼쪽 content와 오른쪽 aside를 배치합니다. 우측 영역을 별도 복제하지 않습니다.
- 회원가입/로그인, 아이 등록·수정 등 단일 폼 화면에서는 show_sidebar=False를 사용합니다.
- 성장 측정값 및 측정일은 홈과 동일하게 항목별로 NULL이 아닌 최신 기록을 조회하고 미등록 상태를 표시합니다.
- 홈의 등록/수정 링크는 실제 URL을 사용합니다. 타 앱에서 사이드바를 사용하는 경우 해당 링크 동작도 확인하고 필요 시 공통 담당자와 협의합니다.

### 예: 조건 분기

```django
{% if has_child %}
    <p>아이의 기록을 확인합니다.</p>
{% else %}
    <p>아이를 등록한 뒤 이용할 수 있어요.</p>
{% endif %}
```

초기 UI 작업 중에는 예시 데이터를 HTML에 직접 입력해도 됩니다. 실제 DB 연동 단계에는 뷰에서 값을 전달하고 템플릿 변수/반복문으로 전환합니다. 예시와 실제 사용자 데이터를 섞지 않습니다.

### 링크 및 동작

```django
{# 아직 구현되지 않은 클릭 동작 #}
<a href="#" data-placeholder="기능은 추후 연결됩니다.">등록하기</a>

{# URL 등록 완료 후 #}
<a href="{% url 'album:index' %}">앨범 보기</a>
```

실제 연결 시 data-placeholder는 반드시 제거합니다. base.html의 공통 스크립트가 이 속성이 있는 요소의 이동을 막기 때문입니다. URL 이동에는 a, 폼 제출/모달 열기 등에는 button을 사용합니다. a 태그 안에 다른 a 또는 button을 중첩하지 않습니다.

## 5. static / media 관리

공통 settings.py에는 프로젝트 static 폴더 탐색 경로와 media 경로가 설정되어 있습니다. 현 환경에서는 다음 패턴을 유지합니다.

```django
{% load static %}
<img src="{% static 'album/images/sample.jpg' %}" alt="앨범 예시 사진">
```

- 위 파일은 실제로 static/album/images/sample.jpg에 있어야 합니다.
- 공통 폰트는 static/home/fonts, 로고는 static/home/images/logo.png를 사용합니다. 경로를 바꿀 경우 사용하는 모든 템플릿을 함께 검토합니다.
- 폰트나 이미지 라이선스 문서는 유지합니다.
- 현재 STATICFILES_DIRS에 등록된 프로젝트 static 경로를 사용합니다. CSS/JS 파일 분리는 팀 합의 후 진행합니다.
- media URL 매핑은 개발 서버에서 업로드한 파일을 표시하기 위한 설정입니다. 업로드 기능 자체는 별도로 모델/폼/뷰를 구현해야 합니다.
- 파일 업로드 폼은 POST, csrf_token, enctype="multipart/form-data"를 사용하고 뷰에서 request.FILES를 처리합니다. 종류/크기와 아이 소유권을 검증합니다.
- ImageField 사용 시 Pillow 등 실제 필요한 라이브러리를 설치하고 requirements.txt에 팀 합의 버전으로 반영합니다.
- 민감한 아이 사진과 건강 정보는 공개 URL에 그대로 노출되지 않도록 운영 환경에서 접근 권한 및 저장 방식을 별도 설계합니다.

## 6. 공통 수정과 통합 절차

| 개인 담당 범위 | 공동 협의 후 수정할 범위 |
|---|---|
| 담당 앱 views, models, urls | mompa/settings.py |
| 담당 앱 templates/앱명 | mompa/urls.py |
| 담당 앱 static/앱명 | home/base.html 및 공통 CSS/JS |
| 담당 앱 migrations | 회원/아이 공통 모델, FK, 로그인 정책 |
| 담당 앱에 국한되는 기능/화면 | requirements.txt, 공통 메뉴/브랜드, DB 설정 |

1. 동일한 초기 ZIP을 기준으로 작업합니다.
2. 담당 앱 이름, 화면별 URL 이름, 공통 데이터 의존성을 개발 전에 공유합니다.
3. 담당 앱에서 먼저 동작을 확인합니다. 바로 공통 CSS를 고치지 말고 전용 클래스에 CSS를 작성합니다.
4. 팀 통합 담당자가 앱 등록, 공통 메뉴 URL 연결, 패키지/DB 변경을 병합합니다.
5. 모델 변경이 있다면 FK 대상과 migrations 충돌을 확인한 후 migrate합니다. 다른 팀원 migrations를 임의로 삭제하지 않습니다.
6. Git을 사용하는 경우 담당 기능별 브랜치 → 커밋 → 병합 검토 방식 권장. 아직 Git을 사용하지 않는 경우 담당 앱 폴더, 추가 static 폴더, 수정이 필요한 공통 파일과 변경 내용만 제출합니다. 전체 ZIP 덮어쓰기는 피합니다.

공유 대상: 소스, migrations, 템플릿, static, requirements, README, docs. 공유 제외 권장: .venv, __pycache__, *.pyc, .env, 로컬 db.sqlite3, 개인 업로드 media, 수집된 개인정보/API 키. .gitignore는 Git 사용 시 권장입니다. 실제 서비스 배포 시 DEBUG/SECRET_KEY/ALLOWED_HOSTS를 개발용 설정과 분리합니다.

## 7. 개발 완료 체크리스트

- [ ] 담당 앱으로 직접 접속했을 때 정상 응답을 확인했다.
- [ ] home/base.html을 상속했고 공통 헤더/푸터 중복이 없다.
- [ ] CSS가 다른 팀원의 페이지에 영향을 주지 않는다.
- [ ] 로그인/아이 미등록/아이 등록 상태에 맞는 화면을 확인했다.
- [ ] 실제 기능 연결 시 임시 링크 속성을 삭제했다.
- [ ] 빈 데이터, 긴 텍스트, 입력 오류, PC/모바일을 확인했다.
- [ ] 실제 기능의 입력값과 사용자 권한을 서버에서 검증한다.
- [ ] 모델 변경과 라이브러리 설치 내용을 공유했다.
- [ ] 개인 데이터, 비밀번호, API 키가 커밋/ZIP에 없다.
- [ ] python manage.py check, 필요할 경우 python manage.py test를 실행했다.
- [ ] 통합 후 비로그인, 실제 로그인·아이 미등록, 실제 로그인·아이 등록 화면을 확인했다.

2026-12-21 Codex 보고상 시스템 검사, 등록·수정·누적 저장·권한 검증 통과. 최신 ZIP의 Python 문법과 SQLite 무결성 및 FK 검사를 확인했습니다. 실제 브라우저·모바일·사진 업로드는 추가 검증이 필요하며, 기존 member 테스트의 삭제된 URL 및 child 자동 테스트 파일도 정리할 예정입니다.


## 8. 아이 프로필 및 성장기록 연동 (2026-12-21)

**적용 전 주의**  기존 home.0001_initial이 적용된 DB에서 이번 변경을 실행하면 기존 아이와 성장기록이 삭제됩니다. 보존해야 할 데이터가 있으면 실행하지 마세요. 테스트 데이터만 있고 삭제가 승인된 경우 DB를 백업한 다음 전체 마이그레이션을 실행하세요.

```powershell
python manage.py migrate --plan
python manage.py migrate
python manage.py check
```

- 기존 home.0001_initial 및 member 마이그레이션을 유지합니다. home.0002_transfer_to_child가 성장기록과 아이 테이블을 삭제하고 child.0001_initial이 새로 생성합니다. home만 따로 적용하지 마세요. 역방향 마이그레이션으로 삭제된 데이터는 복구되지 않습니다.
- 관리자 메뉴는 아이 관리입니다. 권한 이름은 child.add_child, child.change_child, child.view_growthmeasurement 등으로 변경됩니다. 기존 ContentType ID와 권한 연결은 유지합니다.
- child 앱에서 아이 등록 및 수정을 담당합니다. home은 로그인한 활성 회원이 처음 등록한 아이와 각 항목의 최신 측정값을 조회합니다.
- 회원 홈에서 + 버튼은 등록, 아이 이름은 수정으로 연결됩니다. 등록·수정 화면 하단에서 본인의 다른 아이도 수정할 수 있습니다.

```python
from member.models import Member
from child.models import Child, GrowthMeasurement

# 세션과 활성 회원 확인 후 본인 소유의 아이만 조회합니다.
child = Child.objects.filter(member_id=member_id).order_by('created_at', 'child_id').first()
if child:
    child_id = child.pk
    records = GrowthMeasurement.objects.filter(child_id=child_id)
```

| 모델 | 테이블 | PK | FK |
|---|---|---|---|
| Member | member | member_id (UUID) | 없음 |
| Child | child | child_id (BIGINT) | member_id → member.member_id |
| GrowthMeasurement | growth_measurement | growth_id (BIGINT) | child_id → child.child_id |

다른 앱의 FK는 문자열 `'child.Child'`로 참조할 수 있습니다. 아이 등록은 `child:child_register`, 수정은 `child:child_update`에 child_id를 전달합니다. 회원 ID를 폼에서 받지 않습니다.
