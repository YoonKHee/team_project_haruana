"""사진 전처리 v1 — 지금은 flatten_doc(펴기)만 씀 (prep2 · Django 가 가져다 씀)
나머지(drop_color · binarize · full · drop_lines · full2)는 예전 실험용 (prep2.py 가 새 버전)
"""
import cv2, numpy as np


def flatten_doc(img):
    """종이 윤곽을 찾아 반듯하게 펴기 (기울기 · 원근 보정)
    종이(밝은 큰 사각형)를 찾아 네 꼭짓점을 A4 비율 1588x2246 으로 펼침 · 못 찾으면 원본 그대로"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY); b=cv2.GaussianBlur(g,(5,5),0)
    # 밝은 곳(종이) / 어두운 곳(책상) 나누기 (Otsu: 기준값을 알아서 정함)
    _,th=cv2.threshold(b,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    cs,_=cv2.findContours(th,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    if not cs: return img
    c=max(cs,key=cv2.contourArea)   # 가장 큰 윤곽 = 종이
    if cv2.contourArea(c)>0.97*img.shape[0]*img.shape[1]: return img  # 이미 꽉 찬 종이
    # 윤곽을 단순한 다각형으로 · 꼭짓점이 4개(사각형)일 때만 폄
    ap=cv2.approxPolyDP(c,0.02*cv2.arcLength(c,True),True)
    if len(ap)!=4: return img
    # 네 점을 왼쪽위 · 오른쪽위 · 오른쪽아래 · 왼쪽아래 순서로 (x+y 가장 작은 점 = 왼쪽위 …)
    p=ap.reshape(4,2).astype(np.float32); s=p.sum(1); d=np.diff(p,axis=1).ravel()
    src=np.array([p[s.argmin()],p[d.argmin()],p[s.argmax()],p[d.argmax()]],np.float32)
    W,H=1588,2246; dst=np.float32([[0,0],[W,0],[W,H],[0,H]])
    return cv2.warpPerspective(img,cv2.getPerspectiveTransform(src,dst),(W,H))


def drop_color(img):
    """(예전) 빨간 워터마크 · 파란 펜처럼 색 있는 픽셀을 흰색으로 — 노란 조명까지 지워서 prep2 로 바꿈"""
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV)
    m=(hsv[...,1]>45)&(hsv[...,2]>60)   # 채도 · 밝기가 있는 픽셀 = 색 있는 픽셀
    o=img.copy(); o[m]=255; return o


def binarize(img):
    """(예전) 회색 칸 배경 · 그림자 제거 (배경 나누기 + 적응형 이진화) → 흑백 두 값"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    bg=cv2.medianBlur(cv2.dilate(g,np.ones((7,7),np.uint8)),31)
    n=cv2.divide(g,bg,scale=255)
    return cv2.threshold(n,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]


def full(img):
    """(예전) 펴기 → 색 지우기 → 흑백 두 값"""
    img=flatten_doc(img); img=drop_color(img); return cv2.cvtColor(binarize(img),cv2.COLOR_GRAY2BGR)


def drop_lines(bw3):
    """(예전) 표 선(가로 · 세로 · 점선) 지우기"""
    bw=cv2.cvtColor(bw3,cv2.COLOR_BGR2GRAY); inv=255-bw
    h=cv2.morphologyEx(inv,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(60,1)))
    # 점선은 가로로 살짝 번지게 한 뒤 찾기
    dot=cv2.morphologyEx(cv2.dilate(inv,cv2.getStructuringElement(cv2.MORPH_RECT,(5,1))),cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(80,1)))
    v=cv2.morphologyEx(inv,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,60)))
    lines=cv2.dilate(h|v|dot,np.ones((3,3),np.uint8))
    out=inv.copy(); out[lines>0]=0
    return cv2.cvtColor(255-out,cv2.COLOR_GRAY2BGR)


def full2(img):
    """(예전) full + 표 선 지우기"""
    return drop_lines(full(img))
