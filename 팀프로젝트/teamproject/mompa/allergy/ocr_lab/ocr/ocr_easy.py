"""EasyOCR로 글자 읽기 → ocr2의 같은 파서 · 같은 채점으로 비교

이 파일을 import 하면
  1) EasyOCR 모델(한국어 + 영어)을 메모리에 올림 (처음엔 모델을 내려받아 ~/.EasyOCR 에 둠 · git 에 넣지 않음)
  2) ocr2.words_of → easy_words 로 바꿔 끼움 (글자 · 위치 읽기를 EasyOCR 로)
  3) ocr2.read_cls → easy_cls 로 바꿔 끼움
     ※ hybrid2 는 이 파일을 import 하기 전에 Tesseract 버전 read_cls 를 따로 보관해서 Class 칸엔 그걸 씀
"""
import easyocr, cv2, csv, json, time, sys, re
import ocr2, prep2
# gpu=False: CPU 로 실행 (한 장 20~30초) · GPU 가 있으면 True 로 빨라짐
R=easyocr.Reader(['ko','en'],gpu=False,verbose=False)
CACHE={}   # (지금은 안 씀)


def easy_words(g,*a,**k):
    """EasyOCR 로 글자 읽기 → [{x, y, w, t}] (ocr2.words_of 와 같은 모양)
    EasyOCR 는 여러 단어를 한 덩어리로 읽을 때가 있어서, 띄어쓰기 단위로 쪼개고
    글자 수 비율로 단어마다 x 위치 · 폭을 나눠 줌"""
    if True:
        # width_ths 0.3: 가로로 가까운 글자를 덜 붙임 (코드 · 수치가 한 덩어리로 붙지 않게)
        res=R.readtext(g,paragraph=False,width_ths=0.3,mag_ratio=1.0)
        ws=[]
        for box,t,cf in res:   # box: 네 꼭짓점 · t: 글자 · cf: 확신도
            xs=[p[0] for p in box]; ys=[p[1] for p in box]
            # 띄어쓰기 단위로 쪼개기 (파서가 단어 단위를 기대함)
            parts=t.split(); x0=min(xs); W=max(xs)-x0; L=max(len(t),1); pos=0
            for p in parts:
                i=t.find(p,pos); pos=i+len(p)
                ws.append(dict(x=int(x0+W*i/L),y=(min(ys)+max(ys))/2,w=int(W*len(p)/L),t=p))
    return ws
ocr2.words_of=easy_words   # ocr2 의 글자 읽기를 EasyOCR 로 바꿔 끼움


def easy_cls(y,vx):
    """Class 도 EasyOCR 로 읽기 (실험용 · hybrid2 는 Tesseract 버전을 씀)"""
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
    """(예전 비교용) 여러 장을 ocr2 파서로 채점 · use_prep=True 면 prep2.full 전처리 후 읽기
    jobs: [(이름, 이미지, 정답)]"""
    out={}
    for name,img,gt in jobs:
        im=prep2.full(img) if use_prep else img
        t=time.time(); r=ocr2.evaluate(im,gt); r['sec']=round(time.time()-t,1)
        out[name]=r; print(('prep ' if use_prep else 'raw  ')+name,r,flush=True)
    return out
