"""알레르기 결과지 글자 읽기(OCR) — Django 화면과 실습 파서(ocr_lab/ocr/hybrid2.py)를 잇는 얇은 연결

- 파서는 복사하지 않음: ocr_lab/ocr 한 곳만 씀 (파서 개선은 그 폴더에서 · 이 파일은 그대로)
- 결과지는 우리 서버 안에서만 읽음 (외부 AI · 클라우드 OCR 로 보내지 않음)
- 원본은 디스크 · 세션에 남기지 않음: 메모리에서 디코드(EXIF 는 디코드하면 사라짐) → 개인정보 줄 가린 사본(JPEG)만 돌려줌
- easyocr · pytesseract · cv2 가 없으면 available() = False → views 는 예시 결과로
- 설치: requirements-ocr.txt (+ Tesseract 프로그램 · kor 언어팩 따로)
"""
import base64
import logging
import re
import sys
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

OCR_DIR = Path(__file__).resolve().parent / 'ocr_lab' / 'ocr'
MASK_WIDTH = 800             # 가린 사본 가로 px
JPEG_QUALITY = 70
PDF_MSG = '이 컴퓨터엔 PDF 읽기가 설치되지 않았어요. 사진으로 올리거나 직접 입력해 주세요'   # pypdfium2 없을 때
PDF_LOCKED_MSG = '비밀번호가 걸린 PDF는 열 수 없어요. 비밀번호를 풀고 올리거나 사진으로 올려 주세요'
PDF_BAD_MSG = 'PDF를 열 수 없어요. 다시 저장해서 올리거나 사진으로 올려 주세요'
PDF_MAX_SIDE = 2246    # PDF 한 쪽을 그릴 때 긴 변 = 서버 펴기(prep.flatten_doc)의 A4 1588×2246 과 같게
                       #  OCR(hybrid2)이 이 크기에 맞춰져 있음 → 200dpi(1655×2340)로 그리면 찾은 줄 75 → 47 (12/23 시험)
                       #  쪽이 아무리 커도 이 크기로 그려서 메모리도 아낌
PDF_OVERSAMPLE = 2     # 2배로 크게 그린 뒤 사진처럼(INTER_AREA) 줄임 → 바로 그릴 때보다 글자 가장자리가 OCR 에 맞음
                       #  (12/23 · 7장 비교: 찾은 줄 451 → 458 · 확인 필요 36 → 33 · 놓친 오류 1 → 0 · 쪽당 0.05 → 0.17초)
FAIL_MSG = '결과지 글자를 읽지 못했어요. 밝은 곳에서 반듯하게 다시 찍거나 직접 입력해 주세요'
# 개인정보 줄을 찾는 낱말 (띄어쓰기 · 대소문자 무시)
PERSONAL_WORDS = ('이름', '성명', '환자명', '수진자', '생년월일', '생일', '등록번호', '환자번호', '병록번호',
                  '차트번호', '주민', '연락처', '전화', '주소', 'name', 'dob', 'birth', 'patient', 'chart')
# 머리 부분(표 위)에서 날짜 · 번호처럼 보이는 낱말도 가림
PERSONAL_TOKEN = re.compile(r'\d{2,4}[-./]\d{1,2}[-./]\d{1,2}|\d{6}-?\d{7}|[A-Za-z]{0,3}-?\d{5,}')

_lock = threading.Lock()     # EasyOCR Reader 는 한 번에 하나만 (동기 처리 · 1차)
_mod = None                  # 늦게 불러온 hybrid2 (처음 한 번만 · 무거움)
_err = None


def _load():
    """ocr_lab/ocr 를 sys.path 에 넣고 hybrid2 를 늦게 import (EasyOCR Reader 생성 포함 · 처음 한 번 수십 초)"""
    global _mod, _err
    if _mod is not None or _err is not None:
        return _mod
    with _lock:
        if _mod is None and _err is None:
            try:
                if str(OCR_DIR) not in sys.path:
                    sys.path.insert(0, str(OCR_DIR))
                import hybrid2            # noqa: E402  (ocr2 · prep2 · ocr_easy 도 같이)
                _mod = hybrid2
            except ImportError as e:      # easyocr · pytesseract · cv2 · numpy 없음
                _err = e
                logger.info('알레르기 OCR 꺼짐: %s', e)
    return _mod


class PdfError(Exception):
    """PDF 를 못 엶 (비밀번호 · 깨진 파일) → str(e) 가 화면 안내 문구"""


# ─────────────────────────────────────────────
# PDF 결과지 (12/23) — 휴대폰 스캔 앱 · 병원 앱이 주는 PDF
# - pypdfium2 (크롬의 PDF 엔진 · pip 하나 · Apache/BSD 라이선스) 로 쪽마다 그림으로 바꿔 사진과 같은 OCR 에 넣음
# - 우리 서버 메모리 안에서만 (바꾼 그림 · 원본 PDF 모두 저장 안 함)
# - PDF 안의 글자를 바로 꺼내는 방법은 나중에 (스캔한 PDF 엔 글자가 없고 파서를 새로 짜야 함)
# ─────────────────────────────────────────────
def pdf_available():
    """PDF 읽기 라이브러리(pypdfium2)가 있나"""
    import importlib.util
    return importlib.util.find_spec('pypdfium2') is not None


_PDF_LOCK = threading.Lock()    # PDFium 은 여러 스레드가 동시에 쓰면 안 됨 → 열기 ~ 닫기를 한 번에 하나씩 (reviewer 12/23)


def _open_pdf(f):
    import pypdfium2 as pdfium
    data = f.read()
    if hasattr(f, 'seek'):
        f.seek(0)                       # 검사한 뒤에도 다시 읽을 수 있게
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        raise PdfError(PDF_LOCKED_MSG if 'password' in str(e).lower() else PDF_BAD_MSG)


def pdf_page_count(f):
    """PDF 쪽 수 (올리기 검사 · '최대 3장' 에 쪽 수로 셈) — 못 열면 PdfError"""
    with _PDF_LOCK:
        pdf = _open_pdf(f)
        try:
            return len(pdf)
        finally:
            pdf.close()


def pdf_images(f):
    """PDF 쪽마다 그림(BGR) 목록 — 못 열면 PdfError"""
    import cv2
    import numpy as np
    with _PDF_LOCK:
        pdf = _open_pdf(f)
        try:
            imgs = []
            for i in range(len(pdf)):
                page = pdf[i]
                w, h = page.get_size()                       # 포인트 (1/72 인치)
                scale = PDF_MAX_SIDE / max(w, h, 1)        # 긴 변을 2246px 로 (A4 면 1588×2246)
                rgb = np.asarray(page.render(scale=scale * PDF_OVERSAMPLE).to_pil().convert('RGB'))
                size = (max(1, round(w * scale)), max(1, round(h * scale)))
                img = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
                imgs.append(cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
                del rgb
                page.close()
            return imgs
        finally:
            pdf.close()


def available():
    """글자 읽기를 쓸 수 있나 (패키지 + Tesseract 프로그램)"""
    if _load() is None:
        return False
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
    except Exception:             # Tesseract 프로그램이 없음
        return False
    return True


def _item_names():
    """결과지 코드 → 한글 재료 이름 (items3 ITEMS → items ITEMS 순서)"""
    names = {}
    try:
        import items, items3
        for code, _en, ko, *_ in items.ITEMS:
            names[code] = ko
        for it in items3.ITEMS:
            if it['code']:
                names[it['code']] = it['name_ko']
    except ImportError:
        pass
    return names


# 파서의 '확인 필요' 이유 → 부모가 읽는 말 (B03 동그라미 ! 말풍선 · 짧게 · 12/22 · AllergyResult.check_reason 에 저장)
REASON_TEXT = {
    '수치 없음': '수치를 못 읽었어요',
    '두 엔진 Class 다름': '수치가 흐릿해요',
    '두 엔진 수치 다름': '수치가 흐릿해요',
    'Class 못 읽어 수치로 계산': 'Class를 수치로 계산했어요',
    '수치와 Class 안 맞음': '수치와 Class가 안 맞아요',
    '같은 코드 두 줄': '재료 이름을 확인해 주세요',
    '코드 확실하지 않음': '재료 이름을 확인해 주세요',
    '소수점을 다시 읽어 채움': '소수점을 다시 읽어 채웠어요',   # 12/23 H2 · 결과지와 꼭 비교
    '확대해 다시 읽어 채움': '수치를 다시 읽어 채웠어요',        # 12/28 F2 · 결과지와 꼭 비교
    '끊긴 수치 조각을 이어 붙임': '수치를 이어 읽었어요',         # 12/28 F1
    '코드를 한글 이름으로 찾음': '재료 이름을 확인해 주세요',     # 12/28 C
    '하한이 다른 줄과 다름': '수치가 흐릿해요',                   # 12/28 A
}


def _reason(why):
    """파서 why ('두 엔진 Class 다름(12.3);…') → 부모용 문장 (여러 개면 ' · ' 로 이음 · 100자 이내)"""
    texts = []
    for w in (why or '').split(';'):
        t = REASON_TEXT.get(w.split('(')[0].strip())
        if t and t not in texts:
            texts.append(t)
    return ' · '.join(texts)[:100]


def _to_row(code, p, names, used):
    """파서 결과 한 줄 → B03 줄 {'name','value','klass','unsure','reason'} (확실하지 않으면 unsure · 추측하지 않음)
    reason: 왜 다시 봐야 하는지 (AllergyResult.check_reason)"""
    name = names.get(code, code)
    if name in used:                         # 같은 이름(…성분) 이 여러 코드면 코드를 붙여 구분
        name = f'{name} ({code})'
    name = name[:20]
    used.add(name)
    val = p.get('val')
    if val is None:                          # 수치 못 읽음 → 비워 두고 부모가 적게 (Class 도 비움 · 0 으로 두지 않음)
        return {'name': name, 'value': '', 'klass': '', 'unsure': True, 'reason': REASON_TEXT['수치 없음']}
    cls = p.get('cls')
    unsure = bool(p.get('check')) or not isinstance(cls, int)
    return {'name': name, 'value': val, 'klass': cls if isinstance(cls, int) else '',
            'unsure': unsure, 'reason': _reason(p.get('why')) if unsure else ''}


def _decode(f):
    import cv2
    import numpy as np
    data = f.read()
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)   # 디코드한 픽셀만 씀 → EXIF(위치 등) 없음
    del data, arr
    return img


def _parse_with_words(img):
    """hybrid2.parse 를 그대로 부르면서, 안에서 읽은 낱말 · 그 좌표의 그림을 같이 받아 둠 (가리기에 재사용)"""
    h2 = _mod
    import ocr_easy, prep2
    seen = {}
    orig_words, orig_flat, orig_up = ocr_easy.easy_words, prep2.flatten_doc, prep2.upright

    def words_hook(g, *a, **k):
        ws = orig_words(g, *a, **k)
        seen['img'], seen['words'] = g, [dict(w) for w in ws]
        return ws

    def flat_hook(im, *a, **k):
        out = orig_flat(im, *a, **k)
        seen['flat'] = out
        return out

    def up_hook(im, *a, **k):            # 똑바로 세운 그림이 낱말 좌표의 기준 (12/23 · 가리기가 같은 그림에 맞게)
        out = orig_up(im, *a, **k)
        seen['flat'] = out
        return out

    with _lock:
        ocr_easy.easy_words, prep2.flatten_doc, prep2.upright = words_hook, flat_hook, up_hook
        try:
            out = h2.parse(img)
        finally:
            ocr_easy.easy_words, prep2.flatten_doc, prep2.upright = orig_words, orig_flat, orig_up
    base = seen.get('flat')
    if base is None or 'img' not in seen or base.shape[:2] != seen['img'].shape[:2]:
        base = seen.get('img', img)          # 낱말 좌표와 같은 크기의 그림
    return out, base, seen.get('words')


def mask_personal(img, words=None):
    """이름 · 생년월일 · 등록번호 등 개인정보 줄을 검은 사각형으로 가린 사본 (가로 800px)
    words: parse 안에서 읽은 낱말 [{x,y,w,t}] (없으면 위쪽 머리 부분을 통째로 가림 · 안전한 쪽)"""
    import cv2
    import numpy as np
    m = img.copy()
    H, W = m.shape[:2]
    boxes = []
    if words:
        import ocr2
        from hybrid2 import code_of, VAL
        rows = ocr2.rows_of([dict(w) for w in words])
        gaps = sorted(b['y'] - a['y'] for a, b in zip(rows, rows[1:]) if b['y'] > a['y'])
        half = int(min(max(gaps[len(gaps) // 2] * 0.6 if gaps else 20, 12), 40))
        # 표 시작 = 코드 · 수치가 같이 있는 첫 줄 (그 위가 머리 부분)
        table_top = next((r['y'] for r in rows
                          if any(code_of(t['t']) for t in r['w']) and any(VAL.match(t['t']) for t in r['w'])), None)
        found = False
        for r in rows:
            text = re.sub(r'\s+', '', ''.join(t['t'] for t in r['w'])).lower()
            in_head = table_top is None or r['y'] < table_top - half
            if any(k in text for k in PERSONAL_WORDS) and in_head:
                boxes.append((0, r['y'] - half, W, r['y'] + half))       # 그 줄 전체
                found = True
            elif in_head:
                for t in r['w']:
                    if PERSONAL_TOKEN.search(t['t']):
                        boxes.append((t['x'] - 6, r['y'] - half, t['x'] + t['w'] + 6, r['y'] + half))
        if not found:                           # 낱말을 못 찾음 → 표 위 머리 부분 통째로
            boxes.append((0, 0, W, (table_top - half) if table_top else int(H * 0.25)))
    else:
        boxes.append((0, 0, W, int(H * 0.25)))
    for x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = (max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1)))
        if x1 > x0 and y1 > y0:
            m[y0:y1, x0:x1] = 0
    scale = MASK_WIDTH / W
    m = cv2.resize(m, (MASK_WIDTH, max(1, int(H * scale))), interpolation=cv2.INTER_AREA)
    if m.ndim == 2:
        m = cv2.cvtColor(m, cv2.COLOR_GRAY2BGR)
    return m


def _jpeg_b64(pages):
    """가린 사본들을 세로로 이어 JPEG 하나 → base64 문자열"""
    import cv2
    import numpy as np
    img = pages[0] if len(pages) == 1 else np.vstack(pages)
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return base64.b64encode(buf.tobytes()).decode('ascii') if ok else ''


def read_sheet(uploaded_files, on_step=None):
    """올린 결과지(1~3장) 읽기 → dict(ok, msg, items, masked_jpeg_b64, pages)
    - ok=False 면 msg 를 화면에 안내 (흐림 · PDF · 못 읽음)
    - items: B03 줄 형식 (확실하지 않은 줄은 unsure=True · 수치 못 읽으면 value '')
    - on_step(n): 지금 단계 알려 주기 (12/22 · 뒤에서 읽을 때 B03 '읽는 중' 단계 막대용)
        1 글자 읽기 · 2 개인정보 가리기 · 3 항목 찾기 (views.READ_STEPS 와 같은 순서)"""
    step = on_step or (lambda n: None)
    res = {'ok': False, 'msg': '', 'items': [], 'masked_jpeg_b64': '', 'pages': len(uploaded_files)}
    if _load() is None:
        res['msg'] = '이 컴퓨터엔 글자 읽기가 설치되지 않았어요'
        return res
    # 사진은 그대로 · PDF 는 쪽마다 그림으로 (12/23) → 한 줄로 펼쳐 '장' 으로 셈
    imgs = []
    for f in uploaded_files:
        if getattr(f, 'content_type', '') == 'application/pdf':
            if not pdf_available():
                res['msg'] = PDF_MSG
                return res
            try:
                imgs += pdf_images(f)
            except PdfError as e:
                res['msg'] = str(e)
                return res
        else:
            imgs.append(_decode(f))
    res['pages'] = len(imgs)
    names = _item_names()
    used, masked = set(), []
    parsed = {}
    for n, img in enumerate(imgs, 1):
        page = f' ({n}번째 장)' if len(imgs) > 1 else ''
        if img is None:
            res['msg'] = f'사진을 열 수 없어요{page}. JPG · PNG 로 다시 올려 주세요'
            return res
        photo = _mod.check_photo(img)
        if not photo['ok']:
            res['msg'] = (photo['msg'] or '사진이 흐려요. 다시 찍어 주세요.') + page
            return res
        step(1)
        try:
            out, base, words = _parse_with_words(img)
        except Exception:
            logger.exception('알레르기 OCR 실패')    # 결과지 내용은 로그에 남기지 않음
            res['msg'] = FAIL_MSG
            return res
        for code, p in out.items():
            old = parsed.get(code)                # 여러 장에 같은 코드: 확실한 쪽을 씀
            if old is None or (old.get('check') and not p.get('check')):
                parsed[code] = p
        step(2)
        masked.append(mask_personal(base, words))
        del img, base
    if not parsed:
        res['msg'] = FAIL_MSG
        return res
    step(3)
    res['items'] = [_to_row(code, p, names, used) for code, p in parsed.items()]
    res['masked_jpeg_b64'] = _jpeg_b64(masked)
    res['ok'] = True
    return res
