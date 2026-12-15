"""
우리 아기 AI 매니저 - 시연용 예시 데이터 생성

실행 방법 (Python 3.10 이상, 추가 설치 없음)
    python generate_sample_data.py
    python generate_sample_data.py --babies 20 --days 14 --seed 7

만들어지는 파일 (output 폴더)
    babies.csv          예시 아기 프로필
    family_members.csv  예시 가족 (엄마, 아빠, 조부모)
    daily_logs.csv      수면·수유·기저귀 기록 (시간 예측 모델 학습용)
    allergies.csv       예시 피검사 결과 (항목별 class 0~6, 측정값 kU/L)
    growth_records.csv  키·몸무게 기록 (성장도표 CSV가 있을 때만)

주의
- 모든 데이터는 실제 아이가 아닌 "예시"예요. 모든 행에 is_sample=1 을 넣었어요.
  화면과 발표에서 반드시 "예시 데이터"라고 표시하세요.
- 수면·수유 간격은 아래 PATTERNS 의 가정값으로 만들어요.
  일반적인 영아 권장 범위를 참고한 값이라, 기획서에 쓸 때는 공식 출처를 확인해서 적으세요.
- 키·몸무게는 질병관리청 성장도표 데이터가 있어야 만들 수 있어요.
  growth_reference.csv (컬럼: sex, month, height_p50, height_sd, weight_p50, weight_sd) 를
  이 파일과 같은 폴더에 두면 그 값을 기준으로 만들어요. 없으면 건너뛰어요.
"""

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"

# ===== 가정값 (팀에서 근거를 확인한 뒤 고치세요) =====
# 개월 수 구간별 수유 간격(시간), 하루 총 수면(시간), 낮잠 횟수, 하루 기저귀 횟수
PATTERNS = [
    # (시작 개월, 끝 개월, 수유 간격 범위, 하루 수면 범위, 낮잠 횟수 범위, 기저귀 범위, 1회 수유량 ml 범위)
    (0, 1, (2.0, 3.0), (14, 17), (4, 6), (8, 12), (60, 100)),
    (2, 3, (2.5, 3.5), (14, 16), (3, 5), (6, 10), (100, 160)),
    (4, 6, (3.0, 4.0), (12, 15), (3, 4), (5, 8), (150, 220)),
    (7, 12, (3.5, 4.5), (12, 15), (2, 3), (5, 7), (180, 240)),
]

ALLERGENS = ["달걀", "우유", "땅콩", "대두", "밀", "새우", "게", "고등어", "복숭아", "토마토", "메밀", "호두"]
# 피검사 결과는 특이 IgE class 0~6 (12/2 팀 결정, 처음 기준 1~5에서 변경)
# class별 측정값 구간(kU/L). 검사 기관마다 조금 다를 수 있어요.
CLASS_RANGES = {0: (0.05, 0.35), 1: (0.35, 0.7), 2: (0.7, 3.5), 3: (3.5, 17.5),
                4: (17.5, 50.0), 5: (50.0, 100.0), 6: (100.0, 150.0)}
# 예시 분포: 대부분 class 0~1, 일부만 2 이상
GRADE_WEIGHTS = {0: 60, 1: 15, 2: 12, 3: 7, 4: 4, 5: 1, 6: 1}
# 양성 기준값 (연구에서 흔히 쓰는 class 2 이상). 서비스에서는 관리자 설정으로 바꿀 수 있게 하세요
POSITIVE_CLASS = 2

NAMES = ["하준", "서윤", "도윤", "지우", "시우", "하윤", "이준", "서아", "은우", "지안",
         "유준", "하은", "선우", "수아", "연우", "윤서", "로운", "채아", "이안", "시아"]


def pattern_for(month: int):
    for lo, hi, *rest in PATTERNS:
        if lo <= month <= hi:
            return rest
    return PATTERNS[-1][2:]


def months_between(birth: date, day: date) -> int:
    m = (day.year - birth.year) * 12 + (day.month - birth.month)
    if day.day < birth.day:
        m -= 1
    return max(m, 0)


def make_babies(n: int, today: date):
    babies = []
    for i in range(n):
        age_days = random.randint(10, 360)
        babies.append({
            "baby_id": i + 1,
            "name": f"{NAMES[i % len(NAMES)]}(예시)",
            "sex": random.choice(["M", "F"]),
            "birth_date": (today - timedelta(days=age_days)).isoformat(),
            "is_sample": 1,
        })
    return babies


def make_family(babies):
    rows, uid = [], 1
    for b in babies:
        members = [("엄마", "친가", "쓰기"), ("아빠", "친가", "쓰기")]
        if random.random() < 0.6:
            members.append(("할머니", random.choice(["친가", "외가"]), "보기"))
        for role, side, perm in members:
            rows.append({"user_id": uid, "baby_id": b["baby_id"], "role": role,
                         "side": side if role.startswith("할") else "",
                         "permission": perm, "is_sample": 1})
            uid += 1
    return rows


def make_logs(babies, days: int, today: date):
    rows, log_id = [], 1
    start_day = today - timedelta(days=days)
    for b in babies:
        birth = date.fromisoformat(b["birth_date"])
        t = datetime.combine(max(start_day, birth), datetime.min.time()) + timedelta(hours=random.uniform(0, 2))
        end = datetime.combine(today, datetime.min.time())
        while t < end:
            month = months_between(birth, t.date())
            (gap_lo, gap_hi), (sleep_lo, sleep_hi), (nap_lo, nap_hi), (dia_lo, dia_hi), (ml_lo, ml_hi) = pattern_for(month)
            # 수유
            amount = round(random.uniform(ml_lo, ml_hi) / 10) * 10
            rows.append({"log_id": log_id, "baby_id": b["baby_id"], "kind": "수유",
                         "started_at": t.isoformat(timespec="minutes"),
                         "ended_at": (t + timedelta(minutes=random.randint(10, 30))).isoformat(timespec="minutes"),
                         "amount_ml": amount, "is_sample": 1})
            log_id += 1
            # 수유 뒤 기저귀 (하루 횟수에 맞춰 확률로)
            feeds_per_day = 24 / ((gap_lo + gap_hi) / 2)
            if random.random() < min(0.9, ((dia_lo + dia_hi) / 2) / feeds_per_day):
                d = t + timedelta(minutes=random.randint(20, 60))
                rows.append({"log_id": log_id, "baby_id": b["baby_id"], "kind": "기저귀",
                             "started_at": d.isoformat(timespec="minutes"), "ended_at": "",
                             "amount_ml": "", "is_sample": 1})
                log_id += 1
            # 수유 뒤 잠 (밤에는 길게, 낮에는 짧게)
            gap = random.uniform(gap_lo, gap_hi)
            hour = t.hour
            night = hour >= 20 or hour < 6
            # 하루 총 수면이 PATTERNS 범위에 들어가도록, 간격 중 잠자는 비율을 정해요 (밤에 더 길게)
            share = random.uniform(sleep_lo, sleep_hi) / 24
            sleep_h = gap * min(0.92, share * (1.25 if night else 0.85))
            s = t + timedelta(minutes=random.randint(15, 40))
            rows.append({"log_id": log_id, "baby_id": b["baby_id"], "kind": "수면",
                         "started_at": s.isoformat(timespec="minutes"),
                         "ended_at": (s + timedelta(hours=sleep_h)).isoformat(timespec="minutes"),
                         "amount_ml": "", "is_sample": 1})
            log_id += 1
            # 밤에는 수유 간격이 조금 길어져요
            t = t + timedelta(hours=gap * (1.25 if night and month >= 2 else 1.0))
    return rows


def make_allergies(babies, today: date):
    rows, aid = [], 1
    grades, weights = list(GRADE_WEIGHTS), list(GRADE_WEIGHTS.values())
    for b in babies:
        if random.random() < 0.5:  # 절반의 아기만 피검사 결과가 있다고 가정
            continue
        test_day = today - timedelta(days=random.randint(1, 60))
        for item in random.sample(ALLERGENS, k=random.randint(6, len(ALLERGENS))):
            g = random.choices(grades, weights)[0]
            lo, hi = CLASS_RANGES[g]
            rows.append({"allergy_id": aid, "baby_id": b["baby_id"], "allergen": item, "grade": g,
                         "value_kul": round(random.uniform(lo, hi), 2),
                         "reactive": int(g >= POSITIVE_CLASS), "source": "피검사 결과지(예시)",
                         "test_date": test_day.isoformat(), "is_sample": 1})
            aid += 1
    return rows


def load_growth_reference():
    path = HERE / "growth_reference.csv"
    if not path.exists():
        return None
    ref = {}
    with path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            ref[(r["sex"], int(r["month"]))] = {k: float(r[k]) for k in ("height_p50", "height_sd", "weight_p50", "weight_sd")}
    return ref


def make_growth(babies, ref, today: date):
    rows, gid = [], 1
    for b in babies:
        birth = date.fromisoformat(b["birth_date"])
        z_h, z_w = random.gauss(0, 1), random.gauss(0, 1)  # 아기마다 자기 백분위를 유지
        for m in range(0, months_between(birth, today) + 1):
            r = ref.get((b["sex"], m))
            if not r:
                continue
            rows.append({"growth_id": gid, "baby_id": b["baby_id"],
                         "measured_at": (birth + timedelta(days=round(m * 30.44))).isoformat(),
                         "month": m,
                         "height_cm": round(r["height_p50"] + (z_h + random.gauss(0, 0.15)) * r["height_sd"], 1),
                         "weight_kg": round(r["weight_p50"] + (z_w + random.gauss(0, 0.15)) * r["weight_sd"], 2),
                         "is_sample": 1})
            gid += 1
    return rows


def write_csv(name, rows):
    if not rows:
        return 0
    OUT.mkdir(exist_ok=True)
    with (OUT / name).open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description="예시 데이터 생성")
    ap.add_argument("--babies", type=int, default=10)
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--seed", type=int, default=42, help="같은 seed면 항상 같은 데이터가 나와요")
    args = ap.parse_args()
    random.seed(args.seed)
    today = date.today()

    babies = make_babies(args.babies, today)
    counts = {
        "babies.csv": write_csv("babies.csv", babies),
        "family_members.csv": write_csv("family_members.csv", make_family(babies)),
        "daily_logs.csv": write_csv("daily_logs.csv", make_logs(babies, args.days, today)),
        "allergies.csv": write_csv("allergies.csv", make_allergies(babies, today)),
    }
    ref = load_growth_reference()
    if ref:
        counts["growth_records.csv"] = write_csv("growth_records.csv", make_growth(babies, ref, today))
    else:
        print("growth_reference.csv 가 없어서 키·몸무게 기록은 건너뛰었어요. (README 참고)")

    for name, n in counts.items():
        print(f"{name:20s} {n:6d}행")
    print(f"저장 위치: {OUT}")


if __name__ == "__main__":
    main()
