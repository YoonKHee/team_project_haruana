"""사진 폴더로 ML 실험 (선명도 · 밝기 · 얼굴 · 지문 · 묶음 · 베스트 컷) · 12/24

돌리기 (mompa 폴더에서 · 사진은 AI 생성 · 동의 받은 예시만)
    python manage.py ml_check 사진폴더                           ← 사진마다 숫자 + 비슷한 짝 (1 · 2단계)
    python manage.py ml_check 사진폴더 --blur 80 --similar 8     ← 기준값을 바꿔 가며 실험
    python manage.py ml_check 사진폴더 --groups --brief          ← 묶음 + 베스트 컷만 (3단계)
    python manage.py ml_check 사진폴더 --brief --sweep 0.1,0.15,0.2,0.25,0.3 --answer album/ml/answers/bestcut_42.txt
                                                                 ← 기준값별 묶음 수 · 정답과 비교 점수 한 줄씩
    python manage.py ml_check 사진폴더 --groups --method dbscan --eps 0.2 --kmeans 10   ← 비교 실험
    python manage.py ml_check 사진폴더 --brief --sweep 0.1,0.15,0.2 --feature full,crop,color,crop+color --answer auto
                                                                 ← 특징 종류별로 표 (방법 A 비교)
    python manage.py ml_check 사진폴더 --groups --brief --answer auto   ← 파일 이름으로 정답 읽기 (아래 규칙)
    python manage.py ml_check 사진폴더 --groups --brief --reason        ← 비슷한 묶음의 선정 이유 (규칙 문장)
    python manage.py ml_check 사진폴더 --groups --brief --reason --wdetail "sharp=.15,smile=.25"   ← 세부 기준 선호도 바꿔 보기
    python manage.py ml_check 사진폴더 --groups --brief --reason --moments "feeling,family"   ← 부모가 고르는 순간으로 (12/24)
    python manage.py ml_check 사진폴더 --groups --brief --reason --ai   ← GPT 로 (AI 생성 사진만 · 512px 사본 2장씩 보냄)

파일 이름 규칙 (--answer auto)
    묶음01_1.png  묶음01_2.png      ← 밑줄 앞이 같으면 같은 묶음
    묶음01_3_흐림.png               ← 세 번째 칸이 있으면 '못 나온 컷' (베스트로 고르면 알려 줌)
    혼자_거실.png · 밑줄 없는 이름   ← 혼자인 사진

- 결과를 보고 quality.py(BLUR_LIMIT · SIMILAR_LIMIT) · bestcut.py(THRESH) 를 직접 정하기
  (실험한 값 · 결과를 docs 에 표로 남기면 '직접 한 흔적')
- 사진 · 결과는 어디에도 저장 · 전송하지 않음 (화면에 숫자만)
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

import math

from album.ml import bestcut as B
from album.ml import faces as F
from album.ml import quality as Q
from album.ml import reason as RS
from album.ml import detail as D

WKEYS = {'sharp': 'face_sharp', 'eyes': 'eyes_open', 'smile': 'smile', 'frontal': 'frontal',
         'bright': 'face_bright', 'size': 'face_size', 'cut': 'not_cut',
         'calm': 'calm', 'clear': 'face_clear', 'look': 'look_cam',
         'feeling': 'expressive', 'family': 'with_family', 'body': 'full_body', 'play': 'playing',
         'place': 'wide_shot', 'sleep': 'sleeping',
         'grow': 'growing', 'outing': 'outdoor', 'special': 'special_day', 'eat': 'eating', 'held': 'held'}    # --wdetail 짧은 이름 → 기준


def parse_weights(text):
    """'sharp=.15,eyes=.25,…' → {기준: 가중치} · 안 적은 기준은 detail.W 값 그대로"""
    w = dict(D.W)
    for part in filter(None, (p.strip() for p in text.split(','))):
        name, _, val = part.partition('=')
        key = WKEYS.get(name.strip())
        if key is None:
            raise CommandError(f'--wdetail 이름 "{name}" 을 모르겠어요 (쓸 수 있는 이름: {", ".join(WKEYS)})')
        try:
            w[key] = float(val)
        except ValueError:
            raise CommandError(f'--wdetail "{part}" 의 숫자를 확인해 주세요')
        if not math.isfinite(w[key]) or w[key] < 0:
            raise CommandError(f'--wdetail "{part}": 0 이상의 보통 숫자여야 해요')
    if sum(w.values()) <= 0:
        raise CommandError('--wdetail 선호도 합이 0 보다 커야 해요')
    return w


SHORT = {'face_sharp': '얼굴선명', 'face_bright': '얼굴밝기', 'face_size': '얼굴크기', 'frontal': '정면',
         'not_cut': '안잘림', 'eyes_open': '눈뜸', 'smile': '웃음',
         'calm': '안울음', 'face_clear': '안가림', 'look_cam': '카메라',
         'expressive': '생생표정', 'with_family': '가족', 'full_body': '전신', 'playing': '놀이',
         'wide_shot': '장소', 'sleeping': '잠',
         'growing': '성장', 'outdoor': '나들이', 'special_day': '특별한날', 'eating': '먹기', 'held': '안김'}   # 세부 기준 짧은 이름 (1등/2등)

EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}


def short(name):
    """화면 · 정답 파일용 짧은 이름 (AI 생성 파일 앞부분 · 확장자 뺌)"""
    return Path(name).stem.replace('Gemini_Generated_Image_', '')


def auto_answer(keys):
    """파일 이름 규칙으로 정답 묶음 · 못 나온 컷 → (묶음 목록, 못 나온 컷 set)"""
    groups, bad = {}, set()
    for k in keys:
        parts = k.split('_')
        if len(parts) < 2 or not parts[0].startswith('묶음'):    # IMG_1234 같은 이름은 혼자인 사진으로
            continue
        groups.setdefault(parts[0], []).append(k)
        if len(parts) >= 3:
            bad.add(k)
    return [g for g in groups.values() if len(g) > 1], bad


def read_answer(path):
    groups = []
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():   # utf-8-sig: 메모장 BOM 도 괜찮게
        line = line.strip()
        if line and not line.startswith('#'):
            groups.append([x.strip() for x in line.split(',') if x.strip()])
    return groups


class Command(BaseCommand):
    help = '사진 폴더의 선명도 · 밝기 · 얼굴 · 지문 · 묶음 · 베스트 컷을 보여 줌 (기준값 실험용)'

    def add_arguments(self, parser):
        parser.add_argument('folder')
        parser.add_argument('--blur', type=float, default=Q.BLUR_LIMIT, help=f'흐림 기준 (기본 {Q.BLUR_LIMIT})')
        parser.add_argument('--dark', type=float, default=Q.DARK_LIMIT, help=f'어두움 기준 (기본 {Q.DARK_LIMIT})')
        parser.add_argument('--similar', type=int, default=Q.SIMILAR_LIMIT, help=f'비슷한 사진 기준 (기본 {Q.SIMILAR_LIMIT})')
        parser.add_argument('--groups', action='store_true', help='비슷한 사진 묶음 + 베스트 컷')
        parser.add_argument('--brief', action='store_true', help='사진마다 줄 · 비슷한 짝은 빼고 요약만')
        parser.add_argument('--method', choices=['average', 'dbscan'], default='average', help='묶는 방법 (기본 average)')
        parser.add_argument('--thresh', type=float, default=B.THRESH, help=f'average 기준 (기본 {B.THRESH})')
        parser.add_argument('--eps', type=float, default=B.EPS, help=f'dbscan 기준 (기본 {B.EPS})')
        parser.add_argument('--sweep', default='', help='기준값 여러 개를 쉼표로 (예: 0.1,0.2,0.3) → 한 줄씩 비교')
        parser.add_argument('--answer', default='', help='정답 묶음 파일 (예: album/ml/answers/bestcut_42.txt)')
        parser.add_argument('--feature', default=B.DEFAULT_FEATURE,
                            help='특징 종류 쉼표로: full(사진 전체 CNN) · crop(아기 부분 CNN) · color(옷 색) · crop+color')
        parser.add_argument('--wcolor', type=float, default=B.W_COLOR, help=f'crop+color 의 옷 색 비율 (기본 {B.W_COLOR})')
        parser.add_argument('--moments', default=None,
                            help='부모가 고르는 "보고 싶은 순간" (최대 3개) 예: "feeling,family" · 쓸 수 있는 것: ' + ', '.join(D.MOMENTS))
        parser.add_argument('--wdetail', default='',
                            help='세부 기준 선호도 바꿔 보기 (파일은 그대로) 예: "sharp=.15,eyes=.15,smile=.1,calm=.2,clear=.1,look=.05,frontal=.1,bright=.05,size=.05,cut=.05" (안 적은 기준은 detail.W 값 · 합은 1 이 아니어도 비율로 나눔)')
        parser.add_argument('--old-best', action='store_true', help='베스트 컷을 예전 3기준(얼굴 · 선명 · 밝기)으로 (비교용)')
        parser.add_argument('--reason', action='store_true', help='1 · 2등이 비슷한 묶음의 선정 이유 (7단계)')
        parser.add_argument('--ai', action='store_true', help='--reason 을 GPT 로 (AI 생성 · 동의한 사진만!)')
        parser.add_argument('--kmeans', type=int, default=0, help='비교용 KMeans 묶음 수 (0 = 안 함)')

    def handle(self, *args, **opts):
        old = D.W
        try:
            return self._run(*args, **opts)
        finally:
            D.W = old       # --wdetail 은 이 명령 안에서만 (같은 프로세스의 다른 실행 · 시험으로 새지 않게)

    def _run(self, folder, blur, dark, similar, groups, brief, method, thresh, eps, sweep, answer, kmeans, feature, wcolor, reason, ai, old_best, wdetail='', moments=None, **_):
        files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXTS) if Path(folder).is_dir() else []
        if not files:
            raise CommandError(f'사진이 없어요: {folder}')
        groups = groups or bool(sweep)
        kinds = [k.strip() for k in feature.split(',') if k.strip()]
        ok = {'full', 'crop', 'color', 'crop+color', 'full+color'}
        if not kinds or set(kinds) - ok:
            raise CommandError(f'--feature 는 {", ".join(sorted(ok))} 중에서 골라 주세요')
        if not 0 <= wcolor <= 1:
            raise CommandError('--wcolor 는 0~1 사이로 넣어 주세요')
        B.W_COLOR = wcolor
        try:                                   # 입력 오류는 사진을 읽기 전에 알려 주기
            values = [float(x) for x in sweep.split(',') if x.strip()]
            ans = read_answer(answer) if answer and answer != 'auto' else None
        except (ValueError, OSError) as e:
            raise CommandError(f'--sweep 숫자나 --answer 파일을 확인해 주세요: {e}')
        if moments is not None:     # 부모가 고른 순간 → 가중치 (--wdetail 이 있으면 그 위에 덮어씀)
            names = [m.strip() for m in moments.split(',') if m.strip()]
            try:
                D.W = D.weights_for(names)
            except ValueError as e:
                raise CommandError(f'--moments: {e}')
            self.stdout.write('보고 싶은 순간 (--moments): ' + ' · '.join(D.MOMENTS[m][0] for m in (names or D.DEFAULT_MOMENTS)))
        if wdetail:     # 이 명령 안에서만 D.W 를 바꿈 (detail.py 파일은 그대로 · 마음에 들면 직접 적기)
            D.W = parse_weights(wdetail)
        if moments is not None or wdetail:
            tot = sum(D.W.values()) or 1      # 선호도 = 이 기준이 전체 점수에서 차지하는 몫 (%)
            self.stdout.write('선호도: ' + ' · '.join(f'{SHORT[k]} {v / tot:.0%}' for k, v in sorted(D.W.items(), key=lambda x: -x[1]) if v))
        rows, info = [], []
        use_clip = False
        if groups and not old_best:
            from album.ml import scene as SC
            use_clip = SC.available()
            self.stdout.write('베스트 컷: 세부 기준' + ('' if use_clip else ' (CLIP 없음 → 눈 뜸 · 웃음 · 안 울음 · 안 가림 · 카메라 · 생생표정 · 전신 · 놀이 · 잠 빼고)')
                              + '  (예전 3기준은 --old-best)')
        self.stdout.write(f'얼굴 검출기: {F.detector_name()}  (yunet 이 아니면 python manage.py ml_models)')
        if not brief:
            self.stdout.write(f'{"파일":<28} {"선명도":>8} {"밝기":>6} {"얼굴":>4} {"얼굴점수":>8}  판정        지문')
        for p in files:
            img = Q.load(p)
            if img is None:
                self.stdout.write(f'{p.name[:28]:<28}  (못 읽음)')
                continue
            s, b, h = Q.sharpness(img), Q.brightness(img), Q.dhash(img)
            fa = F.analyze(img)
            tags = ' '.join(t for t, on in (('흐림', s < blur), ('어두움', b < dark), ('얼굴없음', fa['no_face'])) if on) or '좋음'
            if not brief:
                self.stdout.write(f'{p.name[:28]:<28} {s:8.1f} {b:6.1f} {fa["faces"]:>4} {fa["face_score"]:8.2f}  {tags:<10}  {h}')
            rows.append((p.name, h))
            if groups:
                info.append({'key': short(p.name), 'path': p, 'dhash': h, 'sharpness': s, 'brightness': b,
                             'face_score': fa['face_score'], 'feats': B.make_features(img, fa['best'], kinds), 'taken_at': Q.taken_at(p)})
                if not old_best:      # 세부 기준 10개 (12/24 · album/ml/detail.py · CLIP 기준 5개는 있을 때만)
                    info[-1]['detail'] = D.scores(img, fa['best'], use_clip=use_clip, n_faces=fa['faces'], all_faces=fa['list'])
        if not brief:
            self._pairs(rows, similar)
        if not groups:
            return
        bad = set()
        if answer == 'auto':
            ans, bad = auto_answer([m['key'] for m in info])
            self.stdout.write(f'정답 (파일 이름): 묶음 {len(ans)}개 · 못 나온 컷 {len(bad)}장')
        cnn = B.cnn_available()
        timed = sum(1 for m in info if m['taken_at'])
        self.stdout.write(f'CNN 특징: {"있음" if cnn else "없음 (torch · torchvision 설치하면 2차 묶기)"} · '
                          f'찍은 시간 있는 사진 {timed}/{len(info)}장 (없으면 시간 나누기 안 함)')
        if sweep:
            for kind in kinds:
                data = B.use_feature(info, kind)
                self.stdout.write(f'\n기준값 비교 ({method} · 특징 {kind}' + (f' · 옷 색 {wcolor}' if '+' in kind else '') + ')')
                for v in values:
                    gs = B.group_photos(data, method=method, thresh=v, eps=v, similar=similar)
                    self.stdout.write(f'  {v:.2f} → 묶음 {len(gs):2d}개 (혼자 {sum(len(g) == 1 for g in gs):2d}) ' + self._score(gs, ans))
            return
        info = B.use_feature(info, kinds[0])
        gs = B.group_photos(info, method=method, thresh=thresh, eps=eps, similar=similar)
        self._groups(info, gs, method, thresh if method == 'average' else eps, ans, bad)
        if reason:
            self._reasons(info, gs, ai)
        if kmeans and cnn and any(m.get('feat') is not None for m in info):
            km = B.kmeans_groups(info, kmeans)
            self.stdout.write(f'\n비교: KMeans k={kmeans} (묶음 수를 미리 정함 · 혼자인 사진도 억지로 어딘가에 넣음) ' + self._score(km, ans))
            for n, g in enumerate(km, 1):
                self.stdout.write(f'  [{n}] {len(g)}장: ' + ', '.join(g))

    def _score(self, gs, ans):
        if not ans:
            return ''
        sc = B.pair_score(gs, ans)
        return f'· 정답 짝 {sc["right"]}/{sc["total"]} 찾음 · 틀리게 묶은 짝 {sc["wrong"]}'

    def _pairs(self, rows, similar):
        self.stdout.write(f'\n비슷한 사진 짝 (해밍 거리 ≤ {similar})')
        pairs = [(a, b, Q.hamming(ha, hb)) for i, (a, ha) in enumerate(rows) for b, hb in rows[i + 1:]]
        hit = [x for x in pairs if x[2] <= similar]
        for a, b, d in sorted(hit, key=lambda x: x[2]):
            self.stdout.write(f'  {d:2d}  {a}  ↔  {b}')
        if not hit:
            self.stdout.write('  없음')
        near = sorted((x for x in pairs if x[2] > similar), key=lambda x: x[2])[:3]
        if near:
            self.stdout.write('아깝게 빠진 짝 (기준을 올리면 묶임): ' + ' · '.join(f'{d} {a}↔{b}' for a, b, d in near))

    def _groups(self, info, gs, method, value, ans, bad=()):
        self.stdout.write(f'\n묶음 · 베스트 컷 ({method} {value}) ' + self._score(gs, ans))
        by = {m['key']: m for m in info}
        miss = 0
        for n, g in enumerate(gs, 1):
            r = B.pick_best([by[k] for k in g])
            mark = (' (1 · 2등 비슷 → 선정 이유 후보)' if r['close'] else '') + (f' (자동: {" · ".join(r["auto"])})' if r.get('auto') else '')
            if r['best'] in bad and len(g) > 1:
                miss += 1
                mark += ' ⚠ 못 나온 컷을 고름'
            others = ', '.join(sorted((k for k in g if k != r['best']), key=lambda k: -r['scores'][k]))
            self.stdout.write(f'[{n}] {len(g)}장 · 베스트 {r["best"]} {r["scores"][r["best"]]:.2f}{mark}'
                              + (f'  / 다른 컷: {others}' if others else ''))
        self.stdout.write(f'→ {len(info)}장 → 묶음 {len(gs)}개 (혼자인 사진 {sum(len(g) == 1 for g in gs)}개)')
        if bad:
            self.stdout.write(f'→ 베스트 컷으로 못 나온 컷을 고른 묶음: {miss}개 (0 이 목표)')

    def _reasons(self, info, gs, ai):
        from django.test.utils import override_settings
        with override_settings(ALBUM_REASON_GPT=ai):   # 12/24: GPT 는 기본 꺼짐 · 이 명령 안에서만 잠깐 켬 (밖으로 새지 않게)
            self._reason_rows(info, gs, ai)

    def _reason_rows(self, info, gs, ai):
        by = {m['key']: m for m in info}
        self.stdout.write(f'\n선정 이유 (1 · 2등이 비슷한 묶음만 · {"GPT (512px 사본 2장)" if ai else "규칙 문장 (로컬)"})')
        for n, g in enumerate(gs, 1):
            r = B.pick_best([by[k] for k in g])
            if not r['close']:
                continue
            first, second = sorted(g, key=lambda k: -r['scores'][k])[:2]
            got = RS.best_reason(dict(by[first], data=by[first]['path']), dict(by[second], data=by[second]['path']), consent=ai, weights=r.get('weights'))
            change = '' if got['best'] == first else f' (베스트를 {got["best"]} 로 바꿈)'
            self.stdout.write(f'[{n}] {got["by"]:<4} {got["reason"]}{change}')
            if by[first].get('detail') is not None:      # 세부 기준 1등 / 2등 (차이가 큰 것 먼저)
                d1, d2 = by[first]['detail'], by[second].get('detail') or {}
                w = r.get('weights') or D.W     # 묶음에서 쓴 가중치 (낮잠 · 가족 자동 포함 · reviewer)
                ks = sorted((k for k in d1 if w.get(k)), key=lambda k: -abs(d1[k] - d2.get(k, 0)))   # 가중치 0 인 기준은 안 보임
                self.stdout.write('     ' + ' · '.join(f'{SHORT.get(k, k)} {d1[k]:.2f}/{d2.get(k, 0):.2f}' for k in ks))
