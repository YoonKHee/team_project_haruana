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
