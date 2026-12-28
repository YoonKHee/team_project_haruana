"""장면 분류 시험 (ML 4단계 · 12/24)

돌리기 (mompa 폴더에서 · AI 생성 사진만)
    python manage.py ml_scene "../../아기사진"                    ← 하위 폴더 이름이 정답 (목욕 · 식사 · 외출 · 자는 …)
    python manage.py ml_scene "../../아기사진" --conf 0.3,0.4,0.5,0.6   ← MIN_CONF 별 정확도 · 분류 안 함 비율
    python manage.py ml_scene "../../아기사진" --wrong             ← 틀린 사진 이름 보기

- 결과를 보고 album/ml/scene.py 의 MIN_CONF · 문장(SCENES)을 직접 정하기
- 사진 · 결과는 어디에도 저장 · 전송하지 않음 (화면에 숫자만)
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from album.ml import quality as Q
from album.ml import review as R
from album.ml import scene as S

EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}


class Command(BaseCommand):
    help = '하위 폴더 이름을 정답으로 장면 분류(CLIP 제로샷) 정확도 · 혼동 행렬을 보여 줌'

    def add_arguments(self, parser):
        parser.add_argument('folder')
        parser.add_argument('--conf', default='', help='MIN_CONF 여러 개를 쉼표로 (예: 0.3,0.4,0.5)')
        parser.add_argument('--wrong', action='store_true', help='틀린 사진 이름 보기')

    def handle(self, folder, conf, wrong, **_):
        try:
            confs = [float(x) for x in conf.split(',') if x.strip()] or [S.MIN_CONF]
        except ValueError as e:
            raise CommandError(f'--conf 숫자를 확인해 주세요: {e}')
        root = Path(folder)
        subs = [(d, S.folder_label(d.name)) for d in sorted(root.iterdir()) if d.is_dir()] if root.is_dir() else []
        subs = [(d, lab) for d, lab in subs if lab]
        if not subs:
            raise CommandError(f'정답을 알 수 있는 하위 폴더가 없어요 (이름에 목욕 · 식사 · 외출 · 자는 · 놀이 · 집): {folder}')
        if not S.available():
            raise CommandError('CLIP 을 못 불러왔어요: pip install -r requirements-ai.txt (처음엔 모델 약 600MB 를 받음)')
        names = {k: v[0] for k, v in S.SCENES.items()}
        rows, wrongs, unread, flags = [], [], [], []
        for d, lab in subs:
            files = sorted(p for p in d.iterdir() if p.suffix.lower() in EXTS)
            self.stdout.write(f'{d.name}: {len(files)}장 (정답 {names[lab]})')
            for p in files:
                img = Q.load(p)
                if img is None:
                    unread.append(f'{d.name}/{p.name}')
                    continue
                r = S.classify(img, min_conf=0)
                pred = r['top']                          # 잠 우선 규칙까지 적용한 1등
                rows.append((lab, pred, r['conf']))
                flags.append((lab, R.decide(r, 1e9, None)[1] == 'exposure'))   # 목욕 → A08 로 갈지 (흐림 · 얼굴은 빼고)
                if pred != lab:
                    wrongs.append((d.name, p.name, names[pred], r['conf']))
        if unread:
            self.stdout.write(f'못 읽은 사진 {len(unread)}장 (결과에서 빠짐): ' + ', '.join(unread[:5]))
        self.stdout.write(f'\nMIN_CONF 별 (정확도 = 분류한 사진 중 맞은 비율)')
        for c in confs:
            ev = S.evaluate(rows, c)
            self.stdout.write(f'  {c:.2f} → 정확도 {ev["acc"]:.1%} ({ev["right"]}/{ev["done"]}) · 분류 안 함 {ev["skip"]:.1%}')
        bath = [f for lab, f in flags if lab == 'bath']
        other = [f for lab, f in flags if lab != 'bath']
        self.stdout.write(f'\nA08 확인 필요로 보낼 사진 (목욕 확률 ≥ {R.BATH_FLAG} 또는 1등): '
                          f'목욕 {sum(bath)}/{len(bath)}장 · 다른 장면 {sum(other)}/{len(other)}장 (목욕은 전부, 다른 장면은 적을수록 좋음)')
        ev = S.evaluate(rows, confs[0])
        cols = [k for k in S.SCENES] + ['모름']
        self.stdout.write(f'\n혼동 행렬 (MIN_CONF {confs[0]} · 줄 = 정답, 칸 = 예측)')
        self.stdout.write('정답\\예측 ' + ' '.join(f'{names.get(k, k):>4}' for k in cols))
        for truth in [k for k in S.SCENES if k in ev['matrix']]:
            line = ev['matrix'][truth]
            self.stdout.write(f'{names[truth]:<8} ' + ' '.join(f'{line.get(k, 0):>4}' for k in cols))
        if wrong:
            self.stdout.write('\n틀린 사진 (1등 확신도 순)')
            for folder_name, name, pred, c in sorted(wrongs, key=lambda x: -x[3]):
                self.stdout.write(f'  {folder_name}/{name[:40]} → {pred} {c:.2f}')
