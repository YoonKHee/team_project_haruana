"""사진 전처리 v2 (hybrid2 가 씀) — 글자를 읽기 좋게 사진을 정리

순서: flatten_doc(펴기) → drop_color(워터마크 · 펜 지우기) → normalize(그림자 평탄화) → drop_lines(표 선 지우기)
prep.py(v1)와 다른 점: 노란 조명은 지우지 않고, 흑백 두 값으로 바꾸지 않고(회색 유지) 밝기만 펴 줌
"""
import cv2, numpy as np
from prep import flatten_doc, upright   # 펴기 · 똑바로 세우기 (prep.py)


def drop_color(img):
    """빨간 워터마크 · 파란 펜만 지우기 (노란 조명은 남김)"""
    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV); H,S,V=hsv[...,0],hsv[...,1],hsv[...,2]
    # 빨강: 색상(H) 0~8 또는 165 이상 · 파랑: 95~135 (OpenCV 색상은 0~180)
    red=((H<8)|(H>165))&(S>40); blue=(H>95)&(H<135)&(S>60)
    # 너무 어두운 픽셀(V<=50, 검은 글자)은 빼고 · 3x3 으로 살짝 넓힘
    m=cv2.dilate(((red|blue)&(V>50)).astype(np.uint8),np.ones((3,3),np.uint8))>0
    o=img.copy(); o[m]=(255,255,255); return o


def normalize(img):
    """그림자 · 회색 칸 배경을 평평하게 → 흑백(회색조) 이미지"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    # 배경 밝기 추정: 글자를 지우고(dilate) 크게 흐리게(medianBlur) → 종이 밝기만 남음
    bg=cv2.medianBlur(cv2.dilate(g,np.ones((7,7),np.uint8)),31)
    n=cv2.divide(g,bg,scale=255)               # 그림자 · 회색 칸 배경 평평하게
    return cv2.normalize(n,None,0,255,cv2.NORM_MINMAX)   # 가장 어두운 곳 0 · 가장 밝은 곳 255 로 펴기


def drop_lines(g):
    """표 선(가로 · 세로 · 점선) 지우기 → Tesseract 가 선을 글자(1 · l)로 착각하지 않게"""
    inv=255-cv2.threshold(g,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]   # 글자 · 선 = 흰색
    k=lambda w,h:cv2.getStructuringElement(cv2.MORPH_RECT,(w,h))
    # 가로 60px 이상 이어진 것 = 가로선 · 세로 60px 이상 = 세로선
    h=cv2.morphologyEx(inv,cv2.MORPH_OPEN,k(60,1)); v=cv2.morphologyEx(inv,cv2.MORPH_OPEN,k(1,60))
    # 점선: 가로로 살짝 번지게 해서 이은 뒤 80px 이상 이어진 것
    dot=cv2.morphologyEx(cv2.dilate(inv,k(5,1)),cv2.MORPH_OPEN,k(80,1))
    m=cv2.dilate(h|v|dot,np.ones((3,3),np.uint8))
    o=g.copy(); o[m>0]=255; return o   # 선 자리를 흰색으로


def full(img):
    """전처리 전체 (펴기 → 색 지우기 → 평탄화 → 선 지우기) → BGR 이미지 (ocr_easy.run 비교용)"""
    return cv2.cvtColor(drop_lines(normalize(drop_color(flatten_doc(img)))),cv2.COLOR_GRAY2BGR)
