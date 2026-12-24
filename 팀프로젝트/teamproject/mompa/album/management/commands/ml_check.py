"""사진 폴더로 ML 1단계 실험 (선명도 · 밝기 · 지문 · 비슷한 사진 짝) · 12/24

돌리기 (mompa 폴더에서 · 사진은 AI 생성 · 동의 받은 예시만)
    python manage.py ml_check 사진폴더
    python manage.py ml_check 사진폴더 --blur 80 --similar 8     ← 기준값을 바꿔 가며 실험
    python manage.py ml_check 사진폴더 --groups                  ← 비슷한 사진 묶음 + 베스트 컷 (3단계)
    python manage.py ml_check 사진폴더 --groups --eps 0.2 --kmeans 8   ← DBSCAN 기준 바꾸기 · KMeans 와 비교

- 결과를 보고 album/ml/quality.py 의 BLUR_LIMIT · DARK_LIMIT · SIMILAR_LIMIT 를 직접 정하기
  (실험한 값 · 결과를 노트북이나 docs 에 표로 남기면 '직접 한 흔적')
- 사진 · 결과는 어디에도 저장 · 전송하지 않음 (화면에 숫자만)
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from album.ml import bestcut as B
from album.ml import faces as F
from album.ml import quality as Q

EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}


class Command(BaseCommand):
    help = '사진 폴더의 선명도 · 밝기 · 얼굴 · 사진 지문 · 비슷한 사진 짝을 보여 줌 (기준값 실험용)'

    def add_arguments(self, parser):
        parser.add_argument('folder')
        parser.add_argument('--blur', type=float, default=Q.BLUR_LIMIT, help=f'흐림 기준 (기본 {Q.BLUR_LIMIT})')
        parser.add_argument('--dark', type=float, default=Q.DARK_LIMIT, help=f'어두움 기준 (기본 {Q.DARK_LIMIT})')
        parser.add_argument('--similar', type=int, default=Q.SIMILAR_LIMIT, help=f'비슷한 사진 기준 (기본 {Q.SIMILAR_LIMIT})')
        parser.add_argument('--groups', action='store_true', help='비슷한 사진 묶음 + 베스트 컷')
        parser.add_argument('--eps', type=float, default=B.EPS, help=f'DBSCAN 코사인 거리 기준 (기본 {B.EPS})')
        parser.add_argument('--kmeans', type=int, default=0, help='비교용 KMeans 묶음 수 (0 = 안 함)')

    def handle(self, folder, blur, dark, similar, groups, eps, kmeans, **_):
        files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXTS) if Path(folder).is_dir() else []
        if not files:
            raise CommandError(f'사진이 없어요: {folder}')
        rows, info = [], []
        self.stdout.write(f'얼굴 검출기: {F.detector_name()}  (yunet 이 아니면 python manage.py ml_models)')
        self.stdout.write(f'{"파일":<28} {"선명도":>8} {"밝기":>6} {"얼굴":>4} {"얼굴점수":>8}  판정        지문')
        for p in files:
            img = Q.load(p)
            if img is None:
                self.stdout.write(f'{p.name[:28]:<28}  (못 읽음)')
                continue
            s, b, h = Q.sharpness(img), Q.brightness(img), Q.dhash(img)
            fa = F.analyze(img)
            tags = ' '.join(t for t, on in (('흐림', s < blur), ('어두움', b < dark), ('얼굴없음', fa['no_face'])) if on) or '좋음'
            self.stdout.write(f'{p.name[:28]:<28} {s:8.1f} {b:6.1f} {fa["faces"]:>4} {fa["face_score"]:8.2f}  {tags:<10}  {h}')
            rows.append((p.name, h))
            if groups:
                info.append({'key': p.name, 'dhash': h, 'sharpness': s, 'brightness': b,
                             'face_score': fa['face_score'], 'feat': B.embed(img)})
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
        if groups:
            self._groups(info, eps, similar, kmeans)

    def _groups(self, info, eps, similar, kmeans):
        cnn = B.cnn_available()
        self.stdout.write(f'\n묶음 · 베스트 컷  (dHash ≤ {similar}' + (f' + CNN·DBSCAN eps {eps})' if cnn else ') ※ CNN 없음: torch · torchvision 설치하면 2차 묶기'))
        by = {m['key']: m for m in info}
        gs = B.group_photos(info, eps=eps, similar=similar)
        for n, g in enumerate(gs, 1):
            r = B.pick_best([by[k] for k in g])
            mark = ' (1 · 2등 비슷 → 선정 이유 후보)' if r['close'] else ''
            self.stdout.write(f'[{n}] {len(g)}장 · 베스트 {r["best"]} {r["scores"][r["best"]]:.2f}{mark}')
            for k in sorted(g, key=lambda k: -r['scores'][k])[1:]:
                self.stdout.write(f'      다른 컷 {k} {r["scores"][k]:.2f}')
        self.stdout.write(f'→ {len(info)}장 → 묶음 {len(gs)}개 (혼자인 사진 {sum(len(g) == 1 for g in gs)}개)')
        if kmeans and cnn:
            km = B.kmeans_groups(info, kmeans)
            self.stdout.write(f'\n비교: KMeans k={kmeans} (묶음 수를 미리 정함 · 혼자인 사진도 억지로 어딘가에 넣음)')
            for n, g in enumerate(km, 1):
                self.stdout.write(f'  [{n}] {len(g)}장: ' + ', '.join(g[:6]) + (' …' if len(g) > 6 else ''))
