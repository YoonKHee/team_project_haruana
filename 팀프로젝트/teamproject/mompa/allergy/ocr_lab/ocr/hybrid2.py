"""혼합 방식 v2 — 알레르기 결과지 사진 → 항목별 수치 · Class (지금 쓰는 최신 파서)

큰 그림
  사진 → ① 펴기(prep2.flatten_doc) · 똑바로 세우기(prep2.upright · 12/23) → ② EasyOCR로 글자 · 위치 읽기 → ③ 줄 만들기(ocr2.rows_of)
       → ④ 줄마다 '코드 → 그 오른쪽 첫 수치 → 그 오른쪽 Class' 순서로 찾기
       → ⑤ Tesseract로 수치 다시 읽어 비교 · Class 칸 읽기 → ⑥ 이상하면 '확인 필요'
       → ⑦ 막대 그래프 양식이면 Class를 수치로 다시 계산(bar_form)
  ('<' 값은 숫자를 Tesseract 쪽으로 정함 · limit_val · 12/22)

엔진 나눠 쓰기
  - 글자 · 위치: EasyOCR (원본 이미지) — 한글 · 깨진 코드에 강함
  - Class 칸 · 수치 재확인: Tesseract (전처리 이미지) — 숫자 한 글자 읽기에 강함

누가 쓰나
  - Django: allergy/ocr_reader.py 가 parse(img) 를 부름 (B02 사진 업로드 → B03 확인 화면)
  - 노트북: 결과지_OCR_실습_1218.ipynb 가 parse · evaluate · check_photo 로 실습 · 채점

결과 모양 (parse 가 돌려주는 dict)
  {'f1': {'val': '12.3', 'cls': 3, 'check': False, 'why': '', 'num': 12.3, 'read': True}, ...}
  - val: 읽은 수치 글자 ('<0.35' 처럼 '<' 가능) · cls: Class 0~6
  - check: True 면 부모가 B03 에서 꼭 확인 · why: 확인 필요 이유 (';' 로 이음)
  - y · tv: 원인 찾기용 (y = 펴진 사진에서 줄 높이 · tv = Tesseract 가 읽은 수치 글자)
  - num · read · num_ok: bar_form 이 쓰는 값
    (num = 숫자로 바꾼 수치 · read = Class 글자를 실제로 읽었나 · num_ok = Tesseract 도 같은 Class 의 수치로 읽었나)

보안: 결과지는 우리 서버 안에서만 읽음 (외부 AI · 클라우드 OCR 안 씀)
"""
import re, cv2, difflib, numpy as np, pytesseract, csv, json, time, sys
import ocr2, prep2
from ocr2 import norm_code, NAMES, cls_of, split_cols, rows_of
# ocr_easy 를 import 하면 ocr2.read_cls 가 EasyOCR 버전으로 바뀜
# → 그 전에 Tesseract 버전 Class 읽기 함수를 따로 보관 (Class 칸은 Tesseract 가 더 잘 읽음)
TESS_CLS0=ocr2.read_cls
import ocr_easy   # import 하는 순간 EasyOCR 모델을 메모리에 올림 (처음 한 번 수십 초)

# 결과 수치 모양: 12.3 · 0,35 · <0.35 · (0.35 · 〈0.35 · 《0.35  (소수점 아래 1~2자리)
#   '<' 가 '(' '〈' '《' 로 잘못 읽히는 경우도 수치로 받음 → 아래에서 '<' 로 고침
VAL=re.compile(r'^[<\(〈《]?\d{1,3}[.,]\d{1,2}$')
# 소수점이 빠진 수치로 보이는 글자: '66' · '6/' · '22' · '<35' (숫자 · / 로만 2 ~ 4글자) — H2 다시 읽기 후보
LOST_DOT=re.compile(r'^[<\(〈《]?\d[\d/]{1,3}$')
# 수치 뒤에 붙은 높음 표시: 12.3H · 12.3* · 12.3＊ → 앞의 수치만 남김
MARK=re.compile(r'^(.*?\d)\s*[Hh\*＊]+$')


def clean_val(t):
    """수치에 붙은 H · * 표시 떼기 (예: '12.3H' → '12.3') · 수치가 아니면 그대로"""
    m=MARK.match(t); t=m.group(1) if m else t
    return t


def tess_val(P,y,x,w):
    """EasyOCR 가 읽은 수치 자리를 잘라 Tesseract 로 한 번 더 읽기 (두 엔진 비교용)
    P: 전처리 이미지(흑백) · y: 줄 가운데 높이 · x, w: 수치 글자의 왼쪽 위치와 폭"""
    # 줄 가운데에서 위아래 18px · 좌우 조금 넉넉히 자름
    y0=max(0,int(y-18)); c=P[y0:y0+36,max(0,x-6):x+w+8]
    # 가장자리에 흰 여백을 붙이면 Tesseract 가 글자를 더 잘 읽음
    c=cv2.copyMakeBorder(c,10,10,10,10,cv2.BORDER_CONSTANT,value=255)
    # --psm 7: 한 줄로 읽기 · whitelist: 숫자 · 점 · '<' 만 읽게 제한
    t=pytesseract.image_to_string(c,lang='eng',config='--psm 7 -c tessedit_char_whitelist=0123456789.<').strip()
    return t


def tess_cls(P,y,vx):
    """(지금은 안 씀) Tesseract 로 Class 칸 읽기 — parse 는 아래 TESS_CLS 를 바로 부름"""
    ocr2.G=P
    return ocr2.read_cls.__wrapped__(y,vx) if hasattr(ocr2.read_cls,'__wrapped__') else TESS_CLS(y,vx)


# Class 칸 읽기 함수 (Tesseract 버전) — 수치 오른쪽 칸을 잘라 숫자 0~6 하나를 읽음
TESS_CLS=TESS_CLS0


def code_of(t):
    """글자 → 항목 코드 (예: 'f1' · 'd2') · 코드가 아니면 None
    코드 읽기 보강: ([422) · (1419) · 124 처럼 앞의 f 가 깨진 경우 복원"""
    # 1) 보통 경우: ocr2.norm_code 가 o→0 · l→1 같은 흔한 오타까지 고쳐 줌
    c=norm_code(t)
    if c: return c
    raw=t.strip(',;:.')
    # 괄호로 감싸 있었나 (결과지에서 코드는 보통 (f1) 처럼 괄호 안에 있음)
    paren=raw.startswith(('(','[')) or raw.endswith(')')
    core=raw.strip('()[]{}')
    # 2) f 가 1 · l · I · [ · | 로 깨진 경우: '1422' → f422
    #    단, 괄호가 있거나 세 글자 이상일 때만 (그냥 숫자 '12' 를 코드로 착각하지 않게)
    m=re.fullmatch(r'[\[\(]?([1lI\[|])(\d{1,3})\)?',raw)
    if m and 'f'+m.group(2) in ocr2.CODES and (paren or len(core)>=3): return 'f'+m.group(2)
    # 3) f 가 아예 빠진 경우: '(24)' → f24 (괄호 안 숫자만)
    if paren and re.fullmatch(r'\d{1,3}',core) and 'f'+core in ocr2.CODES: return 'f'+core
    return None


# ─────────────────────────────────────────────
# 코드 고쳐 읽기 · 이름으로 확인 (12/22)
# - 왜: 가짜 결과지 7장에서 '못 찾은 줄' 대부분이 코드 글자를 잘못 읽은 것 (tools/eval_all.py --missing)
#       ① 1 을 7 로: d101 → d707 · t100 → t700 · ex102 → ex702 (없는 코드라 줄을 버림)
#       ② ①이 다른 재료로 붙음: t11 → t77 → (t 를 f 로 고치는 규칙 때문에) f77 우유 성분 → 진짜 우유 줄을 덮어씀
#       ③ o 를 0 으로: o214 → 0214 · ④ f 를 { 로: f582 → {582 · g 를 9 로: g5 → (95) → f95 복숭아
# - 어떻게
#   A. code_opts: 글자 하나에서 '있을 수 있는 코드' 후보를 모두 만듦 (7→1 · 0→o · {→f · t→f) · 사전에 있는 것만
#   B. pick_code: 같은 줄 영문 이름(예: Sycamore)과 후보 코드의 재료 이름을 비교해서 가장 잘 맞는 코드
#      후보가 다 안 맞고 이름이 다른 코드와 딱 맞으면 (82% 이상) 그 코드로 바꿈
# - 한계: 같은 줄에 영문 이름이 없으면 B 는 못 함 → 후보 중 첫 번째(읽은 글자 그대로에 가까운 것)
# ─────────────────────────────────────────────
def code_opts(t,loose=False):
    """글자 → 있을 수 있는 코드 후보 목록 (앞일수록 읽은 글자 그대로에 가까움) · 없으면 []
    예) '(t77)' → ['t11', 't17', 'f77', ...] · '0214' → ['o214'] · '{582' → ['f582']
    loose=True (같은 줄에 수치가 있을 때만): 숫자 4자리 맨 앞을 글자로 봄
        8 · 9 → g ('8212' → g212 · '(9275)' → g215) · 7 · + → f ('(7582)' → f582 · '(+441)' → f441)"""
    s=t.strip('()[].,;:_').lower().replace(' ','')
    if s.startswith('{'): s='f'+s[1:]                     # { 는 f 를 잘못 읽은 것
    s=s.strip('{}_')
    if re.fullmatch(r'0\d{2,3}',s): s='o'+s[1:]          # 맨 앞 0 은 o (예: 0214 → o214)
    if loose and re.fullmatch(r'[89]\d{3}',s): s='g'+s[1:]   # 8 · 9 는 g (12/22 · r102 · r104 · r106)
    if loose and re.fullmatch(r'[7+]\d{3}',s): s='f'+s[1:]   # 7 · + 는 f (12/22 · r106)
    opts=[]
    m=re.fullmatch(r'([a-z]{1,2})([0-9olis]{1,3})',s)
    if m:
        head,tail=m.group(1),m.group(2).translate(str.maketrans('olis','0115'))
        # 7 을 1 로 바꾼 모든 경우 (7 이 두 개면 4가지) · 바꾸지 않은 것이 맨 앞
        tails=['']
        for ch in tail: tails=[x+c for x in tails for c in ((ch,'1') if ch=='7' else (ch,))]
        opts+=[head+x for x in tails]
        if head in ('t','l','i'): opts+=['f'+x for x in tails]   # t · l · i 는 f 를 잘못 읽었을 수도
    c=code_of(t)                                           # 원래 규칙 ((207) → f207 · 1422 → f422 등)
    if c: opts.append(c)
    seen=[]
    for o in opts:
        if o in ocr2.CODES and o not in seen: seen.append(o)
    return seen


def _name(c):
    """코드 → 영문 이름 (소문자 · 영숫자만) 예) 't11' → 'sycamorepollen'"""
    return re.sub(r'[^a-z0-9]','',ocr2.CODES[c]['name_en'].lower())


def pick_code(opts,latin):
    """후보 코드 중 같은 줄 영문 이름(latin)과 가장 잘 맞는 코드 → (코드, 이름으로 확인했나)
    이름이 없거나 안 맞으면 (첫 후보, False)"""
    if len(latin)<3: return (opts[0] if opts else None), False
    sim=lambda c: difflib.SequenceMatcher(None,latin,_name(c)).ratio()
    best=max(opts,key=sim) if opts else None
    if best and sim(best)>=0.6 and (best==opts[0] or sim(best)>=sim(opts[0])+0.2): return best, True
    # 후보가 이름과 안 맞음 → 이름만으로 82% 이상 맞는 코드가 있으면 그것 (예: '(95)' + Ryegrass → g5)
    m=difflib.get_close_matches(latin,NAMES.keys(),1,0.82)
    if m and (not opts or sim(opts[0])<0.5): return NAMES[m[0]], True
    return (opts[0] if opts else None), False


def pen_mask(img):
    """파란 볼펜 자국 위치 (흰색 255 = 펜) — easy_inpaint 에서 씀"""
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV); H,S,V=hsv[...,0],hsv[...,1],hsv[...,2]
    # 색상(H) 95~135 = 파란색 · 채도(S) · 밝기(V) 가 어느 정도 있는 픽셀만
    blue=(H>95)&(H<135)&(S>60)&(V>40)
    # 3x3 으로 살짝 넓혀 펜 가장자리까지 덮음
    return cv2.dilate(blue.astype(np.uint8)*255,np.ones((3,3),np.uint8))


# ── EasyOCR 에 넣을 이미지 고르기 (실험용 3가지 · 지금은 easy_raw 를 씀) ──
def easy_raw(img,g):
    """흑백 원본 그대로 (실험 결과 가장 좋았음)"""
    return g
def easy_flat(img,g):
    """그림자 평탄화 + 워터마크 · 펜 색 지우기 (표 선은 남김)"""
    return prep2.normalize(prep2.drop_color(img))
def easy_inpaint(img,g):
    """펜 자국은 흰색 대신 주변 색으로 메우고(inpaint), 그림자 평탄화"""
    m=pen_mask(img)
    im=cv2.inpaint(img,m,3,cv2.INPAINT_TELEA) if m.any() else img
    return prep2.normalize(prep2.drop_color(im))
EASY_INPUT=easy_raw   # 바꿔 보려면 easy_flat · easy_inpaint 로


def parse(img):
    """결과지 사진(BGR 이미지) → {코드: {val, cls, check, why, num, read}}"""
    img=prep2.flatten_doc(img)   # 비스듬히 찍은 사진 펴기
    img=prep2.upright(img)       # 옆으로 누운 · 거꾸로 · 조금 기운 결과지 똑바로 세우기 (12/23 · 똑바르면 그대로)
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); H,W=g.shape
    # Tesseract 용 전처리 이미지: 워터마크 · 펜 지우기 → 그림자 평탄화 → 표 선 지우기
    P=prep2.drop_lines(prep2.normalize(prep2.drop_color(img)))   # 펴기 없이: EasyOCR 좌표와 맞추기
    # EasyOCR 로 글자 읽기 → [{x, y, w, t}] (x: 왼쪽 · y: 가운데 높이 · w: 폭 · t: 글자)
    ws=ocr_easy.easy_words(EASY_INPUT(img,g))
    for w in ws: w['t']=clean_val(w['t'])   # 수치 뒤 H · * 떼기
    # 2단 결과지면 가운데 빈 세로 띠 위치(cut)로 왼쪽 · 오른쪽을 나눠서 따로 읽음
    cut=split_cols(ws,W,H)
    groups=[ws] if cut is None else [[w for w in ws if w['x']+w['w']/2<cut],[w for w in ws if w['x']+w['w']/2>=cut]]
    out={}
    for gi,gw in enumerate(groups):
        gx=cut-2 if cut is not None and gi==0 else None   # 12/28: 왼쪽 단은 나누는 선까지만 Class 칸을 읽음
        # 높이가 비슷한 글자끼리 한 줄로 묶음 (줄 안은 왼쪽 → 오른쪽 순서)
        for r in (seg for row in rows_of(gw) for seg in split_items(join_pieces(row))):   # F1 (12/28): 끊긴 수치 조각 잇기 · B (12/28): 한 줄에 항목이 여럿(가로표)이면 나눠서
            toks=r['w']; code=None; cx=None; code_unsure=False; by_ko=False   # cx: 코드 글자의 오른쪽 끝 x
            # 이 줄에서 처음 나오는 수치의 x (코드는 이 수치보다 왼쪽에 있어야 함)
            v_first=next((t['x'] for t in toks if VAL.match(t['t'])),None)
            # 코드 후보: (오른쪽 끝 x, 후보 코드 목록, 글자) · 12/22: code_opts 로 잘못 읽은 코드도 후보로
            loose=v_first is not None   # 수치가 있는 줄에서만 숫자 4자리를 코드로 봄 (제목 줄 숫자를 코드로 착각하지 않게)
            cands=[(t['x']+t['w'],code_opts(t['t'],loose),t) for t in toks]
            cands=[c for c in cands if c[1]]
            # 수치보다 왼쪽에 있는 후보만 (없으면 전체 후보 그대로)
            if v_first is not None: cands=[c for c in cands if c[0]<=v_first+2] or cands
            if cands:
                cx,opts,ct=max(cands,key=lambda c:c[0])   # 수치 바로 왼쪽에 가장 가까운 코드 (m6 · 10 같은 이름 조각 무시)
                # 같은 줄 영문 이름 (코드 글자 · 수치 · 수치 오른쪽은 뺌) → 후보 중 이름이 맞는 코드 (B)
                nt=[t for t in toks if t is not ct and re.search('[A-Za-z]',t['t']) and not code_opts(t['t'])
                    and (v_first is None or t['x']<v_first) and not VAL.match(t['t'])]
                code,by_name=pick_code(opts,re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in nt).lower()))
                # 읽은 글자가 사전에 없어서 고쳐 읽었는데 이름으로 확인 못 함 → 확인 필요 (아래 why)
                #   (원래 규칙 (207) → f207 처럼 code_of 가 바로 찾는 것은 고쳐 읽은 것으로 안 봄)
                exact=ct['t'].strip('()[].,;:').lower() in ocr2.CODES or code_of(ct['t'])==code
                code_unsure=not exact and not by_name
            if not code:  # 영문 이름으로 찾기: 수치 왼쪽 글자만 사용 (H · 단위 제외)
                lt=[t for t in toks if re.search('[A-Za-z]',t['t']) and (v_first is None or t['x']<v_first) and not VAL.match(t['t'])]
                # 영문 이름을 붙여 소문자 · 영숫자만 남김 (예: 'Egg white' → 'eggwhite')
                latin=re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in lt).lower())
                # 항목사전 이름 중 82% 이상 비슷한 것 하나 (3글자 미만은 너무 짧아서 안 찾음)
                m=difflib.get_close_matches(latin,NAMES.keys(),1,0.82) if len(latin)>=3 else []
                if m: code=NAMES[m[0]]; cx=max(t['x']+t['w'] for t in lt)
            if not code and v_first is not None:   # C (12/28): 한글 이름으로 찾기 · 수치 왼쪽 한글만 · 항상 확인 필요
                kt=[t for t in toks if re.search('[가-힣]',t['t']) and t['x']<v_first]
                # 수치에 가까운 낱말부터 하나씩 붙여 봄 ('구분' 칸 글자 '곰팡이류 페니실리움' 에서 '페니실리움' 만 맞게)
                for k in range(1,len(kt)+1):
                    code=ko_code(''.join(t['t'] for t in kt[-k:]))
                    if code: cx=max(t['x']+t['w'] for t in kt); by_ko=True; break
            if not code: continue   # 코드도 이름도 없는 줄 = 제목 · 설명 줄 → 건너뜀
            # 코드 오른쪽에 있는 수치들 (2px 여유)
            vals=[t for t in toks if t['x']>=cx-2 and VAL.match(t['t'])]
            refill=False
            if not vals:
                # 12/23 H2: EasyOCR 이 소수점을 놓친 수치('66' · '6/' · '22') → 그 칸을 Tesseract 로 다시 읽어 수치 모양이면 채움
                #   추측으로 소수점을 넣지 않음 · 한 엔진만 읽은 값이라 항상 '확인 필요' (부모가 결과지와 비교)
                near=[t for t in toks if t['x']>=cx-2 and LOST_DOT.match(t['t'])]
                if near:
                    t0=min(near,key=lambda t:t['x'])
                    # EasyOCR 상자가 '66' 만 잡아 앞의 '0.' 이 잘림 → 왼쪽으로 40px 넓혀 읽음 (넓히지 않으면 '0' 을 '1' 로 읽었음)
                    lx=max(cx+2,t0['x']-40)
                    tv0=re.sub(r'^[\(〈《]','<',tess_val(P,r['y'],lx,t0['x']+t0['w']-lx))
                    if VAL.match(tv0): vals=[dict(t0,t=tv0)]; refill=True
                    else:
                        # F2 (12/28): Tesseract 도 못 읽음 → 그 칸만 3배 확대(+ 굵게)해서 EasyOCR 로 한 번 더 (고정폭 글꼴의 점 있는 0 · a3)
                        ev=easy_reread(g,r['y'],max(cx+2,t0['x']-60),t0['x']+t0['w']+6)
                        # 다시 읽은 값이 원래 조각 숫자로 끝날 때만 ('28' → '0.28') · '<' 조각인데 '<' 가 없으면 버림 (reviewer 12/28)
                        dig=lambda x: re.sub(r'\D','',x)
                        if ev and dig(ev).endswith(dig(t0['t'])) and (not t0['t'].startswith('<') or ev.startswith('<')):
                            vals=[dict(t0,t=ev)]; refill='확대해 다시 읽어 채움'
            if not vals: out.setdefault(code,dict(val=None,cls=None,check=True,why='수치 없음')); continue
            # 첫 수치를 결과로 · 쉼표를 점으로 · '(' '〈' '《' 로 읽힌 '<' 를 되돌림
            v=vals[0]; val=re.sub(r'^[\(〈《]','<',v['t'].replace(',','.'))
            vx=v['x']+v['w']   # 수치의 오른쪽 끝 x (Class 칸은 이 오른쪽)
            why=[]   # 확인 필요 이유 모으기
            if code_unsure: why.append('코드 확실하지 않음')   # 12/22 · 고쳐 읽은 코드 후보가 여럿
            if by_ko: why.append('코드를 한글 이름으로 찾음')   # 12/28 C · 코드 글자를 못 읽음 → 부모가 결과지와 비교
            if refill: why.append(refill if isinstance(refill,str) else '소수점을 다시 읽어 채움')
            elif v.get('joined'): why.append('끊긴 수치 조각을 이어 붙임')   # F1 (12/28) · H2 · F1 · F2 이유는 아래 F 규칙으로도 지워지지 않게 n_why 앞에 둠
            # 1) 수치 재확인 (Tesseract)
            tv=tess_val(P,r['y'],v['x'],v['w'])
            num_ok=False   # Tesseract 도 같은 Class 의 수치로 읽었나 (= 수치 재확인 통과 · bar_form 이 씀)
            n_why=len(why)  # 아래 1) 에서 붙는 Tesseract 이유의 자리 (F 에서 뺄 수 있게 · 12/22)
            # Tesseract 의 흔한 잘못 읽기를 먼저 되돌림 (fix_tv 설명 참고 · 12/22 E2 · E3)
            tv=fix_tv(val,tv)
            # '<' 값이면 숫자는 Tesseract 를 믿음 (limit_val 설명 참고 · 12/22) → 고쳐지면 아래 비교도 통과
            val=limit_val(val,tv)
            try:
                tnum=0.0 if tv.startswith('<') else float(tv)
                # Class 가 달라지면 확인 필요
                if cls_of(tnum)!=cls_of(0.0 if val.startswith('<') else float(val)): why.append(f'두 엔진 Class 다름({tv})')
                # Class 가 같아도 글자가 다르면 확인 필요 (12/21 · '<0.15' 를 '<0.75' 로 읽어도 둘 다 Class 0 이라 놓치던 것)
                elif not same_text(val,tv): why.append(f'두 엔진 수치 다름({tv})')
                else: num_ok=True
            except ValueError:
                # Tesseract 가 못 읽음 → 비교를 못 했으니 확인 필요 (12/21 · 전에는 그냥 통과)
                why.append('두 엔진 수치 다름(못 읽음)')
            # 2) Class: 같은 줄 EasyOCR 글자 → Tesseract 전처리 칸
            nxt=[t for t in toks if t['x']>vx and re.fullmatch(r'[0-6]',t['t'])]
            # 12/28: 수치 오른쪽에 없으면 코드 바로 다음 글자가 0~6 한 글자이고 수치보다 왼쪽이면 그것 (Code | Class | Result 양식 · d3)
            #   코드와 그 글자 사이에 다른 글자가 있으면 안 씀 ('f1 Der p 2 0.35' 의 2 는 이름 조각)
            if not nxt:
                after=[t for t in toks if t['x']>=cx-2 and t['x']+t['w']<=v['x'] and t['x']+t['w']>cx]
                if after and re.fullmatch(r'[0-6]',min(after,key=lambda t:t['x'])['t']): nxt=[min(after,key=lambda t:t['x'])]
            xs=[x for x in (gx,r.get('xmax')) if x is not None]
            ocr2.XMAX=min(xs) if xs else None   # Class 칸 오른쪽 끝 (옆 단 · 다음 항목 글자를 안 읽게)
            # 같은 줄에 0~6 한 글자가 있으면 그것 · 없으면 Tesseract 로 칸을 잘라 읽음 (못 읽으면 None)
            ocr2.G=P; cl=int(nxt[0]['t']) if nxt else TESS_CLS(r['y'],vx)
            # 수치를 숫자로 바꿈 ('<0.35'처럼 '<'로 시작하면 0으로 봄 → Class 0)
            num=0.0 if val.startswith('<') else float(val)
            # read: 이 줄에서 Class 글자(0~6)를 실제로 읽었는지
            #   True = 같은 줄 글자나 Tesseract Class 칸에서 숫자를 읽음 · False = 못 읽어 아래에서 계산
            #   → bar_form 이 이 값을 세서 막대 그래프 양식인지 알아봄
            read=cl is not None
            # 12/22 F: '<' 값은 2대 1 로 따름 — EasyOCR 이 '<0.35' 처럼 '<' 로 읽었고 결과지 Class 칸도 실제로 0 으로 읽었으면
            #   Tesseract 혼자 다른 건(흔히 '<' 를 4 · 7 · 9 로 읽음) 확인 필요로 안 봄
            #   (r105: 확인 필요 8줄 중 6줄이 이 경우 · 모두 맞게 읽은 줄이었음)
            #   음성(Class 0)일 때만 · Class 를 실제로 읽었을 때만 → 양성을 놓칠 위험은 EasyOCR 과 Class 칸이 둘 다 틀려야 생김
            # 단, Class 를 같은 줄 EasyOCR 글자(nxt)에서 읽었으면 EasyOCR 혼자 두 표라 안 씀 → Tesseract Class 칸에서 읽었을 때만 (reviewer 12/22)
            if not nxt and lt_vote(val,cl) and len(why)>n_why:
                del why[n_why:]
            # Class를 못 읽었으면 수치 구간으로 계산하고 '확인 필요' 이유를 남김
            #   12/22 E1: 두 엔진이 수치를 똑같이 읽었으면(num_ok) 계산한 Class 도 믿을 만함 → 이유를 남기지 않음
            #   (r106 처럼 Class 칸이 흐린 결과지: 이 이유 40줄 중 38줄이 이미 맞았음 · 부모가 절반 넘는 줄을 다시 보던 것)
            if cl is None:
                cl=cls_of(num)
                if not num_ok: why.append('Class 못 읽어 수치로 계산')
            # 읽은 Class 와 수치로 계산한 Class 가 다르면 확인 필요 (둘 중 하나를 잘못 읽었을 수 있음)
            elif cls_of(num)!=cl: why.append('수치와 Class 안 맞음')
            # C. 같은 코드가 이미 다른 줄에서 나왔으면 덮어쓰지 않음 (12/22)
            #    → 먼저 나온 줄을 남기고 '확인 필요' (어느 줄이 맞는지 모르니 부모가 결과지와 비교)
            #    단, 먼저 나온 줄이 고쳐 읽은 코드(코드 확실하지 않음)이고 이 줄은 확실하면 이 줄로 바꿈 (reviewer 12/22)
            if code in out and out[code].get('val') is not None:
                o=out[code]
                if ('코드 확실하지 않음' in o['why'] or '코드를 한글 이름으로 찾음' in o['why']) and not code_unsure and not by_ko:   # 12/28: 한글 이름으로 찾은 줄보다 코드를 확실히 읽은 줄
                    why.append('같은 코드 두 줄')      # 이 줄을 쓰되 확인 필요는 남김 (아래에서 out[code] 를 새로 씀)
                else:
                    o['check']=True
                    if '같은 코드 두 줄' not in o['why']: o['why']=';'.join(w for w in (o['why'],'같은 코드 두 줄') if w)
                    continue
            # y · tv: 원인 찾기용 (노트북 11번) — y = 펴진 사진에서 이 줄 높이 · tv = Tesseract 가 읽은 수치 글자
            out[code]=dict(val=val,cls=cl,check=bool(why),why=';'.join(why),num=num,read=read,num_ok=num_ok,
                           y=round(r['y']),tv=tv)
    ocr2.XMAX=None   # 다음 사진 · 다른 함수가 Class 칸을 읽을 때 한계가 남지 않게
    # 다 읽은 뒤 한 번 더: 막대 그래프 양식이면 Class 를 수치로 다시 채움
    bar_form(out)
    odd_limit(out)   # A (12/28): 이 장의 '<' 하한과 다른 '<' 값은 확인 필요
    return out


# ─────────────────────────────────────────────
# Tesseract 수치 되돌리기 (12/22 · fix_tv)
# - 왜: '확인 필요' 이유를 세어 보니 (why_count) 엔진이 틀린 게 아니라 비교가 너무 깐깐한 줄이 많았음
#       E2. Tesseract 가 '<' 를 4 · ( 로 읽음: '<0.10' → '40.10' (r101 15줄 · 모두 EasyOCR 값이 맞음)
#       E3. Tesseract 가 끝에 숫자 하나를 더 붙임: '0.39' → '0.391' (r103 6줄 · 모두 EasyOCR 값이 맞음)
# - 어떻게: EasyOCR 값을 기준으로, 위 두 모양일 때만 Tesseract 글자를 EasyOCR 모양으로 되돌린 뒤 비교
# - 한계: 정말 40.10 인 수치는 EasyOCR 이 '<' 로 읽지 않으니 안 바뀜 (EasyOCR 이 '<' 일 때만)
#         끝자리 하나만 다른 경우는 Class 가 거의 안 바뀜 (0.39 · 0.391 둘 다 Class 1)
# ─────────────────────────────────────────────
def fix_tv(val,tv):
    """EasyOCR 값(val) 기준으로 Tesseract 글자(tv)의 흔한 잘못 읽기를 되돌림
    예) ('<0.10', '40.10') → '<0.10' · ('0.39', '0.391') → '0.39' · ('0.3', '0.31') → '0.31' (그대로)"""
    if not tv: return tv
    # E2: EasyOCR 이 '<' 인데 Tesseract 가 4 · ( · [ 로 시작하는 '0.nn' → '<0.nn'
    m=re.fullmatch(r'[4(\[{](0\.\d+)',tv)
    if val.startswith('<') and m: return '<'+m.group(1)
    # E3: Tesseract 가 EasyOCR 값 뒤에 숫자 하나만 더 붙임 (소수점 둘째 자리까지 읽은 값만)
    if re.fullmatch(r'<?\d+\.\d{2}',val) and re.fullmatch(r'<?\d+\.\d{3}',tv) and tv.lstrip('<')[:-1]==val.lstrip('<'):
        return val
    return tv


def lt_vote(val,cl):
    """12/22 F: '<' 값 + 결과지 Class 칸을 실제로 0 으로 읽음 → Tesseract 혼자 달라도 확인 필요 아님 (2대 1)
    cl 은 결과지에서 읽은 Class (못 읽었으면 None → 이 규칙 안 씀)"""
    return val.startswith('<') and cl==0


def same_text(a,b):
    """두 엔진이 읽은 수치 글자가 같은 값인가 ('<' 까지 비교 · '0.10' = '0.1')
    a = EasyOCR · b = Tesseract · Tesseract 는 '<' 를 자주 빼먹어서 a 가 '<' 면 b 의 '<' 는 없어도 같다고 봄 (12/22)"""
    if a.startswith('<') and not b.startswith('<'): b='<'+b
    if a.startswith('<')!=b.startswith('<'): return False
    try: return float(a.lstrip('<'))==float(b.lstrip('<'))
    except ValueError: return False


# ─────────────────────────────────────────────
# '<' 값 고치기 (12/22 · limit_val)
# - 왜: EasyOCR 가 '<0.15' 의 1 을 7 로 읽음 ('<0.75') → 둘 다 Class 0 이라 '확인 필요' 없이 틀림
#       (노트북 11번: mast_003 · r106 의 silent 23줄이 모두 이 경우)
# - 시험해 본 결과 (가짜 결과지 7장 · ocr_lab/tools/diff_rows.py)
#       EasyOCR: '<' 기호는 다 맞게 읽음 · 숫자는 자주 틀림 (r106: 틀린 <0.75 가 16줄로 맞은 <0.15 8줄보다 많음)
#       Tesseract: 숫자는 다 맞게 읽음 · '<' 를 빼먹을 때가 있음 (r101: '<0.10' → '0.10')
# - 어떻게: 둘의 잘하는 쪽을 합침 → '<' 는 EasyOCR · 숫자는 Tesseract
#       조건: EasyOCR 이 '<' 로 읽었고 · Tesseract 숫자가 'n.nn' 모양이고 · 0.35 미만(Class 0 구간)일 때만
# - 버린 방법: 같은 결과지 다수 값으로 고치기(12/21 fix_limit)
#       → EasyOCR 이 너무 자주 틀려서 다수 값 자체가 틀림 · 한 줄도 못 고침
# - 한계: Tesseract 가 '<' 값의 숫자를 틀리면 확인 없이 들어감 (그래도 Class 0 이라 양성/음성은 안 바뀜)
# ─────────────────────────────────────────────
def limit_val(val,tv):
    """'<' 값 → '<' + Tesseract 숫자 (조건이 안 맞으면 EasyOCR 값 그대로)
    예) ('<0.75', '<0.15') → '<0.15' · ('<0.10', '0.10') → '<0.10' · ('<0.15', '<5') → '<0.15' (0.35 이상이라 안 바꿈)"""
    if not val.startswith('<'): return val
    m=re.fullmatch(r'<?(\d+\.\d+)',tv or '')
    if not m or float(m.group(1))>=0.35: return val
    return '<'+m.group(1)


# ─────────────────────────────────────────────
# 막대 그래프 양식 처리 (12/21 추가)
# - 왜: 어떤 결과지는 Class 숫자 대신 막대 그래프를 그림
#       → Class 칸을 못 읽어 줄마다 '확인 필요'가 붙음 (가짜 결과지 r101: Class 17/76)
# - 어떻게: Class 는 수치(kU/L) 구간으로 정해짐 (cls_of · items.CLASS)
#       0: <0.35 · 1: ~0.7 · 2: ~3.5 · 3: ~17.5 · 4: ~50 · 5: ~100 · 6: ≥100
#       → 막대를 읽지 않고 수치로 계산하면 됨
# - 막대 양식 알아보기: '읽은 Class 가 수치와 안 맞는 줄'이 절반을 넘으면 막대 양식으로 봄
#       가는 막대를 숫자 '1'로 읽는 일이 많음 → r101: 74줄 모두 Class 를 '읽었는데' 57줄이 수치와 안 맞음
#       Class 를 못 읽은 줄은 세지 않음 (r106 처럼 Class 칸이 흐린 사진은 막대 양식이 아님
#       → 그 줄들은 원래대로 수치로 계산 + '확인 필요' = 안전한 쪽)
#       (Class 를 잘 읽는 보통 양식 r102 ~ r105 는 안 맞는 줄이 적어서 아무것도 안 바뀜)
# - 안전장치: Class 칸은 수치를 잘못 읽었을 때 잡아 주는 두 번째 확인이기도 함
#       → 그래서 Tesseract 도 같은 Class 의 수치로 읽은 줄(num_ok)만 '확인 필요'를 지움
#       → 수치 재확인을 못 한 줄 · 두 엔진이 다른 줄은 '확인 필요' 그대로 → 부모가 B03 에서 확인
#       (Class 칸은 수치를 잘못 읽었을 때 잡아 주는 장치라서, 확인 없이 지우면 위험)
# - 한계: 두 엔진이 같은 수치를 똑같이 잘못 읽으면 Class 도 같이 틀림 (확인 필요 없이)
#       → 노트북 10번 칸에서 silent(확인 없이 틀린 수)가 0 인지 꼭 확인
#       → 막대 양식인데 안 잡히면 아래 print 주석을 풀어 숫자 확인
# - 주의: Class 구간이 다른 검사 양식이 나오면 이 함수를 그 양식에 쓰면 안 됨
# ─────────────────────────────────────────────
# bar_form 이 지우는 '확인 필요' 이유 (Class 칸을 읽는 문제라서 막대 양식에서는 의미 없음)
CLASS_WHY=('Class 못 읽어 수치로 계산','수치와 Class 안 맞음')


# ─────────────────────────────────────────────
# 12/28 가짜 결과지 새 양식(gen_forms 10장) 채점 뒤 추가 — why_sheet.py 진단 결과
#   A. odd_limit: '<0.35' 를 두 엔진이 모두 '<0.3' · '<0.05' 로 읽음 (silent 4줄) → 한 장 안의 '<' 하한은 거의 하나
#      → 가장 많은 '<' 값과 다른 '<' 값은 확인 필요 (하한이 두 가지인 결과지면 확인 필요가 조금 늚)
#   B. split_items: 가로표는 한 줄에 '코드 이름 수치' 가 2 ~ 3 개 (b1 21줄) → 수치 다음 새 글자부터 다음 항목
#   C. ko_code: 코드 글자를 못 읽거나 잘못 읽은 줄(g2 → 92 · e81 → e8 · 코드 칸 비어 읽힘)을 한글 이름으로 찾음
#      항목사전 한글 이름과 80% 이상 비슷하고(3글자 이하는 똑같고) 하나뿐일 때만 · 항상 '확인 필요' (이름이 같은 성분 코드가 여럿이면 안 찾음)
# ─────────────────────────────────────────────
def split_items(row):
    """한 줄(row) → 항목별 줄 목록 · 수치가 2개 이상일 때만 나눔 (예: 'd1 진드기 175.90 d205 집먼지진드기 성분 10.74')
    수치 다음에 오는 Class 숫자(0 ~ 6) · H · * 는 앞 항목에 붙이고, 그다음 글자부터 새 항목"""
    toks=row['w']
    if sum(1 for t in toks if VAL.match(t['t']))<2: return [row]
    segs=[[]]; seen_val=False
    for t in toks:
        if seen_val and not VAL.match(t['t']) and not re.fullmatch(r'[0-6Hh*]',t['t']):
            segs.append([]); seen_val=False
        segs[-1].append(t)
        if VAL.match(t['t']): seen_val=True
    # 새 조각에 항목다운 글자(코드 후보 · 한글 이름 · 사전에 있는 영문 이름)가 없으면 앞 조각에 다시 붙임
    #   ('f1 Egg 12.3 kU/L 3 <0.35' 의 'kU/L 3 <0.35' · 'Class 3' · 참고치 칸 · reviewer 12/28)
    def item_like(seg):
        for t in seg:
            if code_opts(t['t'],True) or (re.search('[가-힣]',t['t']) and re.sub(r'[^가-힣]','',t['t']) not in _KO_STOP):
                return True
        latin=re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in seg if re.search('[A-Za-z]',t['t']) and not VAL.match(t['t'])).lower())
        return len(latin)>=3 and bool(difflib.get_close_matches(latin,NAMES.keys(),1,0.82))
    out=[segs[0]]
    for sg in segs[1:]:
        if item_like(sg): out.append(sg)
        else: out[-1]=out[-1]+sg
    out=[s for s in out if s]
    # xmax: 다음 항목이 시작하는 x (Class 칸을 그 앞까지만 읽게 · 12/28)
    return [dict(row,w=s,xmax=(out[i+1][0]['x']-2 if i+1<len(out) else row.get('xmax'))) for i,s in enumerate(out)]


_KO={}
for _i in ocr2.ITEMS:
    if _i['code'] and _i.get('name_ko'): _KO.setdefault(re.sub(r'[^가-힣]','',_i['name_ko']),[]).append(_i['code'])


# ─────────────────────────────────────────────
# 12/28 F1 · F2 — 가짜 결과지 a3(고정폭 글꼴 · 0 가운데 점): EasyOCR 가 '<0.10' 을 '<0' + '10' 으로 끊고
#   '0.28' 은 '28' 만 읽음 (33줄 중 11줄 수치 없음) · 추측으로 소수점을 넣지 않음 → 다시 읽거나 이어 붙인 값은 항상 확인 필요
#   못 읽으면 지금처럼 '수치 없음' → 부모가 B03 에서 직접 입력
# ─────────────────────────────────────────────
PIECE_A=re.compile(r'^[<\(〈《]?\d{1,3}$')   # 앞 조각: '<0' · '142'
PIECE_B=re.compile(r'^\d{2}$')               # 뒤 조각: '10' · '16' (두 자리만 · 한 자리면 Class 숫자 '66 1' → '66.1' 처럼 잘못 이음 · reviewer 12/28)


def join_pieces(row):
    """F1: 같은 줄에서 바짝 붙은 숫자 조각 둘('<0' '10' · '142' '16')을 '<0.10' · '142.16' 으로 이음
    붙음 = 두 조각 사이가 앞 조각 글자 폭 1.5개 이하 · 이어서 수치 모양일 때만 · 이은 낱말엔 joined=True"""
    toks=row['w']; out=[]; i=0
    while i<len(toks):
        a=toks[i]
        if i+1<len(toks):
            b=toks[i+1]; cw=a['w']/max(len(a['t']),1)
            if (PIECE_A.match(a['t']) and PIECE_B.match(b['t']) and not code_opts(a['t'],True)
                    and b['x']-(a['x']+a['w'])<=1.5*cw and VAL.match(a['t']+'.'+b['t'])):
                out.append(dict(a,t=a['t']+'.'+b['t'],w=b['x']+b['w']-a['x'],joined=True)); i+=2; continue
        out.append(a); i+=1
    return row if len(out)==len(toks) else dict(row,w=out)


def easy_reread(g,y,x0,x1):
    """F2: 수치 칸만 잘라 3배 확대해서 EasyOCR 로 다시 읽기 (그대로 · 굵게 두 번) → 수치 모양 글자 또는 None"""
    H,W=g.shape[:2]; x0=max(0,int(x0)); x1=min(W,int(x1)); y0=max(0,int(y-20)); y1=min(H,int(y+20))
    if x1-x0<8 or y1-y0<8: return None
    c=cv2.resize(g[y0:y1,x0:x1],None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC)
    c=cv2.copyMakeBorder(c,20,20,20,20,cv2.BORDER_CONSTANT,value=255)
    for im in (c,cv2.erode(c,np.ones((3,3),np.uint8))):   # 굵게: 어두운 글자 획을 넓힘
        try:
            res=ocr_easy.R.readtext(im,detail=0,paragraph=False,allowlist='0123456789.,<')
        except Exception:
            return None
        if len(res)!=1: continue   # 여러 덩어리면 이어 붙이지 않음 ('0.2' + Class '3' → '0.23' 이 되지 않게)
        t=re.sub(r'\s','',res[0]).replace(',','.')
        if VAL.match(t): return t
    return None


_KO_STOP={'참고치','참고','결과','항목','항원명','구분','코드','단위','검사명','검사항목','판정','양성','음성'}   # 머리 · 설명 낱말


def ko_code(text):
    """한글 이름 → 코드 · 사전 이름(한글만)과 80% 이상 비슷하고 코드가 하나뿐일 때만 (3글자 이하는 똑같을 때만) · 아니면 None
    예) '폐니실리움' → m1 (페니실리움) · '자작나무성분' → None (t215 · t216 둘) · '페니실린' → None (G · V 둘)"""
    k=re.sub(r'[^가-힣]','',text)
    if not k or k in _KO_STOP: return None
    if len(k)<=3:   # 짧은 이름은 똑같을 때만 ('참고치' 가 '참치' 와 80% 비슷했음 · reviewer 12/28)
        codes=_KO.get(k,[])
        return codes[0] if len(codes)==1 else None
    m=difflib.get_close_matches(k,_KO.keys(),2,0.8)
    if not m: return None
    if len(m)==2 and difflib.SequenceMatcher(None,k,m[0]).ratio()-difflib.SequenceMatcher(None,k,m[1]).ratio()<0.1:
        return None   # 비슷한 이름이 둘 (예: 우유 · 우유성분) → 안 찾음
    codes=_KO[m[0]]
    return codes[0] if len(codes)==1 else None


def odd_limit(out):
    """A: 가장 많은 '<' 값(3줄 이상)과 다른 '<' 값 → 확인 필요"""
    from collections import Counter
    lim=Counter(v['val'] for v in out.values() if v.get('val') and v['val'].startswith('<'))
    if not lim: return
    top,n=lim.most_common(1)[0]
    if n<3: return
    for v in out.values():
        if v.get('val') and v['val'].startswith('<') and v['val']!=top:
            v['check']=True
            v['why']=';'.join(w for w in (v['why'],f'하한이 다른 줄과 다름({top})') if w)


def bar_form(out):
    """막대 그래프 양식이면 Class 를 수치로 다시 채움 → 막대 양식이었으면 True"""
    # 수치를 읽은 줄만 셈 ('수치 없음' 줄은 val 이 None 이라 뺌)
    rows=[o for o in out.values() if o['val'] is not None]
    # 읽은 Class 가 수치와 안 맞는 줄 수 (막대를 숫자로 잘못 읽은 흔적)
    bad=sum(o['read'] and '수치와 Class 안 맞음' in o['why'] for o in rows)
    # print('수치와 안 맞는 줄', bad, '/ 전체', len(rows))   # 시험할 때만 풀기
    # 절반 이하면 보통 양식 → 아무것도 안 바꿈
    if not rows or bad <= len(rows)/2: return False
    for o in rows:
        o['cls']=cls_of(o['num'])   # Class 를 수치 구간으로 다시 계산 (막대 · 잘못 읽은 '1' 대신)
        if not o['num_ok']: continue   # 수치 재확인을 못 한 줄은 '확인 필요' 그대로 둠
        # Class 때문에 붙은 이유만 지우고, 나머지(예: '두 엔진 Class 다름')는 남김
        why=[w for w in o['why'].split(';') if w and w not in CLASS_WHY]
        o['why']=';'.join(why)
        o['check']=bool(why)        # 남은 이유가 없으면 확인 필요도 끔
    return True


# 채점할 때 나온 '확인 필요' 이유를 모아 두는 목록 (노트북에서 이유별 개수 세기용)
WHY=[]


def evaluate(img,gt):
    """한 장 채점: parse 결과를 정답 CSV(gt)와 비교 → 숫자 모음 dict
    gt: [{'code', 'value', 'cls', 'allergen_id'}, ...]  (samples/*_정답.csv)
    돌려주는 값
      n: 정답 항목 수 · found: 수치를 찾은 항목 · val: 수치 맞음 · cls: Class 맞음
      check: '확인 필요'로 표시한 항목 · silent: 확인 필요 없이 틀린 항목 (가장 위험 → 0 이어야 함)
      pos_true: 정답 양성 재료 · pos_sure: 확인 없이 양성으로 찾은 재료
      pos_check: 확인 필요로만 찾은 양성 재료 · pos_ok: 양성 재료를 모두 찾았나"""
    r=parse(img); n=len(gt); s=dict(n=n,found=0,val=0,cls=0,check=0,silent=0)
    # 정답의 양성 재료 (Class 0 이 아닌 항목의 재료 id)
    pt={g['allergen_id'] for g in gt if g['allergen_id'] and str(g['cls'])!='0'}; pp=set(); pp_chk=set()
    for g in gt:
        p=r.get(g['code'])
        if not p or p['val'] is None: continue
        s['found']+=1; vok=p['val']==g['value']; cok=str(p['cls'])==str(g['cls'])
        s['val']+=vok; s['cls']+=cok
        if p['check']: s['check']+=1
        elif not(vok and cok): s['silent']+=1
        if p['cls'] and g['allergen_id']: (pp_chk if p['check'] else pp).add(g['allergen_id'])
        WHY.extend(x.split('(')[0] for x in p['why'].split(';') if x)
    s['pos_true']=sorted(pt); s['pos_sure']=sorted(pp); s['pos_check']=sorted(pp_chk-pp); s['pos_ok']=(pp|pp_chk)>=pt
    return s


def sharpness(img):
    """선명도 점수 (가로 1000px로 맞춘 뒤 라플라시안 분산). 낮을수록 흐림
    라플라시안 = 글자 가장자리처럼 밝기가 확 바뀌는 곳을 찾는 필터 → 흐리면 그런 곳이 적어 점수가 낮음"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); g=cv2.resize(g,(1000,int(g.shape[0]*1000/g.shape[1])))
    return cv2.Laplacian(g,cv2.CV_64F).var()


BLUR_LIMIT=1500   # 가짜 결과지 기준: 흔들림 340~800 · 나머지 2360 이상. 실제 폰 사진으로 다시 맞춰야 함


def check_photo(img):
    """B02 업로드 직후 검사: 흐린 사진이면 OCR 전에 다시 찍게 함
    → {'ok': 통과?, 'score': 선명도 점수, 'msg': 안내 문구(통과면 None)}"""
    s=sharpness(img)
    return dict(ok=s>=BLUR_LIMIT,score=round(s),msg=None if s>=BLUR_LIMIT else '사진이 흐려요. 흔들리지 않게 다시 찍어 주세요.')
