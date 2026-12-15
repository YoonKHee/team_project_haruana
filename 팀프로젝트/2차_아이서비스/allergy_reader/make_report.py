"""
MAST 형식 예시 결과지 생성기 (우리 프로젝트 표준 양식)

- 실제 검사 기관의 결과지가 아니에요. 공개된 해외 샘플 리포트와 MAST 결과 구성(항목, 측정값, class 0~6)을 본떠 만든 "예시 양식"이에요.
- 값은 무작위로 채우고, 정답(라벨)을 JSON으로 함께 저장해요. 이 데이터로 판독 모델을 학습해요.

실행
    python make_report.py                 # 예시 1장 (sample_report.png)
    python make_report.py --n 500         # 학습용 500장 (dataset/ 폴더)
"""

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent

# ===== 양식 설정 =====
W, H = 1240, 1754  # A4 비율 (150dpi)
FONT_PATHS = [
    "C:/Windows/Fonts/malgun.ttf",                       # 윈도우 맑은 고딕
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",   # 리눅스 나눔고딕
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",      # 리눅스 기본 CJK
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",        # 맥
]

# 영유아에게 흔한 식품 항목 + 흡입 항목 일부 (코드는 국제 표기를 따름)
ALLERGENS = [
    ("f1", "달걀흰자", "Egg white"), ("f75", "달걀노른자", "Egg yolk"), ("f2", "우유", "Milk"),
    ("f4", "밀", "Wheat"), ("f13", "땅콩", "Peanut"), ("f14", "대두", "Soybean"),
    ("f24", "새우", "Shrimp"), ("f23", "게", "Crab"), ("f3", "대구", "Codfish"),
    ("f206", "고등어", "Mackerel"), ("f11", "메밀", "Buckwheat"), ("f256", "호두", "Walnut"),
    ("f27", "쇠고기", "Beef"), ("f26", "돼지고기", "Pork"), ("f83", "닭고기", "Chicken"),
    ("f95", "복숭아", "Peach"), ("f25", "토마토", "Tomato"),
    ("d1", "집먼지진드기", "D. pteronyssinus"), ("e1", "고양이털", "Cat dander"), ("e5", "개털", "Dog dander"),
]

# class별 측정값 구간 (IU/mL). 검사 기관마다 조금 다를 수 있어요.
CLASS_RANGES = {0: (0.00, 0.35), 1: (0.35, 0.70), 2: (0.70, 3.50), 3: (3.50, 17.50),
                4: (17.50, 50.00), 5: (50.00, 100.00), 6: (100.00, 150.00)}
CLASS_WEIGHTS = {0: 55, 1: 15, 2: 12, 3: 9, 4: 5, 5: 2, 6: 2}

# 표 위치 (모델이 칸을 잘라낼 때 쓰는 좌표)
TABLE_X = [70, 140, 240, 470, 760, 930, 1010]   # No, 코드, 항목, 영문, 결과, Class, 그래프 시작
TABLE_RIGHT = 1170
ROW_TOP, ROW_H = 430, 52


def font(size):
    for p in FONT_PATHS:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def cell_box(row, col):
    """row번째 행, col번째 칸의 좌표 (x1, y1, x2, y2)"""
    x1 = TABLE_X[col]
    x2 = TABLE_X[col + 1] if col + 1 < len(TABLE_X) else TABLE_RIGHT
    y1 = ROW_TOP + row * ROW_H
    return (x1, y1, x2, y1 + ROW_H)


def draw_report(values, info):
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    f_title, f_head, f_body, f_small = font(40), font(24), font(24), font(19)
    ink, line, gray = (20, 20, 20), (120, 120, 120), (90, 90, 90)

    d.text((70, 70), "다중 알레르기 검사 (MAST) 결과 보고서", font=f_title, fill=ink)
    d.text((70, 130), "※ 프로젝트용 예시 양식 · 실제 검사 결과가 아닙니다", font=f_small, fill=(180, 40, 40))
    d.line((70, 175, TABLE_RIGHT, 175), fill=ink, width=3)

    rows = [("이름", info["name"]), ("생년월일", info["birth"]), ("성별", info["sex"]),
            ("검사일", info["test_date"]), ("검체", "혈청 (Serum)"), ("총 IgE", f'{info["total_ige"]} IU/mL')]
    for i, (k, v) in enumerate(rows):
        x = 70 + (i % 3) * 370
        y = 200 + (i // 3) * 50
        d.text((x, y), f"{k}: {v}", font=f_head, fill=ink)
    d.line((70, 320, TABLE_RIGHT, 320), fill=line, width=1)

    heads = ["No", "코드", "항목", "Allergen", "결과(IU/mL)", "Class"]
    for col, h in enumerate(heads):
        d.text((TABLE_X[col] + 6, 375), h, font=f_head, fill=ink)
    for k in range(7):  # 막대 칸 위에 0~6 숫자
        d.text((TABLE_X[6] + 8 + k * 21 + 3, 380), str(k), font=f_small, fill=ink)
    d.line((70, ROW_TOP - 8, TABLE_RIGHT, ROW_TOP - 8), fill=ink, width=2)

    for r, ((code, ko, en), (val, cls)) in enumerate(zip(ALLERGENS, values)):
        y = ROW_TOP + r * ROW_H
        if r % 2:
            d.rectangle((70, y, TABLE_RIGHT, y + ROW_H), fill=(246, 246, 246))
        cells = [str(r + 1), code, ko, en, f"{val:.2f}", str(cls)]
        for col, t in enumerate(cells):
            d.text((TABLE_X[col] + 8, y + 12), t, font=f_body, fill=ink)
        # class 막대 (0~6 칸 중 class만큼 채움)
        bx = TABLE_X[6] + 8
        for k in range(7):
            x = bx + k * 21
            d.rectangle((x, y + 16, x + 17, y + 36), outline=gray, fill=(60, 60, 60) if k < cls else None)

    end_y = ROW_TOP + len(ALLERGENS) * ROW_H
    d.line((70, end_y + 4, TABLE_RIGHT, end_y + 4), fill=ink, width=2)
    legend = "Class 기준(IU/mL): 0 <0.35 | 1 0.35~0.7 | 2 0.7~3.5 | 3 3.5~17.5 | 4 17.5~50 | 5 50~100 | 6 ≥100"
    d.text((70, end_y + 30), legend, font=f_small, fill=gray)
    d.text((70, end_y + 62), "결과는 알레르기 감작 여부를 보여주며, 최종 진단은 증상과 함께 전문의가 판단합니다.", font=f_small, fill=gray)
    return img


def random_values():
    classes, weights = list(CLASS_WEIGHTS), list(CLASS_WEIGHTS.values())
    out = []
    for _ in ALLERGENS:
        c = random.choices(classes, weights)[0]
        lo, hi = CLASS_RANGES[c]
        out.append((round(random.uniform(lo, hi - 0.01), 2), c))
    return out


def random_info():
    birth = date.today() - timedelta(days=random.randint(120, 1000))
    return {"name": random.choice(["김예시", "이예시", "박예시", "최예시"]),
            "birth": birth.isoformat(), "sex": random.choice(["남", "여"]),
            "test_date": (date.today() - timedelta(days=random.randint(1, 90))).isoformat(),
            "total_ige": round(random.uniform(5, 300), 1)}


def photo_like(img):
    """폰으로 찍은 것처럼: 살짝 회전, 흐림, 밝기 변화"""
    img = img.rotate(random.uniform(-2, 2), expand=False, fillcolor="white")
    if random.random() < 0.5:
        img = img.filter(ImageFilter.GaussianBlur(random.uniform(0.3, 1.2)))
    f = random.uniform(0.8, 1.05)
    return img.point(lambda p: max(0, min(255, int(p * f))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=0, help="학습용으로 만들 장수 (0이면 예시 1장)")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    random.seed(args.seed)

    if args.n == 0:
        img = draw_report(random_values(), random_info())
        img.save(HERE / "sample_report.png")
        print("저장:", HERE / "sample_report.png")
        return

    out = HERE / "dataset"
    out.mkdir(exist_ok=True)
    labels = []
    for i in range(args.n):
        vals, info = random_values(), random_info()
        name = f"report_{i:04d}.png"
        photo_like(draw_report(vals, info)).save(out / name)
        labels.append({"file": name, "items": [
            {"code": c, "allergen": ko, "value": v, "class": k}
            for (c, ko, _), (v, k) in zip(ALLERGENS, vals)]})
    (out / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{args.n}장 저장: {out}")


if __name__ == "__main__":
    main()
