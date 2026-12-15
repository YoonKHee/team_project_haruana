# 예시 데이터 (우리 아기 AI 매니저)

실제 아기 데이터는 개인정보라 구할 수 없어서, 시연과 모델 학습에 쓸 **예시 데이터**를 만들어요.
모든 행에 `is_sample=1`이 들어가요. 화면과 발표에서 "예시 데이터"라고 꼭 표시하세요.

## 실행

```bash
python generate_sample_data.py
```

옵션: `--babies 20`(아기 수), `--days 14`(기록 기간), `--seed 42`(같은 값이면 같은 결과)

## 만들어지는 파일 (`output/`)

| 파일 | 내용 | 쓰는 곳 |
| --- | --- | --- |
| babies.csv | 아기 프로필 (이름, 성별, 생일) | Baby |
| family_members.csv | 엄마·아빠·조부모, 역할과 권한 | FamilyMember |
| daily_logs.csv | 수면·수유·기저귀 기록 | DailyLog, 시간 예측 모델 |
| allergies.csv | 피검사 항목별 class 0~6과 측정값(kU/L), class 2 이상이면 reactive=1 | Allergy |
| growth_records.csv | 개월별 키·몸무게 | GrowthRecord (성장도표가 있을 때만) |

## 가정값

수면·수유 간격은 `generate_sample_data.py` 맨 위 `PATTERNS`에 있어요.
일반적인 영아 권장 범위를 참고한 값이라, 기획서에 쓸 때는 공식 출처를 확인해서 고치세요.

## 키·몸무게를 만들려면

1. 질병관리청 성장도표 누리집에서 **성장도표 다운로드 → 2017 소아청소년 성장도표 기본자료 → 성장도표 데이터 테이블.xls**를 받으세요.
   (해외 서버에서는 다운로드가 막혀 있어서 PC에서 받아야 해요.)
2. 엑셀을 저장소에 올려 주면, 아래 형식의 `growth_reference.csv`로 바꾸는 코드를 만들어요.

| sex | month | height_p50 | height_sd | weight_p50 | weight_sd |
| --- | --- | --- | --- | --- | --- |
| M | 0 | (성장도표 값) | … | … | … |
