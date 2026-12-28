"""'두 엔진 수치 다름' 줄 들여다보기 — 어떤 값을 어떻게 다르게 읽었나 (원인 찾기용)

쓰는 법 (mompa 폴더에서)
    python allergy/ocr_lab/tools/diff_rows.py                 ← mast_003_p3 · r106 · r101
    python allergy/ocr_lab/tools/diff_rows.py r102 r103       ← 고른 결과지만

출력
    '<' 값  : EasyOCR 이 읽은 '<' 값이 몇 줄씩인지  예) {'<0.15': 10, '<0.75': 9}
    다름    : (EasyOCR 값, Tesseract 값) 쌍이 몇 줄씩인지  예) {('<0.75', '<0.15'): 8}

12/21 이 도구로 찾은 것 (→ hybrid2.limit_val 을 만든 이유)
    mast_003_p3 '<' 값 {'<0.75': 9, '<0.15': 10} · 다름 {('<0.75', '<0.15'): 8, ('<0.75', '0.15'): 1}
    r106        '<' 값 {'<0.75': 16, '<0.15': 8} · 다름 {('<0.75', '<0.15'): 16}
    r101        '<' 값 {'<0.10': 23}             · 다름 {('<0.10', '0.10'): 10}   ← Tesseract 가 '<' 를 빼먹음
"""
import sys, cv2
from collections import Counter
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB / 'ocr'))
from imgio import imread_u   # Windows 한글 경로 (12/28)
import hybrid2

names = sys.argv[1:] or ['mast_003_p3', 'r106', 'r101']
for n in names:
    out = hybrid2.parse(imread_u(LAB / 'samples' / f'{n}.png'))
    # EasyOCR 이 '<' 로 읽은 값 세기
    lt = Counter(o['val'] for o in out.values() if (o.get('val') or '').startswith('<'))
    # '두 엔진 수치 다름' 이 붙은 줄의 (EasyOCR, Tesseract) 쌍 세기
    pairs = Counter((o['val'], o.get('tv')) for o in out.values() if '두 엔진 수치 다름' in o.get('why', ''))
    print(n, "'<' 값", dict(lt))
    print('   다름', dict(pairs.most_common(8)), flush=True)
