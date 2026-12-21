import cv2, numpy as np
def flatten_doc(img):
    """종이 윤곽을 찾아 반듯하게 펴기 (기울기 · 원근 보정)"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); b=cv2.GaussianBlur(g,(5,5),0)
    _,th=cv2.threshold(b,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    cs,_=cv2.findContours(th,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    if not cs: return img
    c=max(cs,key=cv2.contourArea)
    if cv2.contourArea(c)>0.97*img.shape[0]*img.shape[1]: return img  # 이미 꽉 찬 종이
    ap=cv2.approxPolyDP(c,0.02*cv2.arcLength(c,True),True)
    if len(ap)!=4: return img
    p=ap.reshape(4,2).astype(np.float32); s=p.sum(1); d=np.diff(p,axis=1).ravel()
    src=np.array([p[s.argmin()],p[d.argmin()],p[s.argmax()],p[d.argmax()]],np.float32)
    W,H=1588,2246; dst=np.float32([[0,0],[W,0],[W,H],[0,H]])
    return cv2.warpPerspective(img,cv2.getPerspectiveTransform(src,dst),(W,H))
def drop_color(img):
    """빨간 워터마크 · 파란 펜처럼 색 있는 픽셀을 흰색으로"""
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV)
    m=(hsv[...,1]>45)&(hsv[...,2]>60)
    o=img.copy(); o[m]=255; return o
def binarize(img):
    """회색 칸 배경 · 그림자 제거 (배경 나누기 + 적응형 이진화)"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    bg=cv2.medianBlur(cv2.dilate(g,np.ones((7,7),np.uint8)),31)
    n=cv2.divide(g,bg,scale=255)
    return cv2.threshold(n,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
def full(img):
    img=flatten_doc(img); img=drop_color(img); return cv2.cvtColor(binarize(img),cv2.COLOR_GRAY2BGR)
def drop_lines(bw3):
    """표 선(가로 · 세로 · 점선) 지우기"""
    bw=cv2.cvtColor(bw3,cv2.COLOR_BGR2GRAY); inv=255-bw
    h=cv2.morphologyEx(inv,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(60,1)))
    # 점선은 가로로 살짝 번지게 한 뒤 찾기
    dot=cv2.morphologyEx(cv2.dilate(inv,cv2.getStructuringElement(cv2.MORPH_RECT,(5,1))),cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(80,1)))
    v=cv2.morphologyEx(inv,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,60)))
    lines=cv2.dilate(h|v|dot,np.ones((3,3),np.uint8))
    out=inv.copy(); out[lines>0]=0
    return cv2.cvtColor(255-out,cv2.COLOR_GRAY2BGR)
def full2(img): return drop_lines(full(img))
