# 알레르기 결과지 OCR 실습 (ocr_lab)

12/18 작업(커밋 `b5a6828`, 브랜치 `claude/mompa-subagent-setup-1218`)에서 가져옴 (12/21).
원래 위치: `팀프로젝트/2차_아이서비스/allergy_reader/ocr_lab/`

## 들어 있는 것
| 경로 | 내용 |
|---|---|
| `결과지_OCR_실습_1218.ipynb` | 실습 노트북: 설치 → 선명도 검사 → 한 장 읽기 → 정답 비교 → 변형 → 여러 양식 채점 |
| `ocr/hybrid2.py` | 최신 파서 (EasyOCR 글자 · 위치 + Tesseract Class 칸). `parse(img)` · `evaluate(img, gt)` · `check_photo(img)` |
| `ocr/ocr2.py` · `ocr_easy.py` · `prep2.py` · `prep.py` | 공통 함수 · EasyOCR 단어 변환 · 전처리 |
| `ocr/items.py` · `items3.py` | 결과지 항목 사전 (코드 · 영문 · 한글 · 재료 연결) |
| `ocr/aug.py` · `pen.py` | 사진 변형 (기울기 · 흔들림 · 그림자 · 구김 · 펜) |
| `samples/` | **가짜 결과지**(예시 · 가짜 데이터 워터마크) + 변형 ①~⑤ + 정답 CSV |

- 가짜 결과지 생성기(`gen3.py` · `gen_rand.py`)는 이 커밋에 없음 → PC 원본 폴더에 있으면 `ocr_lab/tools/` 로 옮기기
- 실제 결과지 사진은 이 폴더에 넣지 않기 (테스트 후 삭제)

## 실행 (이 폴더에서)
```bash
pip install easyocr pytesseract opencv-python
# Tesseract 프로그램 + 한국어: Windows 는 설치 파일, Linux 는 apt install tesseract-ocr tesseract-ocr-kor
jupyter notebook 결과지_OCR_실습_1218.ipynb
```
- 노트북은 `ocr/` 를 `sys.path` 에 넣고 `samples/` 를 읽음 → **ocr_lab 폴더에서 열기**
- CPU 에서 한 장 20~30초

## 명령어로 채점 · 원인 찾기 (`tools/` · 12/22)
노트북 없이 명령 한 줄로 같은 숫자를 봅니다. **mompa 폴더에서** 실행 (모두 5~7분).
```bash
# 1) 가짜 결과지 7장 채점 (노트북 10번과 같은 숫자 · silent 는 꼭 0)
python allergy/ocr_lab/tools/eval_all.py
# 2) 한 장만
python allergy/ocr_lab/tools/eval_all.py r106
# 3) silent(확인 필요 없이 틀린 줄)를 하나씩 보기 → 정답 · 읽은 값 · Tesseract 값
python allergy/ocr_lab/tools/eval_all.py r106 --silent
# 4) '두 엔진 수치 다름' 줄이 어떤 값 쌍인지 세기 (원인 찾기)
python allergy/ocr_lab/tools/diff_rows.py mast_003_p3 r106
```
| 파일 | 하는 일 |
|---|---|
| `tools/eval_all.py` | 7장 채점 · `--silent` 로 위험한 줄 보기 |
| `tools/diff_rows.py` | 두 엔진이 다르게 읽은 값 쌍 세기 |
| `tools/gen_forms.py` | 가짜 결과지 **새 양식 4종 10장** + 변형 ①~⑤ + 정답 CSV · rects 만들기 → `data/ocr_forms/` (git 제외 · OCR 안 돌림 · 검사만) (12/28) |

새 양식으로 채점 (PC · mompa 폴더에서 · 만들기 몇 초 → 채점 10장 10분 안팎)
```bash
python allergy/ocr_lab/tools/gen_forms.py                 # (a) 세로표 3 · (b) 가로표 2 · (c) 막대 2 · (d) 두 단 3 → 검사 '문제 없음' 확인
python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms            # 10장 채점
python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms form_b1 --silent   # 한 장 · silent 줄 보기
python allergy/ocr_lab/tools/eval_all.py --dir allergy/ocr_lab/data/ocr_forms --aug   # 변형 ①~⑤ 도 채점 + 변형별 합계 (6배 오래 걸림 · 흐린 사진은 선명도 검사에서 걸림으로 셈)
python allergy/ocr_lab/tools/why_sheet.py form_d1 form_b1 form_a1 --dir allergy/ocr_lab/data/ocr_forms   # 왜 안 읽히나 단계별 진단 (회전 · 두 단 나누기 · 줄마다 코드 · silent 줄 글자 · 12/28)
```
- `--seed N` 으로 다른 값 (같은 seed 면 같은 결과) · 한글 글꼴을 못 찾으면 `--font C:/Windows/Fonts/malgun.ttf`

결과 기록 (가짜 결과지 · found / val / check / silent)
| 결과지 | 12/21 (A·B 전) | 12/22 limit_val 후 | 12/22 코드 고쳐 읽기 후 | 12/22 확인 필요 줄이기 후 (E1~E3) | 12/22 '<' 2대 1 후 (F) | 12/23 Class 첫 덩어리 (G) | 12/23 G · PDF 로 올림 |
|---|---|---|---|---|---|---|---|
| mast_003 3쪽 (52줄) | 51 / 41 / – / **9** | 51 / 50 / 5 / 0 | 52 / 51 / 5 / 0 | 52 / 51 / 5 / 0 | 52 / 51 / 5 / 0 | 52 / 51 / 5 / 0 | 52 / 52 / 4 / 0 |
| r101 (76줄) | 74 / 74 / 15 / 0 | 74 / 74 / 17 / 0 | 74 / 74 / 17 / 0 | 74 / 74 / **6** / 0 | 74 / 74 / 6 / 0 | 74 / 74 / **5** / 0 | 75 / 75 / 4 / 0 |
| r102 (46줄) | 45 / 45 / 8 / 0 | 45 / 45 / 9 / 0 | 46 / 46 / 9 / 0 | 46 / 46 / **4** / 0 | 46 / 46 / 4 / 0 | 46 / 46 / 4 / 0 | 46 / 46 / 2 / 0 |
| r103 (85줄) | 82 / 82 / 3 / 0 | 82 / 82 / 9 / 0 | 84 / 84 / 9 / 0 | 84 / 84 / **3** / 0 | 84 / 84 / 3 / 0 | 84 / 84 / 3 / 0 | 85 / 85 / 2 / 0 |
| r104 (40줄) | 38 / 38 / 5 / 0 | 38 / 38 / 5 / 0 | 40 / 40 / 5 / 0 | 40 / 40 / **3** / 0 | 40 / 40 / **2** / 0 | 40 / 40 / 2 / 0 | 40 / 40 / 2 / 0 |
| r105 (75줄) | 66 / 66 / 3 / 0 | 66 / 66 / 5 / 0 | 75 / 75 / 9 / 0 | 75 / 75 / **8** / 0 | 75 / 75 / **2** / 0 | 75 / 75 / 2 / 0 | 75 / 75 / 2 / 0 |
| r106 (85줄) | 74 / 54 / 40 / **14** | 74 / 68 / 40 / 1 | 85 / 79 / 45 / 0 | 85 / 79 / **10** / 0 | 85 / 79 / 10 / 0 | 85 / 79 / 10 / 0 | 85 / 85 / 2 / 0 |
- 못 찾은 줄 30 → 3 · silent 23 → 0 · 확인 필요 97 → 39 → **32** (`eval_all.py --missing --silent` 로 확인)
- 확인 필요 32 → **31** (G · 사진) · PDF 로 올리면 **18** (12/23 · PDF 는 2배로 그린 뒤 줄여 A4 크기 · `ocr_reader.pdf_images`)
- H2 (12/23): 소수점 빠진 수치('66' · '6/' · '22') → 코드 오른쪽 그 칸을 왼쪽 40px 넓혀 Tesseract 로 다시 읽고 수치 모양이면 채움 (항상 '확인 필요' · 이유 '소수점을 다시 읽어 채움' · 추측으로 소수점 안 넣음 · 넓히지 않으면 '0' 을 '1' 로 읽었음)
  - 남은 3줄(r101 f426 · f353 · r103 e84) 모두 정답으로 채움 → 7장 찾은 줄 456 → **459/459** · 수치 맞음 449 → **452** (98.5%) · 확인 필요 31 → 34 (채운 3줄) · silent 0
- H (12/23): 똑바로 세우기 (`prep.upright` · `hybrid2.parse` 펴기 바로 뒤) — 글자 줄 방향으로 90도 · 기울기(±15도) 수평 · 가운데 띠를 똑바로/뒤집어 읽어 수치 · 코드 모양이 훨씬 많은 쪽 (180도) · Tesseract OSD 는 이 결과지에서 똑바른 것도 180도로 봐서 안 씀
  - 7장 (찾은 줄 / 확인 필요 / silent): 똑바로 456 / 31 / 0 (원본 그대로 지나감) · 90도 · 180도 0 → 456 / 31 / 0 · 3도 4 → 455 / 38 / 0 · −7도 452 / 42 / **1**
  - silent 1: −7도 r105 f20 `<0.35` → `<0.25` (Class 0 같음 · 음성 그대로 · 기울기를 돌리며 한 번 더 흐려짐 · 12MP 사진 시험에서도 나온 줄) → 사용자 결정: 그대로 둠 (12/23)
  - 한 쪽에 1~3초 더 걸림 · 시험용 기운 사진은 `prep._rotate(img, 각도, expand=True)`
- G (12/23): Class 숫자 오른쪽에 네모 칸(□□□□□□)이 있는 양식은 Class 칸을 150px 로 자르면 첫 네모가 같이 들어가 '0' 을 '1' 로 읽음 → 수치 오른쪽 첫 글자 덩어리 하나만 읽기 (`ocr2.read_cls_first` · 못 읽으면 예전 순서 그대로) · r101 PDF 확인 필요 20 → 4 · silent 0
  - 시험할 때 주의: `ocr2.read_cls` 는 `import ocr_easy` 뒤엔 EasyOCR 버전으로 바뀜 → Tesseract 버전은 `hybrid2.TESS_CLS0`
- F (12/22): '<' 값 + 결과지 Class 칸을 실제로 0 으로 읽음 → Tesseract 혼자 다르면 확인 필요 아님 (`lt_vote` · Class 를 Tesseract Class 칸에서 읽었을 때만 = 서로 따로 읽은 2표 · r105 8 → 2 · r104 3 → 2 · 나머지 그대로 · silent 0)
- 남은 3줄: r101 f426 · f353 · r103 e84 — 코드는 찾았는데 수치 소수점이 빠짐 ('66' · '6/' · '22') → '수치 없음' 확인 필요로 나옴 (부모가 B03 에서 채움)
- 확인 필요 줄이기 (hybrid2 · E1 두 엔진이 같은 수치면 Class 계산 줄 표시 안 함 · E2 '<' 를 4 로 읽음 · E3 끝자리 하나 더 붙음 → fix_tv)

## Django 연결 (12/21 · 1차: 업로드할 때 바로 읽기)
- 연결 모듈: `allergy/ocr_reader.py` → 이 폴더 `ocr/` 를 그대로 import (파서는 복사하지 않음 → **파서는 여기 `hybrid2.py` 만 고치면 화면에 바로 반영**, 서버 재시작 필요)
  - `available()`: easyocr · pytesseract · cv2 · Tesseract 프로그램이 있나 (없으면 B02 → 예시 결과 + "설치되지 않았어요" 안내)
  - `read_sheet(files)`: 메모리에서 디코드(EXIF 없음) → `check_photo` 흐림 검사 → `parse` → 코드를 한글 재료 이름으로(`items3` · `items`) → B03 줄 `{name, value, klass, unsure}`
    · `check=True` · Class 없음 · 수치 없음 → `unsure` ("다시 봐 주세요") · 수치 못 읽은 줄은 수치 · Class 를 비워 둠 (0 으로 채우지 않음)
  - `mask_personal(img, words)`: parse 안에서 읽은 낱말로 성명 · 생년월일 · 등록번호 · 환자번호 등 줄을 검게 → 가로 800px JPEG · 못 찾으면 표 위 머리 부분 통째로
  - PDF 는 아직 안 읽음 → "사진으로 올리거나 직접 입력"
- `parse()` 의 돌려주는 모양(`{code: dict(val, cls, check, why)}`)과 `check_photo()` 는 바꾸지 않기 (바꾸면 `ocr_reader.py` 도 같이)
- 설치: `pip install -r requirements-ocr.txt` + Tesseract · kor (파일 안 주석 참고)
- 세션 `allergy_ocr` 에 가린 사본(base64)과 줄만 임시 저장 → B03 저장하면 지움 (모델 연결 후 `AllergyTest.masked_file` · `AllergyResult`)
- 방식과 성능은 `docs/claude/알레르기OCR_작업메모_1217.md`
