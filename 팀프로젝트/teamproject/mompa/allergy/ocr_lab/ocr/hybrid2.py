"""혼합 방식 v2 — 알레르기 결과지 사진 → 항목별 수치 · Class (지금 쓰는 최신 파서)

큰 그림
  사진 → ① 펴기(prep2.flatten_doc) → ② EasyOCR로 글자 · 위치 읽기 → ③ 줄 만들기(ocr2.rows_of)
       → ④ 줄마다 '코드 → 그 오른쪽 첫 수치 → 그 오른쪽 Class' 순서로 찾기
       → ⑤ Tesseract로 수치 다시 읽어 비교 · Class 칸 읽기 → ⑥ 이상하면 '확인 필요'
       → ⑦ '<' 값을 같은 결과지 다수 값으로 고치기(fix_limit) → ⑧ 막대 그래프 양식이면 Class를 수치로 다시 계산(bar_form)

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
    for gw in groups:
        # 높이가 비슷한 글자끼리 한 줄로 묶음 (줄 안은 왼쪽 → 오른쪽 순서)
        for r in rows_of(gw):
            toks=r['w']; code=None; cx=None   # cx: 코드 글자의 오른쪽 끝 x
            # 이 줄에서 처음 나오는 수치의 x (코드는 이 수치보다 왼쪽에 있어야 함)
            v_first=next((t['x'] for t in toks if VAL.match(t['t'])),None)
            # 코드 후보: (오른쪽 끝 x, 코드)
            cands=[(t['x']+t['w'],code_of(t['t'])) for t in toks if code_of(t['t'])]
            # 수치보다 왼쪽에 있는 후보만 (없으면 전체 후보 그대로)
            if v_first is not None: cands=[c for c in cands if c[0]<=v_first+2] or cands
            if cands: cx,code=max(cands)     # 수치 바로 왼쪽에 가장 가까운 코드 (m6 · 10 같은 이름 조각 무시)
            if not code:  # 영문 이름으로 찾기: 수치 왼쪽 글자만 사용 (H · 단위 제외)
                lt=[t for t in toks if re.search('[A-Za-z]',t['t']) and (v_first is None or t['x']<v_first) and not VAL.match(t['t'])]
                # 영문 이름을 붙여 소문자 · 영숫자만 남김 (예: 'Egg white' → 'eggwhite')
                latin=re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in lt).lower())
                # 항목사전 이름 중 82% 이상 비슷한 것 하나 (3글자 미만은 너무 짧아서 안 찾음)
                m=difflib.get_close_matches(latin,NAMES.keys(),1,0.82) if len(latin)>=3 else []
                if m: code=NAMES[m[0]]; cx=max(t['x']+t['w'] for t in lt)
            if not code: continue   # 코드도 이름도 없는 줄 = 제목 · 설명 줄 → 건너뜀
            # 코드 오른쪽에 있는 수치들 (2px 여유)
            vals=[t for t in toks if t['x']>=cx-2 and VAL.match(t['t'])]
            if not vals: out.setdefault(code,dict(val=None,cls=None,check=True,why='수치 없음')); continue
            # 첫 수치를 결과로 · 쉼표를 점으로 · '(' '〈' '《' 로 읽힌 '<' 를 되돌림
            v=vals[0]; val=re.sub(r'^[\(〈《]','<',v['t'].replace(',','.'))
            vx=v['x']+v['w']   # 수치의 오른쪽 끝 x (Class 칸은 이 오른쪽)
            why=[]   # 확인 필요 이유 모으기
            # 1) 수치 재확인 (Tesseract)
            tv=tess_val(P,r['y'],v['x'],v['w'])
            num_ok=False   # Tesseract 도 같은 Class 의 수치로 읽었나 (= 수치 재확인 통과 · bar_form 이 씀)
            try:
                tnum=0.0 if tv.startswith('<') else float(tv)
                # Class 가 달라지면 확인 필요
                if cls_of(tnum)!=cls_of(0.0 if val.startswith('<') else float(val)): why.append(f'두 엔진 Class 다름({tv})')
                # Class 가 같아도 글자가 다르면 확인 필요 (12/21 · '<0.15' 를 '<0.75' 로 읽어도 둘 다 Class 0 이라 놓치던 것)
                #   → 같은 결과지의 다수 값으로 고칠 수 있으면 fix_limit 가 고치고 이 이유를 지움
                elif not same_text(val,tv): why.append(f'두 엔진 수치 다름({tv})')
                else: num_ok=True
            except ValueError:
                # Tesseract 가 못 읽음 → 비교를 못 했으니 확인 필요 (12/21 · 전에는 그냥 통과)
                why.append('두 엔진 수치 다름(못 읽음)')
            # 2) Class: 같은 줄 EasyOCR 글자 → Tesseract 전처리 칸
            nxt=[t for t in toks if t['x']>vx and re.fullmatch(r'[0-6]',t['t'])]
            # 같은 줄에 0~6 한 글자가 있으면 그것 · 없으면 Tesseract 로 칸을 잘라 읽음 (못 읽으면 None)
            ocr2.G=P; cl=int(nxt[0]['t']) if nxt else TESS_CLS(r['y'],vx)
            # 수치를 숫자로 바꿈 ('<0.35'처럼 '<'로 시작하면 0으로 봄 → Class 0)
            num=0.0 if val.startswith('<') else float(val)
            # read: 이 줄에서 Class 글자(0~6)를 실제로 읽었는지
            #   True = 같은 줄 글자나 Tesseract Class 칸에서 숫자를 읽음 · False = 못 읽어 아래에서 계산
            #   → bar_form 이 이 값을 세서 막대 그래프 양식인지 알아봄
            read=cl is not None
            # Class를 못 읽었으면 수치 구간으로 계산하고 '확인 필요' 이유를 남김
            if cl is None: cl=cls_of(num); why.append('Class 못 읽어 수치로 계산')
            # 읽은 Class 와 수치로 계산한 Class 가 다르면 확인 필요 (둘 중 하나를 잘못 읽었을 수 있음)
            elif cls_of(num)!=cl: why.append('수치와 Class 안 맞음')
            # y · tv: 원인 찾기용 (노트북 11번) — y = 펴진 사진에서 이 줄 높이 · tv = Tesseract 가 읽은 수치 글자
            out[code]=dict(val=val,cls=cl,check=bool(why),why=';'.join(why),num=num,read=read,num_ok=num_ok,
                           y=round(r['y']),tv=tv)
    # 다 읽은 뒤 한 번 더: '<' 값(측정 한계)을 같은 결과지의 다수 값으로 맞춤 (12/21)
    fix_limit(out)
    # 막대 그래프 양식이면 Class 를 수치로 다시 채움
    bar_form(out)
    return out


def same_text(a,b):
    """두 엔진이 읽은 수치 글자가 같은 값인가 ('<' 까지 비교 · '0.10' = '0.1')"""
    if a.startswith('<')!=b.startswith('<'): return False
    try: return float(a.lstrip('<'))==float(b.lstrip('<'))
    except ValueError: return False


# ─────────────────────────────────────────────
# '<' 값 고치기 (12/21 추가)
# - 왜: EasyOCR 가 '<0.15' 의 1 을 7 로 읽음 ('<0.75') → 둘 다 Class 0 이라 확인 없이 틀림
#       (노트북 11번: mast_003 · r106 의 silent 23줄이 모두 이 경우)
# - 어떻게: '<' 뒤 숫자는 검사 기계의 측정 한계라서 한 결과지 안에서는 거의 같은 값
#       → 많이 나온 값(60% 이상)과 다른 줄이 있고, Tesseract 도 그 다수 값으로 읽었으면 다수 값으로 고침
#       (두 증거 = 결과지 다수 + Tesseract 가 같을 때만 · 하나만이면 '두 엔진 수치 다름' 그대로 → 부모 확인)
# - 한계: '<' 값에만 효과 · 한 결과지에 측정 한계가 여러 가지(예: <0.10 · <0.35)면 다수가 없어 안 고침
# ─────────────────────────────────────────────
from collections import Counter
LIMIT_WHY='두 엔진 수치 다름'


def fix_limit(out):
    """'<' 값 중 혼자 다른 값을 같은 결과지의 다수 값으로 고침 → 고친 줄 수"""
    lims=[o['val'] for o in out.values() if (o.get('val') or '').startswith('<')]
    if len(lims)<3: return 0                    # '<' 줄이 너무 적으면 다수를 못 정함
    top,n=Counter(lims).most_common(1)[0]
    if n<len(lims)*0.6: return 0                # 다수가 분명하지 않으면 안 고침
    fixed=0
    for o in out.values():
        v=o.get('val') or ''
        if v.startswith('<') and v!=top and o.get('tv') in (top,top.lstrip('<')):
            o['val']=top; o['num_ok']=True      # Tesseract 와 같아졌으니 재확인 통과
            why=[w for w in o['why'].split(';') if w and not w.startswith(LIMIT_WHY)]
            o['why']=';'.join(why); o['check']=bool(why)
            fixed+=1
    return fixed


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
