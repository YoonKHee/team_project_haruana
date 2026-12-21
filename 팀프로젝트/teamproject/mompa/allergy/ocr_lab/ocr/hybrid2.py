"""혼합 방식 v2
- 글자 · 위치: EasyOCR (원본 이미지)
- Class 칸 · 수치 재확인: Tesseract (전처리 이미지)
- H · * 표시 떼어내기, Class 못 읽으면 수치로 계산(확인 필요 표시), 두 엔진 수치가 다르면 확인 필요
"""
import re, cv2, difflib, numpy as np, pytesseract, csv, json, time, sys
import ocr2, prep2
from ocr2 import norm_code, NAMES, cls_of, split_cols, rows_of
TESS_CLS0=ocr2.read_cls   # ocr_easy가 덮어쓰기 전에 Tesseract 버전 보관
import ocr_easy
VAL=re.compile(r'^[<\(〈《]?\d{1,3}[.,]\d{1,2}$')
MARK=re.compile(r'^(.*?\d)\s*[Hh\*＊]+$')
def clean_val(t):
    m=MARK.match(t); t=m.group(1) if m else t
    return t
def tess_val(P,y,x,w):
    y0=max(0,int(y-18)); c=P[y0:y0+36,max(0,x-6):x+w+8]
    c=cv2.copyMakeBorder(c,10,10,10,10,cv2.BORDER_CONSTANT,value=255)
    t=pytesseract.image_to_string(c,lang='eng',config='--psm 7 -c tessedit_char_whitelist=0123456789.<').strip()
    return t
def tess_cls(P,y,vx):
    ocr2.G=P
    return ocr2.read_cls.__wrapped__(y,vx) if hasattr(ocr2.read_cls,'__wrapped__') else TESS_CLS(y,vx)
TESS_CLS=TESS_CLS0
def code_of(t):
    """코드 읽기 보강: ([422) · (1419) · 124 처럼 f가 깨진 경우 복원"""
    c=norm_code(t)
    if c: return c
    raw=t.strip(',;:.')
    paren=raw.startswith(('(','[')) or raw.endswith(')')
    core=raw.strip('()[]{}')
    m=re.fullmatch(r'[\[\(]?([1lI\[|])(\d{1,3})\)?',raw)
    if m and 'f'+m.group(2) in ocr2.CODES and (paren or len(core)>=3): return 'f'+m.group(2)
    if paren and re.fullmatch(r'\d{1,3}',core) and 'f'+core in ocr2.CODES: return 'f'+core
    return None
def pen_mask(img):
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV); H,S,V=hsv[...,0],hsv[...,1],hsv[...,2]
    blue=(H>95)&(H<135)&(S>60)&(V>40)
    return cv2.dilate(blue.astype(np.uint8)*255,np.ones((3,3),np.uint8))
def easy_raw(img,g): return g
def easy_flat(img,g):
    """그림자 평탄화 + 워터마크 · 펜 색 지우기 (표 선은 남김)"""
    return prep2.normalize(prep2.drop_color(img))
def easy_inpaint(img,g):
    """펜 자국은 흰색 대신 주변 색으로 메우고(inpaint), 그림자 평탄화"""
    m=pen_mask(img)
    im=cv2.inpaint(img,m,3,cv2.INPAINT_TELEA) if m.any() else img
    return prep2.normalize(prep2.drop_color(im))
EASY_INPUT=easy_raw
def parse(img):
    img=prep2.flatten_doc(img)   # 비스듬히 찍은 사진 펴기
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); H,W=g.shape
    P=prep2.drop_lines(prep2.normalize(prep2.drop_color(img)))   # 펴기 없이: EasyOCR 좌표와 맞추기
    ws=ocr_easy.easy_words(EASY_INPUT(img,g))
    for w in ws: w['t']=clean_val(w['t'])
    cut=split_cols(ws,W,H)
    groups=[ws] if cut is None else [[w for w in ws if w['x']+w['w']/2<cut],[w for w in ws if w['x']+w['w']/2>=cut]]
    out={}
    for gw in groups:
        for r in rows_of(gw):
            toks=r['w']; code=None; cx=None
            v_first=next((t['x'] for t in toks if VAL.match(t['t'])),None)
            cands=[(t['x']+t['w'],code_of(t['t'])) for t in toks if code_of(t['t'])]
            if v_first is not None: cands=[c for c in cands if c[0]<=v_first+2] or cands
            if cands: cx,code=max(cands)     # 수치 바로 왼쪽에 가장 가까운 코드 (m6 · 10 같은 이름 조각 무시)
            if not code:  # 영문 이름으로 찾기: 수치 왼쪽 글자만 사용 (H · 단위 제외)
                lt=[t for t in toks if re.search('[A-Za-z]',t['t']) and (v_first is None or t['x']<v_first) and not VAL.match(t['t'])]
                latin=re.sub(r'[^a-z0-9]','',''.join(t['t'] for t in lt).lower())
                m=difflib.get_close_matches(latin,NAMES.keys(),1,0.82) if len(latin)>=3 else []
                if m: code=NAMES[m[0]]; cx=max(t['x']+t['w'] for t in lt)
            if not code: continue
            vals=[t for t in toks if t['x']>=cx-2 and VAL.match(t['t'])]
            if not vals: out.setdefault(code,dict(val=None,cls=None,check=True,why='수치 없음')); continue
            v=vals[0]; val=re.sub(r'^[\(〈《]','<',v['t'].replace(',','.'))
            vx=v['x']+v['w']
            why=[]
            # 1) 수치 재확인 (Tesseract)
            tv=tess_val(P,r['y'],v['x'],v['w'])
            try:
                tnum=0.0 if tv.startswith('<') else float(tv)
                if cls_of(tnum)!=cls_of(0.0 if val.startswith('<') else float(val)): why.append(f'두 엔진 Class 다름({tv})')
            except ValueError: pass   # Tesseract가 못 읽으면 EasyOCR 값 그대로
            # 2) Class: 같은 줄 EasyOCR 글자 → Tesseract 전처리 칸
            nxt=[t for t in toks if t['x']>vx and re.fullmatch(r'[0-6]',t['t'])]
            ocr2.G=P; cl=int(nxt[0]['t']) if nxt else TESS_CLS(r['y'],vx)
            num=0.0 if val.startswith('<') else float(val)
            read=cl is not None                      # Class 글자를 읽었나 (막대 양식 알아보기용)
            if cl is None: cl=cls_of(num); why.append('Class 못 읽어 수치로 계산')
            elif cls_of(num)!=cl: why.append('수치와 Class 안 맞음')
            out[code]=dict(val=val,cls=cl,check=bool(why),why=';'.join(why),num=num,read=read)
    bar_form(out)
    return out

CLASS_WHY=('Class 못 읽어 수치로 계산','수치와 Class 안 맞음')
def bar_form(out):
    """막대 그래프 양식: Class 글자를 읽은 줄이 절반이 안 되면 Class는 수치로 계산
    (Class는 kU/L 구간으로 정해짐). 두 엔진 수치가 다르면 '확인 필요'는 그대로 둠"""
    rows=[o for o in out.values() if o['val'] is not None]
    if not rows or sum(o['read'] for o in rows) >= len(rows)/2: return False
    for o in rows:
        o['cls']=cls_of(o['num'])
        why=[w for w in o['why'].split(';') if w and w not in CLASS_WHY]
        o['why']=';'.join(why); o['check']=bool(why)
    return True
WHY=[]
def evaluate(img,gt):
    r=parse(img); n=len(gt); s=dict(n=n,found=0,val=0,cls=0,check=0,silent=0)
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
    """선명도 점수 (가로 1000px로 맞춘 뒤 라플라시안 분산). 낮을수록 흐림"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); g=cv2.resize(g,(1000,int(g.shape[0]*1000/g.shape[1])))
    return cv2.Laplacian(g,cv2.CV_64F).var()
BLUR_LIMIT=1500   # 가짜 결과지 기준: 흔들림 340~800 · 나머지 2360 이상. 실제 폰 사진으로 다시 맞춰야 함
def check_photo(img):
    s=sharpness(img)
    return dict(ok=s>=BLUR_LIMIT,score=round(s),msg=None if s>=BLUR_LIMIT else '사진이 흐려요. 흔들리지 않게 다시 찍어 주세요.')
