"""allergy 자동 테스트 (12/22)

돌리기 (mompa 폴더):
    python manage.py test allergy            ← 전부 (OCR 패키지가 없으면 OCR 규칙 테스트만 건너뜀)
    python manage.py test allergy.tests.UploadFlowTests   ← 한 묶음만

묶음
  1) SmallRuleTests      작은 규칙: Class 경계값 · 숨은 칸 이유 문구 거르기 · 올린 파일 검사
  2) UploadFlowTests     뒤에서 읽기: 올리기 → '읽는 중' → 상태 JSON → 표 / 실패 → '읽기 실패' · PDF 바로 안내 · 멈춘 작업
  3) OwnerTests          주인 확인: 다른 브라우저(세션)는 결과 · 상태 모두 404
  4) OcrRuleTests        OCR 규칙(hybrid2): 코드 고쳐 읽기 · Tesseract 수치 되돌리기 — 12/22 에 확인한 예시 그대로

- 진짜 OCR 은 돌리지 않음 (가짜 read_sheet) → 몇 초면 끝남 · 읽는 정확도는 ocr_lab/tools/eval_all.py 로 봄
- 스레드는 바로 실행하지 않고 붙잡아 두었다가(FakeThread) 테스트가 원할 때 실행 → '읽는 중' 화면도 확인 가능
- ✍ 모델 연결 후: 캐시(job_key · cache) 대신 AllergyTest 를 보도록 UploadFlowTests 의 확인 부분을 바꿈
    예) self.assertEqual(AllergyTest.objects.get(public_id=pid).status, 'reading')
    로그인 · 아이가 붙으면 setUp 에서 회원 · 아이를 만들고 self.client.force_login(member)
"""
import importlib.util
import time
import uuid
from unittest import mock, skipUnless

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from . import ocr_reader, views


# ── 가짜 OCR · 가짜 스레드 ───────────────────────────
FAKE_ITEMS = [
    {'name': '달걀흰자', 'value': '5.12', 'klass': 3, 'unsure': False, 'reason': ''},
    {'name': '밀', 'value': '0.32', 'klass': 0, 'unsure': True, 'reason': '수치가 흐릿해요'},
]


def fake_read_ok(files, on_step=None):
    """진짜 read_sheet 대신: 단계 1~3 을 알리고 2줄을 읽은 것처럼 돌려줌"""
    for n in (1, 2, 3):
        on_step and on_step(n)
    return {'ok': True, 'msg': '', 'items': [dict(it) for it in FAKE_ITEMS],
            'masked_jpeg_b64': '', 'pages': len(files)}


def fake_read_fail(files, on_step=None):
    on_step and on_step(1)
    return {'ok': False, 'msg': '사진이 흐려요. 다시 찍어 주세요.', 'items': [],
            'masked_jpeg_b64': '', 'pages': len(files)}


class FakeThread:
    """threading.Thread 대신: start() 해도 바로 안 돌고, 테스트가 run_all() 할 때 돎"""
    made = []

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args
        FakeThread.made.append(self)

    def start(self):
        pass

    @classmethod
    def run_all(cls):
        while cls.made:
            t = cls.made.pop(0)
            t.target(*t.args)


def png(name='sheet.png'):
    return SimpleUploadedFile(name, b'fake-png-bytes', content_type='image/png')


# ── 1) 작은 규칙 ───────────────────────────────────
class SmallRuleTests(TestCase):
    def test_class_boundaries(self):
        # 경계값은 위 Class 로 (0.35 이상이면 1 · 0.7 이상이면 2 …)
        cases = [(0, 0), (0.34, 0), (0.35, 1), (0.69, 1), (0.7, 2), (3.49, 2), (3.5, 3),
                 (17.5, 4), (50, 5), (99.9, 5), (100, 6), (500, 6)]
        for value, klass in cases:
            with self.subTest(value=value):
                self.assertEqual(views.value_to_class(value), klass)

    def test_positive_from_class_2(self):
        self.assertEqual(views.POSITIVE_FROM, 2)          # Class 2 이상 = 양성 (CLAUDE.md 용어)

    def test_new_reasons_have_text(self):
        # 12/28 새 확인 필요 이유도 B03 말풍선 문장이 있음 (빈칸이 되지 않게)
        why = '확대해 다시 읽어 채움;끊긴 수치 조각을 이어 붙임;코드를 한글 이름으로 찾음;하한이 다른 줄과 다름(<0.35)'
        self.assertEqual(ocr_reader._reason(why), '수치를 다시 읽어 채웠어요 · 수치를 이어 읽었어요 · 재료 이름을 확인해 주세요 · 수치가 흐릿해요')

    def test_clean_reason_keeps_known_only(self):
        known = ocr_reader.REASON_TEXT['두 엔진 수치 다름']
        self.assertEqual(views.clean_reason(f'{known} · <script>alert(1)</script>'), known)
        self.assertEqual(views.clean_reason('아무 말'), '')

    def test_upload_check(self):
        self.assertTrue(views.check_upload_files([]))                       # 파일 없음
        self.assertEqual(views.check_upload_files([png()]), [])             # 정상
        self.assertTrue(views.check_upload_files([png() for _ in range(views.UPLOAD_MAX_FILES + 1)]))
        gif = SimpleUploadedFile('a.gif', b'x', content_type='image/gif')
        self.assertTrue(views.check_upload_files([gif]))                    # 형식


# ── 2) 뒤에서 읽기 ─────────────────────────────────
@mock.patch.object(views.threading, 'Thread', FakeThread)
@mock.patch.object(views.ocr_reader, 'available', lambda: True)
class UploadFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        FakeThread.made.clear()

    def upload(self, *files):
        res = self.client.post(reverse('allergy:upload'), {'files': list(files) or [png()]})
        self.assertEqual(res.status_code, 302)
        return uuid.UUID(res['Location'].rstrip('/').split('/')[-1])

    def status(self, pid):
        return self.client.get(reverse('allergy:result_status', args=[pid])).json()

    @mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_ok)
    def test_reading_then_table(self):
        pid = self.upload()
        # 아직 스레드가 안 돎 → '읽는 중'
        self.assertEqual(self.status(pid), {'status': 'reading', 'step': 1})
        page = self.client.get(reverse('allergy:result', args=[pid]))
        self.assertContains(page, '결과지를 읽고 있어요')
        self.assertNotContains(page, 'id="rs-form"')
        # 스레드 실행 → 다 읽음 → 표
        FakeThread.run_all()
        self.assertEqual(self.status(pid)['status'], 'check')
        page = self.client.get(reverse('allergy:result', args=[pid]))
        self.assertContains(page, 'id="rs-form"')
        self.assertContains(page, '달걀흰자')
        self.assertContains(page, 'rs-warn-btn')                 # 흐릿한 줄(밀) = 동그라미 !
        self.assertContains(page, '수치가 흐릿해요')              # 말풍선 이유
        self.assertContains(page, '진단이 아니에요')              # 의료 화면 필수 문구

    @mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_fail)
    def test_failed_screen(self):
        pid = self.upload()
        FakeThread.run_all()
        self.assertEqual(self.status(pid)['status'], 'failed')
        page = self.client.get(reverse('allergy:result', args=[pid]))
        self.assertContains(page, '결과지를 읽지 못했어요')
        self.assertContains(page, '사진이 흐려요')
        self.assertContains(page, reverse('allergy:manual'))     # 직접 입력 버튼
        self.assertContains(page, reverse('allergy:upload'))     # 다시 올리기 버튼

    def test_broken_pdf_told_right_away(self):
        # 12/23: PDF 도 읽음 → 깨진 PDF(또는 PDF 읽기 미설치)는 기다리게 하지 않고 올리기 화면에서 바로 안내
        pdf = SimpleUploadedFile('a.pdf', b'%PDF-1.4', content_type='application/pdf')
        res = self.client.post(reverse('allergy:upload'), {'files': [pdf]})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'PDF')
        self.assertEqual(FakeThread.made, [])

    @mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_ok)
    def test_stuck_job_becomes_failed(self):
        pid = self.upload()
        job = cache.get(views.job_key(pid))
        job['started'] = time.time() - views.OCR_STUCK_SECONDS - 1   # 5분 넘게 '읽는 중'
        cache.set(views.job_key(pid), job)
        self.assertEqual(self.status(pid)['status'], 'failed')

    @mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_ok)
    def test_original_file_dropped(self):
        pid = self.upload()
        files = FakeThread.made[0].args[1]
        FakeThread.run_all()
        self.assertTrue(all(f.closed for f in files))           # 원본(메모리 복사본)은 읽은 뒤 버림
        self.assertNotIn('files', cache.get(views.job_key(pid)))

    def test_example_result_still_opens(self):
        res = self.client.get(reverse('allergy:result', args=[views.EXAMPLE_RESULT_ID]))
        self.assertContains(res, 'id="rs-form"')


# ── 3) 주인 확인 ───────────────────────────────────
@mock.patch.object(views.threading, 'Thread', FakeThread)
@mock.patch.object(views.ocr_reader, 'available', lambda: True)
@mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_ok)
class OwnerTests(TestCase):
    def setUp(self):
        cache.clear()
        FakeThread.made.clear()

    def test_other_browser_gets_404(self):
        res = self.client.post(reverse('allergy:upload'), {'files': [png()]})
        pid = uuid.UUID(res['Location'].rstrip('/').split('/')[-1])
        FakeThread.run_all()
        other = Client()                                          # 번호만 아는 다른 브라우저
        self.assertEqual(other.get(reverse('allergy:result', args=[pid])).status_code, 404)
        self.assertEqual(other.get(reverse('allergy:result_status', args=[pid])).status_code, 404)
        self.assertEqual(self.client.get(reverse('allergy:result', args=[pid])).status_code, 200)

    def test_unknown_id_404(self):
        self.assertEqual(self.client.get(reverse('allergy:result', args=[uuid.uuid4()])).status_code, 404)


# ── 4) OCR 규칙 (hybrid2) ──────────────────────────
# hybrid2 를 불러오면 EasyOCR 모델을 올림 (수십 초) · 패키지가 없는 PC 에서는 이 묶음만 건너뜀
HAS_OCR = all(importlib.util.find_spec(m) for m in ('easyocr', 'pytesseract', 'cv2'))


@skipUnless(HAS_OCR, 'OCR 패키지(easyocr · pytesseract · opencv)가 없어 건너뜀')
class OcrRuleTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.h = ocr_reader._load()
        if cls.h is None:
            raise cls.skipTest(cls, 'hybrid2 를 불러오지 못함')

    def test_upright(self):
        # 12/23 똑바로 세우기: 옆으로 누운 · 거꾸로 결과지는 똑바로 · 똑바른 건 손대지 않음 (같은 그림 그대로)
        import cv2
        import numpy as np
        import prep
        if not ocr_reader.available():
            self.skipTest('Tesseract 프로그램이 없어 180도 판정을 못 함')
        img = cv2.imdecode(np.fromfile(str(ocr_reader.OCR_DIR.parent / 'samples' / 'r105.png'), np.uint8), cv2.IMREAD_COLOR)   # Windows 한글 경로도 (12/28)
        self.assertIs(prep.upright(img), img)
        for rot in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180):
            self.assertTrue(np.array_equal(prep.upright(cv2.rotate(img, rot)), img))

    def test_lying_check(self):
        # 12/28 ① 확인: 돌린 쪽 글자 수(수치 · 코드)로 누운 사진인지 한 번 더 봄 (가짜 결과지 c1 · 표 선 많은 양식)
        from unittest import mock
        import numpy as np
        import prep
        for now, turned, strict, want in [(23, 1, False, False),   # 막대 그래프 양식: 줄 방향만 보면 누움 → 글자로 보면 똑바름
                                          (1, 25, True, True),     # 표 선 많은 누운 사진: 줄 방향은 애매 → 글자가 훨씬 많음
                                          (10, 14, True, False),   # 애매할 땐 조금 많은 정도로는 돌리지 않음
                                          (0, 0, False, True),       # 흐려서 둘 다 못 읽음 → 줄 방향을 믿음 (예전처럼)
                                          (None, None, False, True), (None, None, True, False)]:   # Tesseract 없음 → 예전 규칙
            with mock.patch.object(prep, '_best_read', side_effect=[now, turned]):
                self.assertEqual(prep._lying(np.zeros((4, 3, 3), 'uint8'), strict=strict), want)

    def test_new_form_rules(self):
        # 12/28 가짜 결과지 새 양식(gen_forms) 진단 뒤 추가한 규칙 A ~ D
        h = self.h
        import ocr2
        mk = lambda s, x0=0: [dict(x=x0 + i * 50, y=10, w=40, t=t) for i, t in enumerate(s.split())]
        # A. 이 장의 '<' 하한과 다른 '<' 값은 확인 필요 (두 엔진이 같이 '<0.35' 를 '<0.3' 으로 읽음)
        out = {c: dict(val='<0.35', check=False, why='') for c in ('a', 'b', 'c')}
        out['d'] = dict(val='<0.3', check=False, why='')
        out['e'] = dict(val='1.20', check=False, why='')
        h.odd_limit(out)
        self.assertEqual([k for k, v in out.items() if v['check']], ['d'])
        # B. 한 줄에 항목이 둘 (가로표) → 나눔 · 수치 뒤 Class 숫자는 앞 항목에 붙음 · 수치가 하나면 그대로
        segs = h.split_items(dict(y=10, w=mk('d1 진드기 175.90 6 d205 집먼지진드기 성분 10.74')))
        self.assertEqual([' '.join(t['t'] for t in r['w']) for r in segs], ['d1 진드기 175.90 6', 'd205 집먼지진드기 성분 10.74'])
        self.assertEqual(len(h.split_items(dict(y=10, w=mk('f1 Egg 0.35 2 H')))), 1)
        # C. 한글 이름으로 코드 찾기 · 이름이 같은 코드가 여럿이면 안 찾음
        self.assertEqual(h.ko_code('양모'), 'e81')
        self.assertEqual(h.ko_code('폐니실리움'), 'm1')        # 페 → 폐 로 잘못 읽어도
        self.assertIsNone(h.ko_code('자작나무성분'))            # t215 · t216
        self.assertIsNone(h.ko_code('페니실린'))                # c1 · c2 (G · V)
        # D. 두 단 나누기: 빈 띠가 여럿이면 가운데에 가까운 것
        W, H = 1000, 1000
        ws = []
        for y in range(200, 800, 40):     # 왼쪽 표 100 ~ 480 · 오른쪽 표 520 ~ 600 · 640 ~ 900 (오른쪽 표 안에도 빈 띠)
            ws += [dict(x=100, y=y, w=60, t='f1'), dict(x=400, y=y, w=80, t='0.35'),
                   dict(x=520, y=y, w=80, t='f2'), dict(x=640, y=y, w=60, t='홍길동'), dict(x=820, y=y, w=80, t='<0.35')]
        self.assertTrue(abs(ocr2.split_cols(ws, W, H) - 500) <= 20)
        # 빈 띠 두 곳 모두 양쪽 수치 · 코드가 5개 이상 → 짝(f2 → 수치)을 끊지 않는 곳 (가운데에서 더 멀어도)
        W = 1400
        ws = []
        for y in range(200, 800, 40):
            ws += [dict(x=100, y=y, w=60, t='f1'), dict(x=300, y=y, w=80, t='0.35'),
                   dict(x=620, y=y, w=40, t='f2'), dict(x=1000, y=y, w=80, t='1.20')]
            ws += [dict(x=950, y=y + 20, w=40, t='f3'), dict(x=1200, y=y + 20, w=80, t='<0.35')]
        self.assertTrue(abs(ocr2.split_cols(ws, W, H) - 525) <= 40)
        # B 는 단위 · Class 글자 · 참고치 칸으로는 안 나눔 · C 는 머리 낱말 · 짧은 비슷한 이름을 코드로 안 봄
        self.assertEqual(len(h.split_items(dict(y=10, w=mk('f1 Egg 12.30 kU/L 3 <0.35')))), 1)
        self.assertIsNone(h.ko_code('참고치'))
        # Class 칸 오른쪽 끝: 옆 단 · 다음 항목을 넘지 않음 (d3 · 가로표)
        try:
            ocr2.XMAX = None
            self.assertEqual(ocr2._right(100, 200), 300)
            ocr2.XMAX = 150
            self.assertEqual(ocr2._right(100, 200), 150)
            import numpy as np
            ocr2.G = np.full((60, 400), 255, np.uint8)
            ocr2.XMAX = 104                                   # 읽을 칸이 없으면 오류 없이 None
            self.assertIsNone(ocr2.read_cls(30, 100))
        finally:
            ocr2.XMAX = None
        # F1 끊긴 수치 조각 잇기 (고정폭 글꼴 a3: '<0' '10' · '142' '16') · 떨어진 Class 숫자 · 코드는 안 이음
        row = lambda ps: dict(y=10, w=[dict(x=x, y=10, w=w, t=t) for t, x, w in ps])
        got = h.join_pieces(row([('d72', 306, 40), ('<0', 1359, 28), ('10', 1393, 28)]))['w']
        self.assertEqual([(t['t'], t.get('joined', False)) for t in got], [('d72', False), ('<0.10', True)])
        self.assertEqual(h.join_pieces(row([('f338', 298, 50), ('142', 1353, 40), ('16', 1399, 26)]))['w'][1]['t'], '142.16')
        self.assertEqual(len(h.join_pieces(row([('f1', 300, 30), ('0.35', 1300, 60), ('3', 1450, 14)]))['w']), 3)
        self.assertEqual(len(h.join_pieces(row([('i3', 300, 30), ('13', 340, 26)]))['w']), 2)
        self.assertEqual(len(h.join_pieces(row([('f1', 300, 30), ('66', 1300, 28), ('1', 1342, 14)]))['w']), 3)   # 바짝 붙은 Class 한 자리
        segs = h.split_items(dict(y=10, w=mk('d1 a 1.20 3 d2 b 0.35 1')))
        self.assertEqual(segs[0]['xmax'], segs[1]['w'][0]['x'] - 2)

    def test_code_fix(self):
        # (읽은 글자, 같은 줄 영문 이름) → 코드   · 12/22 가짜 결과지에서 실제로 나온 경우
        cases = [
            ('(t77)', 'sycamorepollen', 't11'),     # 1→7 · 이름으로 플라타너스
            ('(t77)', 'japanesecedar', 't17'),      # 같은 글자라도 이름이 삼나무면 t17
            ('(d707)', 'rderf2df', 'd101'),
            ('(0214)', 'ccd', 'o214'),              # 0 → o
            ('{582', 'rfage2', 'f582'),             # { → f
            ('(95)', 'ryegrass', 'g5'),             # 이름이 딱 맞는 다른 코드
            ('(f77)', 'nbosd5milk', 'f77'),         # 원래 맞는 코드는 그대로
            ('(f1)', '', 'f1'),
        ]
        for text, name, code in cases:
            with self.subTest(text=text, name=name):
                got, _ = self.h.pick_code(self.h.code_opts(text), name)
                self.assertEqual(got, code)

    def test_code_fix_loose_only_with_value(self):
        self.assertEqual(self.h.code_opts('8212', True), ['g212'])      # 수치 있는 줄: 8 → g
        self.assertEqual(self.h.code_opts('(+441)', True), ['f441'])
        self.assertEqual(self.h.code_opts('8212'), [])                  # 수치 없는 줄은 안 바꿈
        self.assertEqual(self.h.code_opts('2026', True), [])            # 연도는 코드가 아님

    def test_fix_tv(self):
        cases = [
            ('<0.10', '40.10', '<0.10'),   # Tesseract 가 '<' 를 4 로
            ('0.39', '0.391', '0.39'),     # 끝에 숫자 하나 더
            ('17.45', '17.455', '17.45'),
            ('0.3', '0.31', '0.31'),       # 소수 한 자리 값은 안 바꿈
            ('0.19', '0.79', '0.79'),      # 진짜 다른 값은 그대로 → '확인 필요'
            ('0.40', '40.10', '40.10'),    # EasyOCR 이 '<' 가 아니면 안 바꿈
        ]
        for val, tv, want in cases:
            with self.subTest(val=val, tv=tv):
                self.assertEqual(self.h.fix_tv(val, tv), want)

    def test_same_text_and_limit(self):
        self.assertTrue(self.h.same_text('<0.10', '0.10'))          # Tesseract 가 '<' 를 빼먹어도 같음
        self.assertFalse(self.h.same_text('<0.15', '<0.75'))
        self.assertEqual(self.h.limit_val('<0.75', '<0.15'), '<0.15')   # '<' 값 숫자는 Tesseract
        self.assertEqual(self.h.limit_val('<0.15', '<5'), '<0.15')

    def test_lt_vote(self):
        # 12/22 F: '<' 값 + 결과지 Class 칸 0 → Tesseract 혼자 달라도 확인 필요 아님 (2대 1)
        self.assertTrue(self.h.lt_vote('<0.35', 0))
        self.assertFalse(self.h.lt_vote('<0.35', None))    # Class 칸을 못 읽었으면 안 씀
        self.assertFalse(self.h.lt_vote('<0.35', 2))       # Class 칸이 양성이면 안 씀 (부모가 확인)
        self.assertFalse(self.h.lt_vote('0.35', 0))        # '<' 가 아닌 수치는 안 씀


# ── 4) PDF 결과지 (12/23) ──────────────────────────
def make_pdf(pages=1):
    """빈 A4 쪽 n 개짜리 PDF (Pillow 로 만듦 · 글자 없음)"""
    import io
    from PIL import Image
    imgs = [Image.new('RGB', (1240, 1754), 'white') for _ in range(pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, 'PDF', save_all=True, append_images=imgs[1:], resolution=150)
    return buf.getvalue()


@skipUnless(importlib.util.find_spec('pypdfium2') and importlib.util.find_spec('PIL'), 'pypdfium2 · Pillow 가 없어 건너뜀')
class PdfTests(TestCase):
    def pdf(self, pages=1):
        return SimpleUploadedFile('sheet.pdf', make_pdf(pages), content_type='application/pdf')

    def test_page_count_rule(self):
        self.assertEqual(views.check_upload_files([self.pdf(3)]), [])          # 3쪽까지
        self.assertTrue(views.check_upload_files([self.pdf(4)]))               # 4쪽은 안내
        self.assertTrue(views.check_upload_files([self.pdf(2), self.pdf(2)]))  # 합쳐서 4쪽도 안내
        self.assertEqual(views.count_pages([self.pdf(2), png()]), 3)           # 사진 1장 = 1

    def test_broken_pdf(self):
        bad = SimpleUploadedFile('a.pdf', b'%PDF-1.4 junk', content_type='application/pdf')
        self.assertEqual(views.check_upload_files([bad]), [ocr_reader.PDF_BAD_MSG])

    def test_pdf_to_images(self):
        f = self.pdf(2)
        imgs = ocr_reader.pdf_images(f)
        self.assertEqual(len(imgs), 2)
        h, w = imgs[0].shape[:2]
        self.assertLessEqual(max(h, w), ocr_reader.PDF_MAX_SIDE)               # 크기 상한
        self.assertGreater(h, w)                                               # A4 세로 그대로

    @mock.patch.object(views.threading, 'Thread', FakeThread)
    @mock.patch.object(views.ocr_reader, 'available', lambda: True)
    @mock.patch.object(views.ocr_reader, 'read_sheet', fake_read_ok)
    def test_pdf_upload_goes_to_reading(self):
        cache.clear(); FakeThread.made.clear()
        res = self.client.post(reverse('allergy:upload'), {'files': [self.pdf(2)]})
        self.assertEqual(res.status_code, 302)                                 # 이제 PDF 도 읽기 시작
        job = cache.get(views.job_key(res['Location'].rstrip('/').split('/')[-1]))
        self.assertEqual(job['pages'], 2)                                      # 쪽 수로 기다림 안내
