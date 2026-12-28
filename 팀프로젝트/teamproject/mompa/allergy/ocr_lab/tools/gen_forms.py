"""가짜 결과지 새 양식 생성기 (OCR 시험용 · 예시 · 가짜 데이터)
코드: Claude / 기준값: 직접 실험으로 정하기

양식 4종 × 2~3장 = 10장 (A4 세로 · 1588×2246px ≈ 192dpi · samples/r101 과 같은 크기)
  (a) 세로표 변형 form_a1~a3 : 열 순서 · 줄 간격 · 글꼴 크기가 장마다 다름
  (b) 가로표     form_b1~b2 : 한 줄에 항목 3개 / 2개
  (c) 막대그래프 form_c1~c2 : 수치 옆 Class 막대 (c1 네모 칸만 · c2 Class 숫자 + 막대)
  (d) 두 단 배열 form_d1~d3 : 왼쪽 · 오른쪽 단에 표 두 개
장마다 변형 ①~⑤ (ocr/aug.py 기울기 · 흔들림 · 그림자 · 구김 + ocr/pen.py 펜 자국)

만드는 파일 (기본 allergy/ocr_lab/data/ocr_forms/ · git 에 안 올라감 · .gitignore 'data/')
  form_a1.png · form_a1_①.jpg ~ _⑤.jpg · form_a1_rects.json · form_a1_정답.csv
  - 정답 CSV 열: page,group,code,name_en,name_ko,allergen_id,is_component,value,cls (samples/mast_003_정답.csv 와 같음)
    Total IgE 줄은 code 가 비어 있음 (eval_all 은 코드 있는 줄만 채점)
  - rects: 줄마다 {'en': 이름 칸, 'num': 수치 칸, 'c': Class 칸, 'cls': 정답 Class} · 좌표는 이미지의 1/2 (pen.py S=2)

쓰는 법 (mompa 폴더에서 · OCR 안 돌림 · 몇 초)
    python allergy/ocr_lab/tools/gen_forms.py                ← 10장 + 변형 만들고 검사
    python allergy/ocr_lab/tools/gen_forms.py --seed 7       ← 다른 값 (같은 seed 면 같은 결과)
    python allergy/ocr_lab/tools/gen_forms.py --check        ← 이미 만든 폴더 검사만
    python allergy/ocr_lab/tools/gen_forms.py --font C:/Windows/Fonts/malgun.ttf   ← 한글 글꼴 직접 지정
채점: python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms

규칙: 병원 · 환자 정보는 모두 가상 · 모든 장에 '예시 · 가짜 데이터' 워터마크 · 관리 지침 문구 넣지 않음
"""
import sys, csv, json, random, argparse
from pathlib import Path
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

LAB = Path(__file__).resolve().parent.parent              # allergy/ocr_lab
REPO = LAB.parents[4]                                     # 저장소 맨 위 (docs/claude 가 있는 곳)
DICT = REPO / 'docs' / 'claude' / '결과지_항목사전_v2.csv'
OUT = LAB / 'data' / 'ocr_forms'
sys.path.insert(0, str(LAB / 'ocr'))
from imgio import imread_u, imwrite_u                  # Windows 한글 경로('팀프로젝트') · '①' 파일 이름도 읽고 쓰게 (12/28 PC 오류)

W, H, S = 794, 1123, 2                                    # 논리 좌표(A4 96dpi) × S = 실제 픽셀
VARS = ['①', '②', '③', '④', '⑤']
CLASS_CUT = [0.35, 0.7, 3.5, 17.5, 50, 100]                # Class 0 <0.35 · 1 ~0.7 · 2 ~3.5 · 3 ~17.5 · 4 ~50 · 5 ~100 · 6 ≥100
CLASS_RANGE = {1: (0.35, 0.69), 2: (0.70, 3.49), 3: (3.50, 17.49), 4: (17.50, 49.99), 5: (50.0, 99.99), 6: (100.0, 180.0)}
BOUNDARY = {1: 0.35, 2: 0.70, 3: 3.50, 4: 17.50, 5: 50.00, 6: 100.00}   # 경계값 (구간 아래 끝 = 그 Class)

KO_FONTS = ['C:/Windows/Fonts/malgun.ttf', '/usr/share/fonts/truetype/nanum/NanumGothic.ttf',
            '/System/Library/Fonts/AppleSDGothicNeo.ttc', '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
LAT_FONTS = {  # 영문 · 숫자 글꼴 (장마다 바꿔 씀 · 없으면 한글 글꼴)
    'sans': ['C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
             '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'],
    'serif': ['C:/Windows/Fonts/times.ttf', '/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf',
              '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf'],
    'mono': ['C:/Windows/Fonts/consola.ttf', '/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf',
             '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'],
}


def cls_of(value):
    """수치 문자열 → Class ('<0.10' 같은 하한 표시는 0)"""
    if value.startswith('<'):
        return 0
    v = float(value)
    return sum(v >= t for t in CLASS_CUT)


def first_font(paths):
    for p in paths:
        if Path(p).exists():
            return p
    return None


# ─────────────────────────────────────────────
# 그리기 도우미: 논리 좌표로 그리면 S 배로 키워 그림
# ─────────────────────────────────────────────
class Page:
    def __init__(self, ko_font, lat_font):
        self.img = Image.new('RGB', (W * S, H * S), 'white')
        self.d = ImageDraw.Draw(self.img)
        self.ko, self.lat = ko_font, lat_font or ko_font
        self._cache = {}

    def font(self, size, korean):
        key = (size, korean)
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(self.ko if korean else self.lat, int(round(size * S)))
        return self._cache[key]

    def text_w(self, s, size):
        f = self.font(size, any('\uac00' <= ch <= '\ud7a3' for ch in s))
        b = f.getbbox(s)
        return (b[2] - b[0]) / S

    def text(self, x, y, s, size=10, color=(20, 20, 20), align='l', w=0, h=0, bold=False):
        """칸 (x, y, w, h) 안에 글자 (align l/c/r · 넘치면 글꼴을 줄임 · 최소 7)"""
        while w and size > 7 and self.text_w(s, size) > w - 4:
            size -= 0.5
        f = self.font(size, any('\uac00' <= ch <= '\ud7a3' for ch in s))
        tw = self.text_w(s, size)
        tx = x + 2 if align == 'l' else (x + (w - tw) / 2 if align == 'c' else x + w - tw - 3)
        ty = y + (h - size * 1.2) / 2 if h else y
        for dx in ((0, 0.6) if bold else (0,)):
            self.d.text(((tx + dx) * S, ty * S), s, font=f, fill=color)

    def line(self, x0, y0, x1, y1, color=(150, 150, 150), width=0.6):
        self.d.line([(x0 * S, y0 * S), (x1 * S, y1 * S)], fill=color, width=max(1, int(width * S)))

    def rect(self, x, y, w, h, fill=None, outline=None, width=0.6):
        self.d.rectangle([x * S, y * S, (x + w) * S, (y + h) * S], fill=fill, outline=outline,
                         width=max(1, int(width * S)))

    def watermark(self):
        """'예시 · 가짜 데이터' 비스듬한 반투명 글자를 장 전체에 (OCR 을 크게 방해하지 않게 옅게)"""
        layer = Image.new('RGBA', self.img.size, (0, 0, 0, 0))
        f = ImageFont.truetype(self.ko, 46 * S)
        tile = Image.new('RGBA', (int(560 * S), int(80 * S)), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((0, 0), '예시 · 가짜 데이터', font=f, fill=(220, 60, 60, 38))
        tile = tile.rotate(28, expand=True)
        for yy in range(-100, H, 330):
            for xx in range(-150 + (yy // 330 % 2) * 200, W, 440):
                layer.alpha_composite(tile, (max(0, xx * S), max(0, yy * S)))
        self.img = Image.alpha_composite(self.img.convert('RGBA'), layer).convert('RGB')
        self.d = ImageDraw.Draw(self.img)


# ─────────────────────────────────────────────
# 가짜 데이터 만들기
# ─────────────────────────────────────────────
def load_dict():
    rows = list(csv.DictReader(open(DICT, encoding='utf-8-sig')))
    return [r for r in rows if r['code']]


def make_items(rnd, items, n, low, n_pos):
    """사전에서 n 개 고르고 (그룹 순서 유지) 수치 · Class 를 붙임
    low: 음성 하한 표시 ('<0.10' · '<0.15' · '<0.35') · n_pos: Class 1 이상 줄 수 (그중 대부분 2 이상)"""
    idx = sorted(rnd.sample(range(len(items)), n))
    pick = [dict(items[i]) for i in idx]
    pos_at = set(rnd.sample(range(n), n_pos))
    # Class 1~6 이 골고루 나오게: 1 은 적게, 2~6 은 돌아가며
    classes = [rnd.choice([1, 2, 2, 3, 3, 4, 5, 6]) for _ in range(n_pos)]
    for k, c in enumerate([2, 3, 4, 6][:n_pos]):        # 양성(2 이상)은 장마다 꼭 몇 개
        classes[k] = c
    rnd.shuffle(classes)
    lowv = float(low[1:])
    for i, it in enumerate(pick):
        if i in pos_at:
            c = classes.pop()
            if rnd.random() < 0.3:
                v = BOUNDARY[c]                            # 경계값 (0.35 · 0.70 · 3.50 …)
            else:
                a, b = CLASS_RANGE[c]
                v = rnd.uniform(a, b)
            it['value'] = f'{v:.2f}'
        else:                                              # 음성: 하한 표시 또는 하한 ~ 0.34
            if lowv >= 0.35 or rnd.random() < 0.45:
                it['value'] = low
            else:
                it['value'] = f'{rnd.uniform(lowv, 0.34):.2f}'
        it['cls'] = str(cls_of(it['value']))
    return pick


PEOPLE = [('홍길동(예시)', 'EX-000101'), ('김예시', 'EX-000202'), ('이가짜(예시)', 'EX-000303'),
          ('박샘플(예시)', 'EX-000404'), ('최테스트', 'EX-000505')]
HOSP = ['맘빠 예시의원', '맘빠 가상소아과(예시)', '하루 예시검사센터']


def header(p, rnd, title, total, x0=40, x1=W - 40):
    """머리: 가상 병원 · 제목 · 가짜 환자 정보 · Total IgE (있으면) → 표 시작 y"""
    name, reg = rnd.choice(PEOPLE)
    p.text(x0, 28, rnd.choice(HOSP), 11, (90, 90, 90))
    p.text(x0, 46, title, rnd.choice([17, 18, 20]), bold=True)
    y = 84
    p.rect(x0, y, x1 - x0, 26, fill=(244, 246, 242), outline=(170, 170, 170))
    cells = [('성명', name), ('생년월일', '20XX-XX-XX(예시)'), ('등록번호', reg), ('검사일', '2026-12-%02d' % rnd.randint(1, 27))]
    cw = (x1 - x0) / 4
    for k, (a, b) in enumerate(cells):
        p.text(x0 + k * cw + 4, y, a, 9.5, (80, 80, 80), h=26, bold=True)
        p.text(x0 + k * cw + 52, y, b, 9.5, h=26)
    y += 34
    if total is not None:
        p.text(x0, y, 'Total IgE', 10.5, h=20, bold=True)
        p.text(x0 + 90, y, f'{total} IU/mL', 10.5, h=20)
        p.text(x0 + 190, y, '(참고치 ≤100)', 9, (100, 100, 100), h=20)
        y += 26
    return y + 4


def footer(p):
    p.line(40, H - 62, W - 40, H - 62, (180, 180, 180))
    p.text(40, H - 54, '참고용 · 진단 아님 · 전문의 상담', 10.5, (60, 60, 60), bold=True)
    p.text(40, H - 36, '이 결과지는 OCR 시험용으로 만든 가짜 데이터입니다. 실제 병원 · 환자와 관계없습니다.', 9, (110, 110, 110))


def rect_of(cols, key, y, h):
    x, w = cols[key]
    return [round(x, 3), round(y, 3), round(w, 3), round(h, 3)]


def draw_table(p, items, x0, y0, colspec, row_h, size, style, head_fill, bar=None):
    """세로표 한 개 그리기 → rects 목록
    colspec: [(열 키, 머리글, 폭)] · 열 키: group/name_ko/name_en/code/value/cls/unit/bar
    style: 'lines' 줄마다 선 · 'zebra' 한 줄 건너 바탕색 · 'box' 칸마다 테두리"""
    cols, x = {}, x0
    for key, label, w in colspec:
        cols[key] = (x, w)
        x += w
    tw = x - x0
    hh = row_h + 8
    p.rect(x0, y0, tw, hh, fill=head_fill, outline=(150, 150, 150))
    for key, label, w in colspec:
        p.text(cols[key][0], y0, label, size - 0.5, (40, 40, 40), 'c', w, hh, bold=True)
    y = y0 + hh
    rects, prev_group = [], None
    for i, it in enumerate(items):
        if style == 'zebra' and i % 2:
            p.rect(x0, y, tw, row_h, fill=(243, 245, 248))
        pos = it['cls'] != '0'
        for key, label, w in colspec:
            cx, cw = cols[key]
            if style == 'box':
                p.rect(cx, y, cw, row_h, outline=(170, 170, 170), width=0.5)
            if key == 'group':
                if it['group'] != prev_group:
                    p.text(cx, y, it['group'], size - 1, (60, 60, 60), 'c', cw, row_h)
                continue
            if key == 'bar':
                bar(p, cx, y, cw, row_h, int(it['cls']))
                continue
            s = {'name_ko': it['name_ko'], 'name_en': it['name_en'], 'code': it['code'], 'value': it['value'],
                 'cls': it['cls'], 'unit': 'kU/L'}[key]
            al = 'l' if key in ('name_ko', 'name_en') else 'c'
            p.text(cx, y, s, size, (20, 20, 20), al, cw, row_h, bold=(pos and key in ('value', 'cls')))
        prev_group = it['group']
        if style == 'lines':
            p.line(x0, y + row_h, x0 + tw, y + row_h, (200, 200, 200), 0.5)
        name_key = 'name_en' if 'name_en' in cols else 'name_ko'
        rects.append({'en': rect_of(cols, name_key, y, row_h), 'num': rect_of(cols, 'value', y, row_h),
                      'c': rect_of(cols, 'bar' if bar and 'cls' not in cols else 'cls', y, row_h), 'cls': it['cls']})
        y += row_h
    p.rect(x0, y0, tw, y - y0, outline=(120, 120, 120))
    return rects, y


def bar_boxes(p, x, y, w, h, c):
    """Class 막대 (네모 6칸 · Class 만큼 칠함)"""
    bw = min(11, (w - 8) / 6)
    sx = x + (w - bw * 6) / 2
    for k in range(6):
        p.rect(sx + k * bw + 1, y + h * 0.25, bw - 2, h * 0.5, fill=(60, 60, 60) if k < c else None,
               outline=(90, 90, 90), width=0.5)


def bar_line(p, x, y, w, h, c):
    """Class 막대 (눈금 0~6 위 가로 막대 · 길이 = Class)"""
    unit = (w - 10) / 6
    for k in range(7):
        p.line(x + 5 + k * unit, y + h * 0.2, x + 5 + k * unit, y + h * 0.8, (215, 215, 215), 0.4)
    if c:
        p.rect(x + 5, y + h * 0.3, unit * c, h * 0.4, fill=(110, 140, 170))


# ─────────────────────────────────────────────
# 양식 4종
# ─────────────────────────────────────────────
def form_a(p, rnd, items, k):
    """세로표 변형: 장마다 열 순서 · 줄 간격 · 글꼴 크기 다름"""
    specs = [
        [('name_ko', '항원명', 150), ('name_en', 'Allergen', 230), ('code', '코드', 70), ('value', '결과 (kU/L)', 110), ('cls', 'Class', 70), ('group', '구분', 84)],
        [('code', 'Code', 70), ('name_en', 'Allergen', 250), ('name_ko', '항목', 160), ('value', 'Result', 100), ('unit', 'Unit', 60), ('cls', 'Class', 74)],
        [('group', '분류', 90), ('code', '코드', 66), ('name_ko', '항원', 150), ('name_en', 'Allergen name', 220), ('cls', 'Class', 70), ('value', '수치 kU/L', 118)],
    ][k]
    row_h, size, style = [(21, 10, 'lines'), (19, 9.5, 'zebra'), (24, 11, 'box')][k]
    y = header(p, rnd, '알레르기 특이 IgE 검사 결과지', items['total'])
    return draw_table(p, items['rows'], 40, y, specs, row_h, size, style, (233, 238, 230))[0]


def form_b(p, rnd, items, k):
    """가로표: 한 줄에 항목 3개(b1) / 2개(b2) · 항목 칸마다 코드 · 이름 · 수치 · Class"""
    per = [3, 2][k]
    y0 = header(p, rnd, '알레르겐 다항목 검사 (가로 배열)', items['total'])
    gw = (W - 80) / per
    if per == 3:
        sub = [('code', '코드', 38), ('name_ko', '항목', 98), ('value', '결과', 60), ('cls', 'Cl', gw - 196)]
        row_h, size = 22, 9.5
    else:
        sub = [('code', 'Code', 50), ('name_en', 'Allergen', 160), ('value', 'kU/L', 70), ('cls', 'Class', gw - 280)]
        row_h, size = 20, 10
    rects = []
    for g in range(per):                                   # 머리글
        x = 40 + g * gw
        p.rect(x, y0, gw, row_h + 6, fill=(230, 237, 245), outline=(150, 150, 150))
        for key, label, w in sub:
            p.text(x, y0, label, size - 0.5, (40, 40, 40), 'c', w, row_h + 6, bold=True)
            x += w
    y = y0 + row_h + 6
    rows = items['rows']
    for i in range(0, len(rows), per):
        for g, it in enumerate(rows[i:i + per]):
            x = 40 + g * gw
            cols = {}
            for key, label, w in sub:
                cols[key] = (x, w)
                s = it[key] if key != 'cls' else it['cls']
                p.text(x, y, s, size, (20, 20, 20), 'l' if key.startswith('name') else 'c', w, row_h,
                       bold=(it['cls'] != '0' and key in ('value', 'cls')))
                x += w
            name_key = 'name_en' if 'name_en' in cols else 'name_ko'
            rects.append({'en': rect_of(cols, name_key, y, row_h), 'num': rect_of(cols, 'value', y, row_h),
                          'c': rect_of(cols, 'cls', y, row_h), 'cls': it['cls']})
        p.line(40, y + row_h, W - 40, y + row_h, (205, 205, 205), 0.5)
        y += row_h
    for g in range(1, per):
        p.line(40 + g * gw, y0, 40 + g * gw, y, (150, 150, 150), 0.8)
    p.rect(40, y0, W - 80, y - y0, outline=(120, 120, 120))
    return rects


def form_c(p, rnd, items, k):
    """막대그래프: c1 수치 + 네모 막대(Class 숫자 없음) · c2 수치 + Class 숫자 + 가로 막대"""
    y = header(p, rnd, '알레르기 검사 결과 (Class 그래프)', items['total'])
    if k == 0:
        spec = [('name_ko', '항원명', 150), ('name_en', 'Allergen', 240), ('code', '코드', 70), ('value', '결과 kU/L', 100), ('bar', '등급 (Class)', 154)]
        return draw_table(p, items['rows'], 40, y, spec, 21, 10, 'lines', (236, 236, 236), bar_boxes)[0]
    spec = [('code', 'Code', 64), ('name_en', 'Allergen', 236), ('name_ko', '항목', 140), ('value', 'Result', 86), ('cls', 'Class', 54), ('bar', '0   1   2   3   4   5   6', 134)]
    return draw_table(p, items['rows'], 40, y, spec, 20, 9.5, 'zebra', (226, 234, 242), bar_line)[0]


def form_d(p, rnd, items, k):
    """두 단 배열: 왼쪽 · 오른쪽 단에 표 두 개 (장마다 열 · 크기 다름)"""
    y = header(p, rnd, '알레르겐 특이 IgE 다항목 검사', items['total'])
    gap, half = 14, (W - 80 - 14) / 2
    specs = [
        [('group', '구분', 52), ('name_ko', '항원명', 92), ('code', '코드', 48), ('value', '결과', 80), ('cls', 'Class', half - 272)],
        [('code', '코드', 50), ('name_en', 'Allergen', 154), ('value', 'kU/L', 72), ('cls', 'Cl.', half - 276)],
        [('name_ko', '항목', 90), ('name_en', 'Allergen', 108), ('code', 'Code', 48), ('cls', 'Class', 44), ('value', 'Result', half - 290)],
    ][k]
    row_h, size, style = [(20, 9.5, 'lines'), (19, 9, 'box'), (21, 9.5, 'zebra')][k]
    rows = items['rows']
    m = (len(rows) + 1) // 2
    r1 = draw_table(p, rows[:m], 40, y, specs, row_h, size, style, (233, 238, 230))[0]
    r2 = draw_table(p, rows[m:], 40 + half + gap, y, specs, row_h, size, style, (233, 238, 230))[0]
    return r1 + r2


# (이름, 함수, 장 안 번호, 항목 수, 양성 수) · 항목 수는 한 장에 들어가게
SHEETS = [('form_a1', form_a, 0, 38, 6), ('form_a2', form_a, 1, 42, 7), ('form_a3', form_a, 2, 33, 5),
          ('form_b1', form_b, 0, 72, 9), ('form_b2', form_b, 1, 66, 8),
          ('form_c1', form_c, 0, 38, 7), ('form_c2', form_c, 1, 40, 8),
          ('form_d1', form_d, 0, 76, 9), ('form_d2', form_d, 1, 80, 10), ('form_d3', form_d, 2, 72, 8)]
LAT_OF = {'form_a1': 'sans', 'form_a2': 'serif', 'form_a3': 'mono', 'form_b1': 'sans', 'form_b2': 'serif',
          'form_c1': 'sans', 'form_c2': 'mono', 'form_d1': 'sans', 'form_d2': 'serif', 'form_d3': 'sans'}


def make_sheet(name, fn, k, n, n_pos, seed, idx, dict_items, ko_font, outdir):
    import aug, pen                                        # ocr/ 의 변형 코드 그대로
    rnd = random.Random(seed * 100 + idx)                  # 장마다 따로 고정 → 같은 seed 면 같은 결과
    low = rnd.choice(['<0.10', '<0.15', '<0.35'])
    total = None
    if rnd.random() < 0.7:
        total = f'{rnd.choice([rnd.uniform(8, 99), rnd.uniform(101, 900)]):.1f}'
    rows = make_items(rnd, dict_items, n, low, n_pos)
    p = Page(ko_font, first_font(LAT_FONTS[LAT_OF[name]]))
    rects = fn(p, rnd, {'rows': rows, 'total': total}, k)
    footer(p)
    p.watermark()
    img = cv2.cvtColor(np.array(p.img), cv2.COLOR_RGB2BGR)
    imwrite_u(str(outdir / f'{name}.png'), img)
    json.dump(rects, open(outdir / f'{name}_rects.json', 'w', encoding='utf-8'), ensure_ascii=False)
    with open(outdir / f'{name}_정답.csv', 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['page', 'group', 'code', 'name_en', 'name_ko', 'allergen_id', 'is_component', 'value', 'cls'])
        if total is not None:
            w.writerow([1, 'IgE', '', 'Total IgE', '총 IgE', '', 0, total, '양성' if float(total) > 100 else '음성'])
        for it in rows:
            w.writerow([1, it['group'], it['code'], it['name_en'], it['name_ko'], it['allergen_id'],
                        it['is_component'], it['value'], it['cls']])
    # 변형 ①~⑤ (난수를 장마다 다시 고정)
    aug.rng = np.random.default_rng(seed * 100 + idx)
    pen.rng = np.random.default_rng(seed * 100 + idx + 50)
    for mark, f in zip(VARS[:4], (aug.tilt, aug.blur, aug.shadow, aug.crumple)):
        imwrite_u(str(outdir / f'{name}_{mark}.jpg'), f(img), [cv2.IMWRITE_JPEG_QUALITY, 92])
    imwrite_u(str(outdir / f'{name}_⑤.jpg'), pen.pen(img, rects, S), [cv2.IMWRITE_JPEG_QUALITY, 92])


# ─────────────────────────────────────────────
# 검사 (OCR 없이): 줄 수 · rects 위치 · Class 기준 · 파일 이름
# ─────────────────────────────────────────────
def check(outdir):
    bad, tot = [], dict(sheets=0, rows=0, pos2=0, pos1=0, rects_in=0, cls_ok=0, files_ok=0)
    print(f'{"장":<9} {"항목":>4} {"양성(2+)":>8} {"Class1":>6} {"하한":>6} {"Total":>12}')
    for gt in sorted(outdir.glob('*_정답.csv')):
        name = gt.name[:-len('_정답.csv')]
        rows = list(csv.DictReader(open(gt, encoding='utf-8-sig')))
        coded = [r for r in rows if r['code']]
        rects = json.load(open(outdir / f'{name}_rects.json', encoding='utf-8'))
        im = imread_u(str(outdir / f'{name}.png'))
        ih, iw = im.shape[:2]
        tot['sheets'] += 1
        tot['rows'] += len(coded)
        if len(coded) != len(rects):
            bad.append(f'{name}: 정답 {len(coded)}줄 ≠ rects {len(rects)}')
        for r, g in zip(rects, coded):
            ok = all(v[0] >= 0 and v[1] >= 0 and (v[0] + v[2]) * S <= iw and (v[1] + v[3]) * S <= ih
                     for v in (r['en'], r['num'], r['c']))
            tot['rects_in'] += ok
            if not ok:
                bad.append(f'{name} {g["code"]}: rects 가 이미지 밖')
            c_ok = str(cls_of(g['value'])) == g['cls'] == r['cls']
            tot['cls_ok'] += c_ok
            if not c_ok:
                bad.append(f'{name} {g["code"]}: {g["value"]} Class {g["cls"]} 기준과 다름')
        for r in rows:
            if not r['code'] and r['name_en'] == 'Total IgE':
                want = '양성' if float(r['value']) > 100 else '음성'
                if r['cls'] != want:
                    bad.append(f'{name}: Total IgE {r["value"]} {r["cls"]}')
        files = [outdir / f'{name}.png'] + [outdir / f'{name}_{m}.jpg' for m in VARS]
        miss = [f.name for f in files if not f.exists()]
        tot['files_ok'] += not miss
        if miss:
            bad.append(f'{name}: 파일 없음 {miss}')
        p2 = sum(int(g['cls']) >= 2 for g in coded)
        p1 = sum(g['cls'] == '1' for g in coded)
        tot['pos2'] += p2
        tot['pos1'] += p1
        lows = sorted({g['value'] for g in coded if g['value'].startswith('<')})
        totv = next((f'{r["value"]} {r["cls"]}' for r in rows if r['name_en'] == 'Total IgE'), '-')
        print(f'{name:<9} {len(coded):>4} {p2:>8} {p1:>6} {",".join(lows):>6} {totv:>12}')
    print(f'합계: {tot["sheets"]}장 · 항목 {tot["rows"]} · 양성(2+) {tot["pos2"]} · Class1 {tot["pos1"]} · '
          f'rects 안 {tot["rects_in"]}/{tot["rows"]} · Class 기준 맞음 {tot["cls_ok"]}/{tot["rows"]} · '
          f'파일 6개 다 있음 {tot["files_ok"]}/{tot["sheets"]}')
    for b in bad:
        print('   문제', b)
    print('문제 없음' if not bad else f'문제 {len(bad)}개')
    return not bad


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='OCR 시험용 가짜 결과지 새 양식 생성기')
    ap.add_argument('--seed', type=int, default=1218)
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--font', default=None, help='한글 글꼴 파일 (없으면 맑은 고딕 · 나눔고딕 · 문천역정흑 순서로 찾음)')
    ap.add_argument('--check', action='store_true', help='만들지 않고 검사만')
    a = ap.parse_args()
    outdir = Path(a.out)
    if not a.check:
        ko = a.font or first_font(KO_FONTS)
        if not ko:
            sys.exit('한글 글꼴을 못 찾음 → --font 로 .ttf 경로를 주세요')
        outdir.mkdir(parents=True, exist_ok=True)
        items = load_dict()
        for idx, (name, fn, k, n, n_pos) in enumerate(SHEETS):
            make_sheet(name, fn, k, n, n_pos, a.seed, idx, items, ko, outdir)
            print('만듦', name, flush=True)
    sys.exit(0 if check(outdir) else 1)
