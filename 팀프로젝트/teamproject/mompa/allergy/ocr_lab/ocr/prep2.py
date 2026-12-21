import cv2, numpy as np
from prep import flatten_doc
def drop_color(img):
    """빨간 워터마크 · 파란 펜만 지우기 (노란 조명은 남김)"""
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV); H,S,V=hsv[...,0],hsv[...,1],hsv[...,2]
    red=((H<8)|(H>165))&(S>40); blue=(H>95)&(H<135)&(S>60)
    m=cv2.dilate(((red|blue)&(V>50)).astype(np.uint8),np.ones((3,3),np.uint8))>0
    o=img.copy(); o[m]=(255,255,255); return o
def normalize(img):
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    bg=cv2.medianBlur(cv2.dilate(g,np.ones((7,7),np.uint8)),31)
    n=cv2.divide(g,bg,scale=255)               # 그림자 · 회색 칸 배경 평평하게
    return cv2.normalize(n,None,0,255,cv2.NORM_MINMAX)
def drop_lines(g):
    inv=255-cv2.threshold(g,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
    k=lambda w,h:cv2.getStructuringElement(cv2.MORPH_RECT,(w,h))
    h=cv2.morphologyEx(inv,cv2.MORPH_OPEN,k(60,1)); v=cv2.morphologyEx(inv,cv2.MORPH_OPEN,k(1,60))
    dot=cv2.morphologyEx(cv2.dilate(inv,k(5,1)),cv2.MORPH_OPEN,k(80,1))
    m=cv2.dilate(h|v|dot,np.ones((3,3),np.uint8))
    o=g.copy(); o[m>0]=255; return o
def full(img):
    return cv2.cvtColor(drop_lines(normalize(drop_color(flatten_doc(img)))),cv2.COLOR_GRAY2BGR)
