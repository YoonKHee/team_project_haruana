# mompa (맘빠)

AI 기반 영유아 육아 예측 및 생활기록 서비스 — 팀 공통 Django 프로젝트

- 기준일: 2026-12-21
- 기준 소스: `mompa_2026_12_21_02.zip`
- DB 설계: v1.3 (전체 설계 30개 테이블, 218개 컬럼, 43개 FK)

## 1. 개발 환경

| 구분 | 환경 |
|---|---|
| Python | 3.13.15 |
| Django | 5.2.18 |
| DB | SQLite |
| 이미지 처리 | Pillow 12.3.0 |
| 환경변수 | python-dotenv |
| 시간대 | Asia/Seoul |
| 개발 환경 | Windows / VS Code |

실제 설치 의존성은 프로젝트의 `requirements.txt`를 기준으로 합니다.

## 2. 처음 실행하는 방법 (Windows PowerShell)

압축을 해제한 후 `manage.py`가 있는 최상위 폴더에서 실행합니다.

```powershell
# 가상환경 생성 (최초 1회)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 의존성 설치
python -m pip install -r requirements.txt

# DB 적용 및 시스템 검사
python manage.py migrate
python manage.py check

# 개발 서버 실행
python manage.py runserver
```

브라우저에서 http://127.0.0.1:8000/ 에 접속합니다.

### 기존 개발 DB를 사용하는 경우

기존 `home.0001_initial`까지만 적용된 DB에는 이번 마이그레이션 과정에서 아이 프로필·성장기록 테이블이 삭제 후 재생성됩니다. 보존할 데이터가 있다면 적용하지 말고 공통 담당자와 협의하세요. 테스트 데이터만 있으며 삭제가 승인된 경우 DB를 백업하고 다음 명령을 실행합니다.

```powershell
python manage.py migrate --plan
python manage.py migrate
```

기존 회원정보와 관리자 계정은 보존하는 설계입니다. 이미 적용된 최신 DB에는 마이그레이션을 다시 실행할 필요가 없습니다. 과거 마이그레이션 파일을 임의로 삭제하거나 DB 전체를 초기화하지 마세요.

### 이메일 인증 환경변수

프로젝트 루트의 `.env`에서 시연용 이메일 발송 설정을 관리합니다. 기존에 팀에서 전달받은 시연용 계정이 있다면 해당 설정을 사용합니다. 새로 설정할 경우 아래 변수명과 같은 형식을 사용하세요.

```dotenv
naver_email=시연용_이메일
naver_key=시연용_SMTP_인증키
```

설정이 없거나 올바르지 않으면 실제 이메일 발송이 실패할 수 있습니다. 개인 계정이나 재사용 중인 비밀번호를 넣지 말고, 시연용 계정 정보는 승인된 팀원에게만 전달하며 Git에 커밋하지 않습니다.

### 관리자 페이지

새로 만든 로컬 DB에서 Django 관리자 계정이 필요한 경우:

```powershell
python manage.py createsuperuser
```

http://127.0.0.1:8000/admin/ 에 접속합니다. Django 관리자 계정과 서비스의 일반 회원(Member)은 서로 다른 계정입니다.

아이디 및 비번은 .env에 있습니다.

## 3. 현재 주요 URL

| URL | 기능 |
|---|---|
| `/` | 비로그인 랜딩 페이지 |
| `/member/signup/` | 일반 회원가입 |
| `/member/login/` | 로그인 |
| `/member/logout/` | 로그아웃 |
| `/home/<member_id>/` | 로그인 회원의 홈페이지 (UUID) |
| `/child/child_register/` | 아이 등록 |
| `/child/child_update/<child_id>/` | 아이 정보 수정 (정수 PK) |
| `/admin/` | 관리자 |

회원 홈에서 아이 등록 전후 화면을 확인합니다.

## 4. 프로젝트 구성

```text
mompa/
├── manage.py
├── requirements.txt
├── README.md
├── AGENTS.md
├── mompa/                       # 프로젝트 설정 및 공통 URL
├── home/                        # 메인페이지 및 공통 레이아웃
│   ├── views.py
│   ├── urls.py
│   └── templates/home/
│       ├── base.html
│       ├── index.html
│       └── landing.html
├── member/                      # 회원가입, 이메일 인증, 로그인
│   ├── models.py
│   ├── views.py
│   ├── urls.py
│   └── templates/
│       ├── login.html
│       └── signup.html
├── child/                       # 아이 프로필 및 성장기록
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   ├── migrations/
│   └── templates/child/
│       ├── child_register.html
│       └── child_update.html
├── static/                      # 디자인 리소스
├── media/                       # 사용자 업로드 (업로드 후 생성)
└── docs/                        # 공통 개발 문서
```

신규 앱의 HTML은 `앱명/templates/앱명/`에 작성하고 `home/base.html`을 상속합니다. 기존 member 템플릿 경로는 유지합니다.

## 5. 현재 구현 범위

| 영역 | 상태 |
|---|---|
| 일반 회원가입, 이메일 인증, 닉네임 중복 검사 | 구현 |
| 세션 로그인·로그아웃, 활성 회원 및 접근 권한 검증 | 구현 |
| 가입 유형 (엄마·아빠·기타 가족) 선택 | 구현 |
| 아이 등록·수정, 사진 등록·미리보기 | 구현 |
| 등록·수정 시 성장기록 선택 입력 및 신규 기록 누적 | 구현 |
| 회원별 아이 프로필, 생후 일수, 최신 키·몸무게 및 측정일 출력 | 구현 |
| 다자녀 등록 및 개별 수정 | 구현 |
| 대표 아이 전환 | 추후 구현 (현재 최초 등록 아이 표시) |
| 실제 가족 초대·공유 권한, 소셜 로그인 | 연동 예정 |
| 일정관리 | 아이별 일정 조회, 완료일 등록·수정·취소, 회원 홈의 다가오는 일정 연동 |
| 성장기록 전체 이력·그래프, AI 예측, 생활기록 | 추후 구현 또는 연동 |

AI 예측 카드의 예상 시간과 최근 생활기록은 예시 데이터입니다.

## 6. 팀원 공통 모델 연동

```python
from member.models import Member
from child.models import Child, GrowthMeasurement
```

| 모델 | DB 테이블 | PK | FK |
|---|---|---|---|
| Member | member | member_id (UUID) | - |
| Child | child | child_id (BIGINT) | member_id |
| GrowthMeasurement | growth_measurement | growth_id (BIGINT) | child_id |

Member → Child → GrowthMeasurement 각각 1:N 관계이며 현재 삭제 정책은 PROTECT입니다.

### 로그인 회원 및 아이 조회 예시

```python
member_id = request.session.get('session_id')

# 로그인 및 활성 회원을 서버에서 확인한 후 조회합니다.
if member_id and Member.objects.filter(
    member_id=member_id, is_active=True
).exists():
    child = Child.objects.filter(
        member_id=member_id
    ).order_by('created_at', 'child_id').first()
    if child:
        child_id = child.pk
        records = GrowthMeasurement.objects.filter(child_id=child_id)
```

이 예시는 현재 등록 회원 본인의 아이를 조회하는 방식입니다. 다른 회원의 아이를 URL이나 폼의 ID만으로 조회·수정하면 안 됩니다. 가족 공유 권한은 별도 정책이 확정된 후 연결합니다.

신규 앱에서 아이를 FK로 참조할 때 모델을 중복 정의하지 않습니다.

```python
child = models.ForeignKey('child.Child', on_delete=models.PROTECT)
```

각 담당 기능의 삭제 정책은 팀과 별도 협의합니다.

### 성장기록 정책

- 키(cm), 몸무게(kg), 머리둘레(cm)는 각각 선택 입력이며 미입력값은 NULL입니다.
- 성장기록 생성 시 최소 하나 이상 입력하고 양수만 허용합니다.
- 측정일은 출생일 이후 또는 당일이며 미래 날짜는 허용하지 않습니다.
- 같은 날 여러 기록을 저장할 수 있으며, 기존 기록을 덮어쓰지 않습니다.
- 최신값은 항목별로 측정일 내림차순, 성장기록 PK 내림차순으로 조회합니다.
- 생후 일수는 출생 당일을 0일로 계산합니다.

## 7. 팀 공통 개발 규칙

1. 기존 프로젝트에서 담당 앱만 추가하고, `settings.py`와 공통 URL에 필요한 항목만 연결합니다.
2. `home/base.html`, 공통 헤더·푸터, Pretendard 및 확정 디자인을 유지합니다.
3. 담당 앱의 코드와 데이터 모델을 중복 작성하지 않으며 공통 모델을 참조합니다.
4. 공통 파일·DB 설계의 변경은 팀원에게 사전 공유합니다.
5. 마이그레이션 파일을 보존하고 신규 DB 변경을 함께 공유합니다.
6. 작업 완료 시 수정 파일, 실행 방법, 검증 결과와 미완료 사항을 기록합니다.

### 필수 참고 문서

- [AGENTS.md](AGENTS.md)
- [팀원 개발 가이드](docs/01_팀원_개발가이드.md)
- [공통 UI/UX 디자인 가이드](docs/02_공통_UIUX_디자인가이드.md)
- [통합 DB 설계도 v1.3](docs/2026-12-16_DB설계도.md)

개발가이드의 초기 시연 단계 설명과 Django 6.1.2 표기는 오래된 내용입니다. 실행 환경과 현재 URL, 공통 모델 경로는 이 README와 최신 소스코드 및 requirements.txt를 우선합니다.

## 8. 공유 및 검증 주의사항

- 팀원 공유용 기본 소스에는 개인·실제 회원 데이터가 있는 DB, 업로드 사진, 백업 DB, 가상환경, 캐시 파일을 넣지 않는 것을 권장합니다. 필요한 테스트 데이터는 각자의 로컬 DB에서 별도로 등록합니다.
- 시연용 이메일 설정을 팀 내부에서 공유하는 경우에도 비밀번호는 README나 Git에 기록하지 않습니다.
- 코덱스 작업 보고에서는 시스템 검사, 마이그레이션, 등록·수정 및 권한 테스트가 통과했습니다. 최신 압축본 검토에서는 Python 문법 36개 파일, SQLite 무결성 및 FK 불일치 0건을 확인했습니다.
- 실제 브라우저와 모바일 화면, 실제 사진 파일 업로드는 추가 검증이 필요합니다. 최신 압축본에 child 자동 테스트 파일이 별도로 포함되어 있지 않습니다.

