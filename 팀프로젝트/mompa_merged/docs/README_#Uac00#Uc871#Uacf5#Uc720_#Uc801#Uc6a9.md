# mompa 가족 공유 모델 v0.1 (2026-12-28)

## 작업 범위
- 최신 사용자 제공 2021228_01_mompa.zip 사본과 DB 설계도 v1.4 기준.
- family 앱의 FamilyGroup(5열), FamilyMember(12열), InviteCode(6열) 모델 및 초기 마이그레이션, 모델 테스트만 제공.
- 기존 회원·아이·일정 모델 및 DB 구조는 변경하지 않음. 초대 생성/검증/승인 UI, 권한 조회 서비스 및 회원 초대 어댑터 연결은 아직 구현하지 않음.
- ZIP에는 family 앱과 이 안내만 포함한다. 기존 DB·settings.py 전체 파일·.env·캐시는 포함하지 않는다.

## 실제 프로젝트 적용
1. manage.py가 위치한 프로젝트 폴더에 family/를 추가한다. 팀원의 family 앱이나 같은 DB 테이블이 있다면 덮어쓰지 말고 모델 및 마이그레이션 비교 후 합친다.
2. mompa/settings.py 의 INSTALLED_APPS에 기존 앱을 유지한 채 'family.apps.FamilyConfig' 한 줄을 추가한다.
3. 기존 앱 마이그레이션이 정상 적용된 상태인지 확인한다.
4. 아래 명령으로 family 앱만 적용한다.

```powershell
python manage.py check
python manage.py makemigrations family --check --dry-run
python manage.py migrate family --plan
python manage.py migrate family
python manage.py test
```

제공된 family/migrations/0001_initial.py를 그대로 공유한다. 기존 migration을 삭제하거나 DB를 초기화하지 않는다. 실제 환경의 child/member 마이그레이션 이력이 다르면 dependency를 확인한다. 실제 살아 있는 데이터의 변경 직전 백업 정책은 팀 협의에 따른다.

## 모델 구현 선택 및 통합 전 확인 사항
- PK/FK 및 컬럼명·수는 기존 DB 설계도와 일치. 외래키 삭제는 PROTECT, 가족 기록 중복 방지(group+member).
- 그룹 소유 회원은 현재 아이의 등록 회원으로 제한. 아이별 그룹 하나라는 제약은 설계에 없어 추가하지 않음.
- 상태 pending/approved/rejected/removed, 기본 pending. 승인되지 않은 상태의 권한은 모두 False; 승인 시 승인일 필수. 권한 부여·회수 서비스는 후속 구현 대상.
- 초대코드 해시만 저장할 컬럼을 제공하며 실제 원문 해싱/발급/만료 검사 서비스는 미구현. 기본 비활성(False), 그룹별 활성 코드 최대 한 개. 새로운 코드 활성화 전 기존 코드를 비활성화하는 트랜잭션은 후속 작업.
- 기존 설계의 relation VARCHAR(20)를 유지. 현재 member/views.py의 직접 입력 허용 길이 30자와 불일치하므로, 어댑터 연결 전에 팀과 20/30자 중 확정 필요.
- FAMILY_INVITE_BACKEND 설정, 승인된 가족의 아이 접근 제어, 아이 자동 그룹 생성 등의 기능은 연결하지 않는다. 기존 로그인/아이 선택의 권한 검증을 우회하지 않는다.
- 기존 프로젝트에 일정 앱 selection_group 필드의 모델/마이그레이션 차이가 있어 전체 makemigrations --check --dry-run에서 schedule.0003이 제안됨을 원본에서도 재현했다. 본 패치와 무관하므로 해당 앱은 변경하지 않았다. family 앱에 대한 동 검사는 변경 없음.

## 검증 (Django 5.2.18, 검토 환경 Python 3.12)
- 사용자가 준 DB 사본에 family.0001_initial 정상 적용.
- family_group / family_member / invite_code 컬럼 5 / 12 / 6, 각각 빈 테이블.
- 기존 Member 1, Child 2, GrowthMeasurement 1, ScheduleRule 61, ChildSchedule 3행의 모든 값 유지.
- 실제 사본 SQLite integrity_check 정상, foreign_key_check 위반 0건.
- Django check 오류 0, 신규 family 모델 검사 및 테스트 7개 포함 전체 35개 통과.
- 원본 DB와 작업 중 사용자 실제 프로젝트의 DB는 변경하지 않았다.
