"""양식에 덜 기대는 파서: 칸 위치가 아니라 '코드 → 그 오른쪽 첫 수치 → 그 오른쪽 Class' 순서로 찾기

이 파일의 역할
  - 공통 도구: 코드 고치기(norm_code) · Class 계산(cls_of) · 2단 나누기(split_cols) · 줄 묶기(rows_of)
    · Class 칸 읽기(read_cls · read_cls_blob) → hybrid2.py 가 가져다 씀
  - parse · evaluate: Tesseract 만 쓰던 예전 파서 (비교용으로 남겨 둠 · 지금 Django 는 hybrid2.parse 를 씀)

글자 한 개(낱말) 모양: {'x': 왼쪽, 'y': 가운데 높이, 'w': 폭, 't': 글자}
"""
import pytesseract, cv2, re, difflib, numpy as np
from items import CLASS     # Class 구간표 [(Class, 아래, 위)]
from items3 import ITEMS    # 결과지 항목사전 (코드 · 영문 이름 · 한글 이름 · 재료 id)
# 코드 → 항목 (예: 'f1' → {...})
CODES={i['code']:i for i in ITEMS if i['code']}
# 영문 이름(소문자 · 영숫자만) → 코드 (예: 'eggwhite' → 'f1') — 코드를 못 읽었을 때 이름으로 찾기
NAMES={re.sub(r'[^a-z0-9]','',i['name_en'].lower()):i['code'] for i in ITEMS if i['code']}
# 결과 수치 모양 (hybrid2.VAL 과 같음): 12.3 · 0,35 · <0.35 · (0.35 · 〈0.35 · 《0.35
VAL=re.compile(r'^[<\(〈《]?\d{1,3}[.,]\d{1,2}$')


def cls_of(v):
    """수치(kU/L) → Class 0~6  (예: 0.2 → 0 · 1.2 → 2 · 120 → 6)"""
    for c,lo,hi in CLASS:
        if v<hi: return c
    return 6


def norm_code(t):
    """글자 → 항목 코드 · 흔한 OCR 오타를 고쳐서 항목사전에 있는 코드만 돌려줌 (없으면 None)
    예: '(f1)' → f1 · 'fl' → f1 · 'fo' → f0 · '(207)' → f207 · 't24' → f24"""
    raw=t; t=t.strip('()[]{}.,;:').lower().replace(' ','')
    if re.fullmatch(r'\(\d{1,3}\)?',raw) and 'f'+t in CODES: return 'f'+t   # (207) → f207
    # 영문 1~2글자 + 숫자(또는 숫자로 헷갈리는 o · l · i · s) 1~3글자 모양만
    if not re.fullmatch(r'[a-z]{1,2}[0-9olis]{1,3}',t): return None
    head=re.match(r'[a-z]{1,2}',t).group(); tail=t[len(head):]
    # 숫자 자리의 o→0 · l→1 · i→1 · s→5
    tail=tail.translate(str.maketrans('olis','0115'))
    # 그대로 · 또는 앞 글자 t · l · i 가 f 를 잘못 읽은 것이면 f 로 바꿔 봄
    for c in (head+tail, 'f'+tail if head in ('t','l','i') else None):
        if c and c in CODES: return c
    return None


def words_of(g,psm=11,lang='kor+eng',cfg=''):
    """Tesseract 로 낱말 읽기 → [{x, y, w, t}]  (ocr_easy 를 import 하면 EasyOCR 버전으로 바뀜)
    psm 11: 순서 상관없이 흩어진 글자를 최대한 많이 찾기"""
    d=pytesseract.image_to_data(g,lang=lang,config=f'--psm {psm} {cfg}',output_type=pytesseract.Output.DICT)
    return [dict(x=d['left'][i],y=d['top'][i]+d['height'][i]/2,w=d['width'][i],t=t.strip()) for i,t in enumerate(d['text']) if t.strip()]


def split_cols(ws,W,H):
    """2단 결과지면 가운데 나누는 x 위치 · 1단이면 None
    ws: 낱말 목록 · W, H: 이미지 폭 · 높이"""
    body=[w for w in ws if w['y']>H*0.12]   # 위 12%(제목 · 환자 정보)는 빼고 본문만
    # x 위치마다 글자가 몇 개 겹치는지 셈
    cov=np.zeros(W,int)
    for w in body: cov[w['x']:w['x']+w['w']]+=1
    # 가운데 35~65% 구간에서만 찾음
    lo,hi=int(W*.35),int(W*.65); band=cov[lo:hi]
    # 비어 있는 세로 띠 찾기 (2단이면 가운데에 생김)
    # 12/28 D: 빈 띠가 여럿이면 '코드 → 그 오른쪽 수치' 짝을 가장 적게 끊는 곳 (같으면 가운데에 가까운 곳)
    #   전: 마지막 빈 띠 → 오른쪽 표 칸 사이(d1) · 가로표 가운데 묶음의 이름과 수치 사이(b1)에서 나눔
    #   짝을 3개 넘게 끊는 곳뿐이면 나누지 않음 (가로표는 한 줄 여러 항목 나누기 split_items 가 맡음)
    runs=[]; run=0
    for i,v in enumerate(band):
        run=run+1 if v<=1 else 0     # 글자가 거의 없는 칸이 연속된 길이
        if run>=12 and (i+1==len(band) or band[i+1]>1): runs.append(lo+i-run//2)   # 12px 이상 빈 띠가 끝나면 그 가운데
    codes=[w for w in body if norm_code(w['t'])]; vals=[w for w in body if VAL.match(w['t'])]
    def ok(cut):   # 양쪽에 수치 · 코드가 5개 이상 있어야 진짜 2단
        return (sum(1 for w in vals if w['x']<cut)>=5 and sum(1 for w in vals if w['x']>cut)>=5
                and sum(1 for w in codes if w['x']<cut)>=5 and sum(1 for w in codes if w['x']>cut)>=5)
    def broken(cut):   # 코드는 왼쪽 · 같은 줄 그 오른쪽 첫 수치는 오른쪽인 짝 수
        n=0
        for c in codes:
            if c['x']+c['w']>=cut: continue
            nxt=[v for v in vals if abs(v['y']-c['y'])<13 and v['x']>c['x']]
            if nxt and min(nxt,key=lambda v:v['x'])['x']>=cut: n+=1
        return n
    good=[c for c in runs if ok(c)]
    if not good: return None
    best=min(good,key=lambda c:(broken(c),abs(c-W/2)))
    return best if broken(best)<=3 else None


def rows_of(ws):
    """낱말을 줄로 묶기: 위에서부터 보면서 높이 차이가 13px 안이면 같은 줄
    → [{'y': 줄 높이, 'w': [낱말(왼쪽→오른쪽)]}]"""
    ws=sorted(ws,key=lambda w:w['y']); rows=[]
    for w in ws:
        if rows and abs(rows[-1]['y']-w['y'])<13: rows[-1]['w'].append(w); rows[-1]['y']=(rows[-1]['y']+w['y'])/2
        else: rows.append(dict(y=w['y'],w=[w]))
    for r in rows: r['w'].sort(key=lambda w:w['x'])
    return rows


# 12/28: Class 칸을 읽을 오른쪽 끝 (None = 끝까지) · hybrid2.parse 가 줄마다 넣음
#   두 단이면 나누는 선(cut) · 가로표 한 줄 여러 항목이면 다음 항목 시작 → 옆 표 · 다음 항목 글자를 Class 로 읽지 않게
#   (가짜 결과지 d3: 왼쪽 표 수치 오른쪽의 오른쪽 표 한글 이름을 Class 로 읽어 14줄 틀림)
XMAX=None


def _right(vx,n):
    """수치 오른쪽 vx+n 까지 · XMAX 를 넘지 않게"""
    return vx+n if XMAX is None else max(vx+4,min(vx+n,int(XMAX)))


def read_cls(y,vx):
    """수치 오른쪽 칸을 잘라 Class 숫자(0~6) 읽기 (Tesseract) · 못 읽으면 None
    G: 읽을 흑백 이미지 (전역 변수 · 부르기 전에 ocr2.G=... 로 넣음)
    y: 줄 가운데 높이 · vx: 수치 오른쪽 끝 x
    순서: ⓪ 첫 글자 덩어리 하나만 (12/23) → ① 좁은 칸(150px)에서 숫자만 → ② 넓은 칸(320px)에서 글자 다 읽고 단위 지운 뒤 0~6 찾기 → ③ 덩어리 하나씩"""
    # ⓪ Class 숫자 오른쪽에 네모 칸(□□□□□□ · 막대 눈금)이 있는 양식은 ① 의 150px 칸에 첫 네모가 같이 들어가
    #    '0' 을 '1' 로 읽는 일이 잦음 → 수치 오른쪽 첫 덩어리 하나만 잘라 읽기 (12/23 · 7장 사진 · PDF 채점:
    #    확인 필요 사진 32 → 31 · PDF 33 → 18 (r101 PDF 20 → 4) · 놓친 오류 0 그대로) · 못 읽으면 아래 ① ~ ③ 그대로
    if XMAX is not None and XMAX<vx+12: return None   # 12/28: 다음 항목 · 나누는 선이 수치에 바짝 붙음 → 읽을 칸 없음 (빈 칸이면 OpenCV 오류)
    t=read_cls_first(y,vx)
    if t is not None: return t
    y0=max(0,int(y-18))
    # ① 좁은 칸 · 0~6 만 읽게 제한
    c=cv2.copyMakeBorder(G[y0:y0+36,vx+6:_right(vx,150)],10,10,10,10,cv2.BORDER_CONSTANT,value=255)
    t=pytesseract.image_to_string(c,lang='eng',config='--psm 7 -c tessedit_char_whitelist=0123456').strip()
    if re.fullmatch(r'[0-6]',t): return int(t)
    # ② 넓은 칸 · 제한 없이 읽고 IU/mL 같은 단위를 지움
    c=cv2.copyMakeBorder(G[y0:y0+36,vx+6:_right(vx,320)],10,10,10,10,cv2.BORDER_CONSTANT,value=255)
    t=pytesseract.image_to_string(c,lang='eng',config='--psm 7')
    t=re.sub(r'[IT]U/mL|U/mL|mL','',t)
    # 앞뒤가 숫자 · 점이 아닌 '0~6 한 글자' (대문자 O · 소문자 o 는 0 으로 봄)
    m=re.search(r'(?<![\d.<])([0-6Oo])(?![\d.])',t)
    if m: return 0 if m.group(1) in 'Oo' else int(m.group(1))
    # ③ 그래도 못 읽으면 글자 덩어리 하나씩
    return read_cls_blob(y,vx)


def read_cls_first(y,vx):
    """수치 오른쪽의 첫 글자 덩어리 하나만 읽기 (H · * 높음 표시는 건너뜀) → 0~6 또는 None (12/23)
    read_cls_blob 과 달리 첫 덩어리에서 못 읽으면 다음 덩어리(네모 칸 등)로 넘어가지 않고 None → read_cls ① 로"""
    y0=max(0,int(y-18)); band=G[y0:y0+36,vx+4:_right(vx,200)]
    inv=(band<140).astype(np.uint8)
    n,lab,st,_=cv2.connectedComponentsWithStats(cv2.dilate(inv,np.ones((5,3),np.uint8)))
    blobs=sorted([st[i] for i in range(1,n) if st[i][3]>=12 and st[i][4]>25],key=lambda s:s[0])
    for bx,by,bw,bh,_ in blobs[:2]:   # 첫 덩어리 (H · * 면 그다음 하나까지)
        if bw>60: return None         # 단어(IU/mL 등)나 막대 → 이 방법은 안 씀
        c=band[max(0,by-4):by+bh+4,max(0,bx-4):bx+bw+4]
        c=cv2.copyMakeBorder(c,12,12,12,12,cv2.BORDER_CONSTANT,value=255)
        t=pytesseract.image_to_string(c,lang='eng',config='--psm 10 -c tessedit_char_whitelist=0123456H*').strip()
        if t in ('H','*'): continue
        return int(t) if re.fullmatch(r'[0-6]',t) else None
    return None


def read_cls_blob(y,vx):
    """수치 오른쪽에서 처음 나오는 '글자 덩어리'를 찾아 그것만 읽기 (H · * · 단위는 건너뜀)"""
    y0=max(0,int(y-18)); band=G[y0:y0+36,vx+4:_right(vx,420)]
    inv=(band<140).astype(np.uint8)   # 어두운(글자) 픽셀 = 1
    # 가까운 픽셀끼리 이어 붙여 덩어리 찾기 (connectedComponents)
    n,lab,st,_=cv2.connectedComponentsWithStats(cv2.dilate(inv,np.ones((5,3),np.uint8)))
    # 높이 12px 이상 · 넓이 25px 이상인 덩어리만 · 왼쪽부터
    blobs=sorted([st[i] for i in range(1,n) if st[i][3]>=12 and st[i][4]>25],key=lambda s:s[0])
    for bx,by,bw,bh,_ in blobs[:4]:   # 앞에서 4개까지만
        c=band[max(0,by-4):by+bh+4,max(0,bx-4):bx+bw+4]
        c=cv2.copyMakeBorder(c,12,12,12,12,cv2.BORDER_CONSTANT,value=255)
        if bw>60:   # 단어(IU/mL 등)나 막대는 건너뜀
            continue
        # psm 10: 한 글자로 읽기
        t=pytesseract.image_to_string(c,lang='eng',config='--psm 10 -c tessedit_char_whitelist=0123456H*').strip()
        if t in ('H','*',''): continue   # 높음 표시는 건너뜀
        if re.fullmatch(r'[0-6]',t): return int(t)
    return None


def parse(img):
    """(예전 파서 · 비교용) Tesseract 만으로 읽기 → {코드: {val, cls}}
    지금 쓰는 건 hybrid2.parse (EasyOCR + Tesseract · 확인 필요 표시 · 막대 양식 처리)"""
    global G
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); G=g; H,W=g.shape
    ws=words_of(g)
    digits=[]
    cut=split_cols(ws,W,H)
    groups=[ws] if cut is None else [[w for w in ws if w['x']+w['w']/2<cut],[w for w in ws if w['x']+w['w']/2>=cut]]
    dgroups=[digits] if cut is None else [[w for w in digits if w['x']<cut],[w for w in digits if w['x']>=cut]]
    out={}
    for gw,dg in zip(groups,dgroups):
        for r in rows_of(gw):
            toks=r['w']; code=None; cx=None
            # 줄에서 처음 나오는 코드
            for t in toks:
                c=norm_code(t['t'])
                if c: code,cx=c,t['x']+t['w']; break
            if not code:  # 영문 이름으로 다시 찾기
                lt=[t for t in toks if re.search('[A-Za-z]',t['t']) and not VAL.match(t['t']) and 'mL' not in t['t'] and t['t'] not in ('H','IU/mL','TU/mL')]
                latin=re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in lt).lower())
                m=difflib.get_close_matches(latin,NAMES.keys(),1,0.82) if len(latin)>=3 else []
                if m: code=NAMES[m[0]]; cx=max(t['x']+t['w'] for t in toks if re.search('[A-Za-z]',t['t']))
            if not code: continue
            vals=[t for t in toks if t['x']>=cx-2 and VAL.match(t['t'])]
            if not vals: out.setdefault(code,dict(val=None,cls=None)); continue
            v=vals[0]; val=v['t'].replace(',','.'); val=re.sub(r'^[\(〈《]','<',val)
            vx=v['x']+v['w']
            cl=None
            nxt=[t for t in toks if t['x']>vx and re.fullmatch(r'[0-6]',t['t'])]
            if nxt: cl=int(nxt[0]['t'])
            else:   # 수치 오른쪽을 잘라 숫자 하나만 다시 읽기
                cl=read_cls(r['y'],vx)
            out[code]=dict(val=val,cls=cl)
    return out


def evaluate(img,gt):
    """(예전 파서 채점 · 비교용) flag = 수치와 Class 가 안 맞아 확인이 필요한 줄
    지금 쓰는 채점은 hybrid2.evaluate"""
    r=parse(img); n=len(gt); found=val=cl=flag=silent=0
    pt={g['allergen_id'] for g in gt if g['allergen_id'] and str(g['cls'])!='0'}; pp=set()
    for g in gt:
        p=r.get(g['code'])
        if not p or p['val'] is None: continue
        found+=1; vok=p['val']==g['value']; cok=str(p['cls'])==str(g['cls'])
        val+=vok; cl+=cok
        try: ok=p['cls'] is not None and cls_of(0 if p['val'].startswith('<') else float(p['val']))==p['cls']
        except: ok=False
        if not ok: flag+=1
        elif not(vok and cok): silent+=1
        if ok and p['cls'] and g['allergen_id']: pp.add(g['allergen_id'])
    return dict(n=n,found=found,val=val,cls=cl,flag=flag,silent=silent,pos_ok=(pp==pt),pos_true=sorted(pt),pos_pred=sorted(pp))
