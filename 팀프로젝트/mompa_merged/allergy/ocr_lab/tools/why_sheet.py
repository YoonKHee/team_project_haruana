"""결과지 한 장이 왜 안 읽히는지 단계별로 보여 주는 진단 도구 — 코드: Claude / 기준값: 해당 없음 (12/28)

eval_all.py --missing 은 '코드 못 찾음' 만 알려 줘서 원인을 모름 → parse 와 같은 순서로 한 단계씩 찍어 봄
  ① 펴기 · 똑바로 세우기: 돌렸는지 (90도 · 180도 · 기울기)
  ② EasyOCR: 읽은 낱말 수 · 두 단 나누기 위치(cut) · 못 나눴으면 왜 (양쪽 수치 · 코드 개수)
  ③ 줄마다: 읽은 글자 · 코드를 찾았는지 · 못 찾았으면 왜
  ④ 정답과 비교 (정답 CSV 가 있으면): silent · 못 찾은 줄이 어느 줄 글자에서 나왔는지

쓰는 법 (mompa 폴더에서 · 한 장 1~2분 · EasyOCR 를 두 번 돌림: 진단 1번 + 채점 1번)
    python allergy/ocr_lab/tools/why_sheet.py form_d1 --dir allergy/ocr_lab/data/ocr_forms
    python allergy/ocr_lab/tools/why_sheet.py form_d1 form_b1 form_a1 --dir allergy/ocr_lab/data/ocr_forms   ← 여러 장
    python allergy/ocr_lab/tools/why_sheet.py r103                ← samples 폴더
    ... --all                                                     ← 모든 줄 보기 (기본: 문제 있는 줄만)
결과를 통째로 복사해 Claude 에게 붙여 주면 원인을 찾음
⚠ 가짜 결과지(gen_forms · samples)에만 쓰기 · 실제 결과지는 읽은 글자에 이름 · 생년월일이 찍힐 수 있음 (위 12% 낱말은 안 찍지만 다른 곳에도 있을 수 있음)
"""
import re, sys, csv
from pathlib import Path

import cv2

LAB = Path(__file__).resolve().parent.parent          # allergy/ocr_lab
sys.path.insert(0, str(LAB / 'ocr'))
from imgio import imread_u                            # Windows 한글 경로
import hybrid2                                        # EasyOCR 모델을 올림 (처음 수십 초)
import ocr_easy, prep2
from ocr2 import split_cols, rows_of, norm_code, NAMES

VAL = hybrid2.VAL


def load_gt(folder, name):
    p = folder / f'{name}_정답.csv'
    if not p.exists():
        return []
    return [r for r in csv.DictReader(open(p, encoding='utf-8-sig')) if r['code']]


def turned(img):
    """① 펴기 · 똑바로 세우기에서 무엇을 했는지 → (바뀐 그림, 설명)"""
    f = prep2.flatten_doc(img)
    say = ['펴기: 그대로' if f is img else f'펴기: 종이를 찾아 폄 {img.shape[1]}x{img.shape[0]} → {f.shape[1]}x{f.shape[0]}']
    u = prep2.upright(f)
    if u is f:
        say.append('세우기: 그대로')
    elif u.shape[:2] != f.shape[:2]:
        say.append('세우기: 90도 돌림 ⚠ (똑바른 결과지면 잘못 돌린 것)')
    else:   # 기울기를 바로잡은 뒤 180도를 돌리기도 함 → 원래 그림과 뒤집은 그림 중 어느 쪽에 가까운지
        d0 = float(cv2.absdiff(u, f).mean())
        d180 = float(cv2.absdiff(u, cv2.rotate(f, cv2.ROTATE_180)).mean())
        say.append('세우기: 180도 돌림 ⚠ (똑바른 결과지면 잘못 돌린 것)' if d180 < d0 else '세우기: 조금 기운 것을 바로잡음')
    return u, ' · '.join(say)


def why_cols(ws, W, H):
    """② 두 단 나누기 결과 설명"""
    cut = split_cols(ws, W, H)
    body = [w for w in ws if w['y'] > H * 0.12]
    mid = W // 2
    lv = sum(1 for w in body if VAL.match(w['t']) and w['x'] < mid)
    rv = sum(1 for w in body if VAL.match(w['t']) and w['x'] >= mid)
    lc = sum(1 for w in body if w['x'] < mid and norm_code(w['t']))
    rc = sum(1 for w in body if w['x'] >= mid and norm_code(w['t']))
    tail = f'(가운데 기준 왼쪽 수치 {lv} · 코드 {lc} / 오른쪽 수치 {rv} · 코드 {rc})'
    if cut is None:
        return None, f'두 단: 안 나눔 (가운데 35~65% 에 빈 세로 띠가 없거나, 양쪽 수치 · 코드가 5개 미만) {tail}'
    return cut, f'두 단: x={cut} 에서 나눔 (폭 {W}의 {100 * cut / W:.0f}%) {tail}'


def row_reason(toks):
    """③ 이 줄에서 코드를 찾는지 (parse 와 같은 규칙 간단 판) → (코드 또는 None, 이유)"""
    v_first = next((t['x'] for t in toks if VAL.match(t['t'])), None)
    loose = v_first is not None
    cands = [(t['x'] + t['w'], hybrid2.code_opts(t['t'], loose), t) for t in toks]
    cands = [c for c in cands if c[1]]
    if v_first is not None:
        cands = [c for c in cands if c[0] <= v_first + 2] or cands
    if cands:
        cx, opts, ct = max(cands, key=lambda c: c[0])
        # parse 와 같게: 같은 줄 영문 이름으로 후보 중 하나를 고름 (hybrid2.parse 의 nt · pick_code)
        nt = [t for t in toks if t is not ct and re.search('[A-Za-z]', t['t']) and not hybrid2.code_opts(t['t'])
              and (v_first is None or t['x'] < v_first) and not VAL.match(t['t'])]
        code, by_name = hybrid2.pick_code(opts, re.sub(r'[^a-z0-9]', '', ''.join(t['t'] for t in nt).lower()))
        return code, f"코드 후보 '{ct['t']}' → {opts[:3]}" + (' · 영문 이름으로 고름' if by_name else '')
    lt = [t for t in toks if re.search('[A-Za-z]', t['t']) and (v_first is None or t['x'] < v_first) and not VAL.match(t['t'])]
    latin = re.sub(r'[^a-z0-9]', '', ''.join(t['t'] for t in lt).lower())
    if len(latin) >= 3:
        import difflib
        m = difflib.get_close_matches(latin, NAMES.keys(), 1, 0.82)
        if m:
            return NAMES[m[0]], f"영문 이름 '{latin}' → {NAMES[m[0]]}"
    if v_first is not None:   # parse 와 같게 한글 이름으로 찾기 (12/28 C · 항상 확인 필요)
        kt = [t for t in toks if re.search('[가-힣]', t['t']) and t['x'] < v_first]
        for k in range(1, len(kt) + 1):
            c = hybrid2.ko_code(''.join(t['t'] for t in kt[-k:]))
            if c:
                return c, f"한글 이름 '{''.join(t['t'] for t in kt[-k:])}' → {c} (확인 필요)"
    if len(latin) >= 3:
        return None, f"코드 글자 없음 · 영문 · 한글 이름 '{latin}' 이 사전과 안 맞음" + (' ⚠' if v_first is not None else '')
    if v_first is None:
        return None, '코드 · 수치 둘 다 없음 (제목 · 설명 줄이면 정상)'
    return None, '수치는 있는데 코드 · 영문 · 한글 이름이 없음 ⚠'


def show(t):
    return ' | '.join(f"{w['t']}@{w['x']}" for w in t)


def diagnose(folder, name, all_rows):
    path = folder / f'{name}.png'
    img = imread_u(path)
    print(f'\n===== {name} ({path.name}) =====')
    if img is None:
        print('그림을 못 읽음')
        return
    u, say = turned(img)
    print('①', say)
    g = cv2.cvtColor(u, cv2.COLOR_BGR2GRAY)
    H, W = g.shape
    ws = ocr_easy.easy_words(hybrid2.EASY_INPUT(u, g))
    for w in ws:
        w['t'] = hybrid2.clean_val(w['t'])
    n_val = sum(1 for w in ws if VAL.match(w['t']))
    n_code = sum(1 for w in ws if norm_code(w['t']))
    print(f'② EasyOCR: 낱말 {len(ws)} · 수치 모양 {n_val} · 코드 모양 {n_code}')
    body = [w for w in ws if w['y'] > H * 0.12]   # 위 12%(제목 · 환자 정보)는 안 찍음
    if body:
        print('   본문 처음 낱말 8개:', show(sorted(body, key=lambda w: (w['y'], w['x']))[:8]))
    cut, say = why_cols(ws, W, H)
    print('  ', say)
    groups = [('', ws)] if cut is None else [('왼쪽 ', [w for w in ws if w['x'] + w['w'] / 2 < cut]),
                                              ('오른쪽 ', [w for w in ws if w['x'] + w['w'] / 2 >= cut])]
    row_of_code = {}
    found = bad = 0
    for side, gw in groups:
        rows = [seg for row in rows_of(gw) for seg in hybrid2.split_items(row)]   # parse 와 같게 한 줄 여러 항목은 나눔 (12/28 B)
        print(f'③ {side}줄 {len(rows)}개' + ('' if all_rows else ' (문제 있는 줄만 · 모두 보려면 --all)'))
        for r in rows:
            code, why = row_reason(r['w'])
            if code:
                found += 1
                row_of_code.setdefault(code, (int(r['y']), show(r['w'])))
                # 수치가 2개 이상이면 두 묶음(가로표) 줄일 수 있음 → 첫 수치만 씀
                nv = sum(1 for t in r['w'] if VAL.match(t['t']))
                many = nv >= 2 and sum(1 for t in r['w'] if hybrid2.code_opts(t['t'], True)) >= 2
                if all_rows or many:
                    print(f"   y={int(r['y'])} {'⚠ 코드 · 수치가 2개씩 (한 줄에 두 항목?) ' if many else ''}{code}: {show(r['w'])}")
            else:
                if '⚠' in why:
                    bad += 1
                if all_rows or '⚠' in why:
                    print(f"   y={int(r['y'])} 코드 없음 — {why}: {show(r['w'])}")
    print(f'   → 코드 찾은 줄 {found} · 수치는 있는데 코드 없는 줄 {bad}')

    gt = load_gt(folder, name)
    if not gt:
        return
    out = hybrid2.parse(img)                          # 실제 채점과 같은 결과 (EasyOCR 한 번 더)
    print(f'④ 정답 {len(gt)}줄과 비교')
    for x in gt:
        p = out.get(x['code'])
        if not p or p['val'] is None:
            kind = '코드 못 찾음' if not p else '수치 없음'
            y, toks = row_of_code.get(x['code'], (None, ''))
            print(f"   missing {x['code']} 정답 {x['value']} {x['cls']} | {kind}" + (f' | 줄 y={y}: {toks}' if toks else ''))
        elif not p['check'] and (p['val'] != x['value'] or str(p['cls']) != str(x['cls'])):
            y, toks = row_of_code.get(x['code'], (None, '(진단에서 이 코드 줄을 못 찾음)'))
            print(f"   silent {x['code']} 정답 {x['value']} {x['cls']} | 읽음 {p['val']} {p['cls']} | tv {p.get('tv')} | 줄 y={y}: {toks}")


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')   # Windows 에서 '> out.txt' 로 저장해도 ⚠ · — 때문에 멈추지 않게
    except AttributeError:
        pass
    args = sys.argv[1:]
    all_rows = '--all' in args
    folder = LAB / 'samples'
    if '--dir' in args:
        i = args.index('--dir')
        folder = Path(args[i + 1])
        del args[i:i + 2]
    names = [a for a in args if not a.startswith('--')]
    if not names:
        print(__doc__)
        sys.exit(1)
    for n in names:
        diagnose(folder, n, all_rows)
