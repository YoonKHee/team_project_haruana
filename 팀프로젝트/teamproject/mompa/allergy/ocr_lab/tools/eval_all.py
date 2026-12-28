"""가짜 결과지 7장 한꺼번에 채점 (노트북 10번 칸과 같은 숫자를 명령 한 줄로)

쓰는 법 (mompa 폴더에서 · 한 장 30초~1분 · 모두 5~7분)
    python allergy/ocr_lab/tools/eval_all.py
    python allergy/ocr_lab/tools/eval_all.py r106          ← 한 장만
    python allergy/ocr_lab/tools/eval_all.py r106 --silent ← silent 줄을 하나씩 보여 줌 (원인 찾기)
    python allergy/ocr_lab/tools/eval_all.py --missing     ← 못 찾은 줄(정답엔 있는데 결과에 없음)을 보여 줌 (12/22)
    python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms   ← 다른 폴더 채점 (12/28 · tools/gen_forms.py 새 양식)
    python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms --aug   ← 변형 ①~⑤ 도 채점 + 변형별 합계 (12/28 · 6배 오래 걸림)

보는 숫자
    n 정답 줄 수 · found 찾은 줄 · val 수치 맞음 · cls Class 맞음
    check '확인 필요' 줄 (부모가 B03 에서 봄 · 적을수록 편함)
    silent 틀렸는데 '확인 필요'가 없는 줄 (가장 위험 · 꼭 0 이어야 함)

기록: ocr_lab/README.md '명령어로 채점' 표 (12/22 확인 필요 줄이기 후 · silent 0 · 못 찾은 줄 3 · 확인 필요 39 → F 후 32)
"""
import sys, csv, cv2
from collections import defaultdict
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent          # allergy/ocr_lab
sys.path.insert(0, str(LAB / 'ocr'))                  # hybrid2 · ocr2 · prep2 를 import 할 수 있게
from imgio import imread_u                            # Windows 한글 경로도 읽게 (12/28)
import hybrid2                                        # import 하는 순간 EasyOCR 모델을 올림 (처음 수십 초)

# (사진 이름, 정답 파일 이름, 쪽) · mast_003 은 3쪽만 정답이 있음
JOBS = [('mast_003_p3', 'mast_003', 3)] + [(f'r{n}', f'r{n}', None) for n in range(101, 107)]
AUGS = (('①', '기울기'), ('②', '흔들림'), ('③', '그림자'), ('④', '구김'), ('⑤', '펜'))   # 변형 파일 이름 뒤 _①.jpg … (ocr/aug.py · pen.py)
KEYS = ('n', 'found', 'val', 'cls', 'check', 'silent')


def load_gt(name, page=None, folder=LAB / 'samples'):
    """정답 CSV → 줄 목록 (코드가 있는 줄만 · page 를 주면 그 쪽만)"""
    rows = list(csv.DictReader(open(folder / f'{name}_정답.csv', encoding='utf-8-sig')))
    if page:
        rows = [r for r in rows if r['page'] == str(page)]
    return [r for r in rows if r['code']]


# evaluate 가 안에서 부른 parse 결과를 잡아 둠 (--silent 로 틀린 줄을 보여 주려고 · parse 를 두 번 안 돌림)
_parse = hybrid2.parse
LAST = {}
def _keep(img):
    LAST['out'] = _parse(img)
    return LAST['out']
hybrid2.parse = _keep


if __name__ == '__main__':
    args = sys.argv[1:]
    show = '--silent' in args                         # silent 줄 자세히 보기
    miss = '--missing' in args                        # 못 찾은 줄 보기
    aug = '--aug' in args                             # 변형 ①~⑤ 도 채점 (12/28)
    folder, jobs = LAB / 'samples', JOBS
    if '--dir' in args:                               # 다른 폴더: 그 안의 *_정답.csv 마다 같은 이름 .png 채점
        i = args.index('--dir')
        folder = Path(args[i + 1])
        del args[i:i + 2]
        jobs = [(f.name[:-len('_정답.csv')],) * 2 + (None,) for f in sorted(folder.glob('*_정답.csv'))]
    only = [a for a in args if not a.startswith('--')]   # 이름을 주면 그 결과지만
    total = defaultdict(lambda: defaultdict(int))     # 변형별 합계 {'원본': {'n': …}, '① 기울기': …}
    blocked = defaultdict(int)                        # 선명도 검사에서 걸린 장 수 (OCR 전에 '다시 찍어 주세요')
    for img, gt, page in jobs:
        if only and img not in only:
            continue
        g = load_gt(gt, page, folder)
        shots = [('원본', folder / f'{img}.png')]
        if aug:
            shots += [(f'{m} {name}', folder / f'{img}_{m}.jpg') for m, name in AUGS if (folder / f'{img}_{m}.jpg').exists()]
        for label, path in shots:
            photo = imread_u(path)
            if label != '원본':
                ck = hybrid2.check_photo(photo)
                if not ck['ok']:                      # 앱에서는 여기서 멈추고 다시 찍게 함 → 채점 대신 '걸림' 으로 셈
                    blocked[label] += 1
                    print(img, label, '선명도', ck['score'], '→ 다시 찍기 안내 (채점 안 함)', flush=True)
                    continue
            r = hybrid2.evaluate(photo, g)
            for k in KEYS:
                total[label][k] += r[k]
            total[label]['sheets'] += 1                   # 장 수 (변형이 없는 결과지가 섞이면 원본과 장 수가 달라서 같이 보여 줌)
            print(*((img, label) if aug else (img,)), {k: r[k] for k in KEYS}, flush=True)   # 옵션 없으면 예전 출력 그대로
            if label == '원본':
                base = LAST['out']                    # --silent · --missing 은 원본 결과로 (변형 채점이 LAST 를 덮어써서 따로 둠)
        if show:
            for x in g:                               # 확인 필요 없이 틀린 줄 = silent
                p = base.get(x['code'])
                if p and p['val'] is not None and not p['check'] \
                        and (p['val'] != x['value'] or str(p['cls']) != str(x['cls'])):
                    print('   silent', x['code'], '정답', x['value'], x['cls'],
                          '| 읽음', p['val'], p['cls'], '| tv', p.get('tv'))
        if miss:
            for x in g:                               # 못 찾은 줄: 코드부터 못 찾음 / 코드는 찾았는데 수치 없음
                p = base.get(x['code'])
                if not p or p['val'] is None:
                    kind = '코드 못 찾음' if not p else '수치 없음'
                    print('   missing', x['code'], x.get('name_ko', ''), '정답', x['value'], x['cls'], '|', kind)

    if aug and total:                                 # 변형별 합계: 수치 · Class 맞은 비율 (노트북 성능표와 같은 모양)
        print('\n변형별 합계')
        for label in ['원본'] + [f'{m} {name}' for m, name in AUGS]:
            t = total.get(label)
            if not t and not blocked.get(label):
                continue
            if not t:
                print(f'  {label}: 모두 선명도 검사에서 걸림 ({blocked[label]}장)')
                continue
            pct = lambda k: f"{100 * t[k] / t['n']:.0f}%" if t['n'] else '-'
            more = f" · 선명도 검사 {blocked[label]}장 걸림" if blocked.get(label) else ''
            print(f"  {label} ({t['sheets']}장): 수치 {pct('val')} · Class {pct('cls')} · 확인 필요 {t['check']} · silent {t['silent']}{more}")
