"""EasyOCR로 글자 읽기 → ocr2의 같은 파서 · 같은 채점으로 비교"""
import easyocr, cv2, csv, json, time, sys, re
import ocr2, prep2
R=easyocr.Reader(['ko','en'],gpu=False,verbose=False)
CACHE={}
def easy_words(g,*a,**k):
    if True:
        res=R.readtext(g,paragraph=False,width_ths=0.3,mag_ratio=1.0)
        ws=[]
        for box,t,cf in res:
            xs=[p[0] for p in box]; ys=[p[1] for p in box]
            # 띄어쓰기 단위로 쪼개기 (파서가 단어 단위를 기대함)
            parts=t.split(); x0=min(xs); W=max(xs)-x0; L=max(len(t),1); pos=0
            for p in parts:
                i=t.find(p,pos); pos=i+len(p)
                ws.append(dict(x=int(x0+W*i/L),y=(min(ys)+max(ys))/2,w=int(W*len(p)/L),t=p))
    return ws
ocr2.words_of=easy_words
def easy_cls(y,vx):
    # Class도 EasyOCR로: 수치 오른쪽 좁은 칸 → 넓은 칸 순서로 숫자만 읽기
    y0=max(0,int(y-18))
    for w in (150,320):
        c=ocr2.G[y0:y0+36,vx+6:vx+w]
        if c.size==0: continue
        r=R.readtext(c,allowlist='0123456',detail=0)
        for t in r:
            t=t.strip()
            if re.fullmatch(r'[0-6]',t): return int(t)
    return None
ocr2.read_cls=easy_cls
def run(jobs,use_prep):
    out={}
    for name,img,gt in jobs:
        im=prep2.full(img) if use_prep else img
        t=time.time(); r=ocr2.evaluate(im,gt); r['sec']=round(time.time()-t,1)
        out[name]=r; print(('prep ' if use_prep else 'raw  ')+name,r,flush=True)
    return out
