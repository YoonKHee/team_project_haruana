"""알레르기 시드 데이터(fixture) 만들기 — CSV → allergy_seed.json (12/22)

- 무엇: 재료 26가지(Allergen) · 증상 15가지(Symptom)를 Django 가 바로 넣을 수 있는 JSON 으로 바꿈
- 원본: docs/claude/allergen_seed.csv · docs/claude/symptom_seed.csv  (CSV 가 기준 · JSON 은 여기서 만든 결과)
- 언제 돌리나: CSV 를 고쳤을 때만 (JSON 을 손으로 고치지 않기)

    python allergy/fixtures/make_allergy_seed.py        ← mompa 폴더에서 · Django 없이 돌아감
    python manage.py loaddata allergy_seed              ← models.py · migrate 다음에 DB 에 넣기

- 번호(pk): CSV 순서 그대로 고정 (재료 1~26 · 증상 1~15) → 다시 넣어도 같은 줄을 덮어써서 겹치지 않음
- 칸 이름: allergy/models.py 의 12/18 설계와 같아야 함 (칸 이름을 바꾸면 아래 fields 도 같이 바꾸기)
    Allergen: name_ko · name_en · synonyms · category · is_label_target · sort_order
    Symptom : code · group · group_name · official · label · is_emergency · sort_order
- CSV 에만 있는 칸(parent · babyfood_common · note · source 등)은 넣지 않음 (모델에 칸이 없음)
- is_label_target: label_status '현행' = True · '추가(2028 의무)' = False (목록엔 보이지만 지금 표시 대상은 아님)
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent                       # mompa/allergy/fixtures
DOCS = HERE.parents[4] / 'docs' / 'claude'                   # 저장소 루트/docs/claude
OUT = HERE / 'allergy_seed.json'

# 모델 칸 길이 (models.py max_length 와 같게) → 넘으면 loaddata 전에 여기서 알려 줌
LIMITS = {
    'allergen': {'name_ko': 30, 'name_en': 50, 'synonyms': 200, 'category': 20},
    'symptom': {'code': 20, 'group': 10, 'group_name': 20, 'official': 30, 'label': 50},
}


def read(name):
    with open(DOCS / name, encoding='utf-8-sig', newline='') as f:   # utf-8-sig: 엑셀에서 저장한 BOM 지움
        return list(csv.DictReader(f))


def check_len(model, pk, fields):
    for k, n in LIMITS[model].items():
        if len(fields[k]) > n:
            raise SystemExit(f'{model} {pk}번 {k} 가 {n}글자보다 김: {fields[k]}')


def main():
    rows = []
    for r in read('allergen_seed.csv'):
        pk = int(r['id'])
        fields = {
            'name_ko': r['name_ko'].strip(),
            'name_en': r['name_en'].strip(),
            'synonyms': r['synonyms'].strip(),                  # '달걀|계란' 처럼 | 로 나눔 (views 에서 split('|'))
            'category': r['category'].strip(),
            'is_label_target': r['label_status'].strip() == '현행',
            'sort_order': pk,
        }
        check_len('allergen', pk, fields)
        rows.append({'model': 'allergy.allergen', 'pk': pk, 'fields': fields})

    for pk, r in enumerate(read('symptom_seed.csv'), 1):
        fields = {
            'code': r['code'].strip(),
            'group': r['group'].strip(),
            'group_name': r['group_name'].strip(),
            'official': r['official'].strip(),
            'label': r['label'].strip(),
            'is_emergency': r['severe'].strip() == '1',         # 1 = 하나만 골라도 119 안내 (정해 둔 규칙)
            'sort_order': int(r['sort']),
        }
        check_len('symptom', pk, fields)
        rows.append({'model': 'allergy.symptom', 'pk': pk, 'fields': fields})

    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    n_a = sum(x['model'] == 'allergy.allergen' for x in rows)
    print(f'{OUT.name}: 재료 {n_a}개 · 증상 {len(rows) - n_a}개')


if __name__ == '__main__':
    main()
