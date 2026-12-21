# mompa(맘빠)

팀 프로젝트 공통 Django 초기본 — 2026-12-17

AI 육아 예측 및 생활 기록 서비스의 홈페이지와 공통 템플릿입니다. 현재는 화면 시연용이며 실제 회원 인증, 아이 등록, DB 연동, AI 예측, 자동 일정 계산, 업로드는 구현 전입니다.

## 실행 (Windows)

manage.py가 있는 폴더에서 실행합니다.

```powershell
# 선택: 가상환경 생성 및 활성화
python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

팀의 Python 3.13 환경 및 requirements.txt(Django 6.1.2) 기준입니다.

| URL | 시연 화면 |
|---|---|
| http://127.0.0.1:8000/ | 비로그인 |
| http://127.0.0.1:8000/demo/no-child/ | 로그인·아이 미등록 |
| http://127.0.0.1:8000/demo/with-child/ | 로그인·아이 등록 |

로그인 시연 주소는 DEBUG=True일 때 직접 접속합니다. 실제 로그인 상태가 아닙니다.

## 공통 구조

- mompa/: 프로젝트 설정 및 전체 URL
- home/templates/home/base.html: 공통 헤더/푸터/레이아웃/CSS/JS
- home/templates/home/landing.html: 비로그인
- home/templates/home/index.html: 등록 여부를 분기하는 로그인 시연
- static/home/: Pretendard, 로고 및 이미지
- docs/: 팀 공통 개발 및 UI/UX 가이드

각 팀원은 하나의 공통 프로젝트에서 담당 앱을 추가하고 해당 앱의 templates/앱명/ 아래에 HTML을 작성합니다. base.html을 상속하며, static은 최상위 static/앱명/에 관리합니다.

## 공유 문서

docs 폴더에 아래 두 문서를 넣어 사용합니다.

1. [팀원 개발 가이드](docs/01_팀원_개발가이드.md)
2. [공통 UI/UX 디자인 가이드](docs/02_공통_UIUX_디자인가이드.md)

## 공유 전 확인

- 빈 db.sqlite3와 __pycache__ 등 로컬 생성 파일은 제외 권장합니다.
- 공통 파일 변경은 팀에 공유하며 서로의 앱을 임의로 덮어쓰지 않습니다.
- 현재 manage.py check 오류 0건, 3개 홈 시연 URL 응답 200. 자동 테스트는 아직 0건이며 실제 기능 테스트는 개발 후 진행합니다.
