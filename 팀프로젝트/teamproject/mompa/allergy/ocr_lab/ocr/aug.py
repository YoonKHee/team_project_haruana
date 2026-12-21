import cv2, numpy as np, sys
from PIL import Image, ImageDraw, ImageFont
rng=np.random.default_rng(7)
def desk(h,w):
    bg=np.full((h,w,3),(120,140,160),np.uint8)  # 나무/책상 느낌 (BGR)
    noise=rng.normal(0,8,(h,w,1)); return np.clip(bg+noise,0,255).astype(np.uint8)
def tilt(img):  # 기울기 · 원근
    h,w=img.shape[:2]; H,W=int(h*1.15),int(w*1.25)
    src=np.float32([[0,0],[w,0],[w,h],[0,h]])
    dst=np.float32([[W*.13,H*.07],[W*.90,H*.03],[W*.95,H*.95],[W*.06,H*.91]])
    M=cv2.getPerspectiveTransform(src,dst); out=desk(H,W)
    warped=cv2.warpPerspective(img,M,(W,H)); mask=cv2.warpPerspective(np.full((h,w),255,np.uint8),M,(W,H))
    out[mask>0]=warped[mask>0]; return cv2.resize(out,(w,h*1)) if False else out
def blur(img):  # 흔들림 · 흐림 · 저화질
    k=np.zeros((7,7)); k[3,:]=1/7; out=cv2.filter2D(img,-1,k)
    small=cv2.resize(out,None,fx=.65,fy=.65); ok,enc=cv2.imencode('.jpg',small,[cv2.IMWRITE_JPEG_QUALITY,40])
    return cv2.resize(cv2.imdecode(enc,1),(img.shape[1],img.shape[0]))
def shadow(img):  # 그림자 · 조명 불균일
    h,w=img.shape[:2]; yy,xx=np.mgrid[0:h,0:w]
    light=0.75+0.35*(xx/w)  # 왼쪽 어둡게
    poly=np.zeros((h,w),np.float32); cv2.fillPoly(poly,[np.array([[0,int(h*.35)],[int(w*.55),int(h*.55)],[int(w*.45),h],[0,h]])],1)
    poly=cv2.GaussianBlur(poly,(0,0),40); m=light*(1-0.45*poly)
    warm=img.astype(np.float32)*np.array([0.88,0.97,1.05])  # 노란 조명
    return np.clip(warm*m[...,None],0,255).astype(np.uint8)
def crumple(img):  # 구김 · 접힘
    h,w=img.shape[:2]; yy,xx=np.mgrid[0:h,0:w].astype(np.float32)
    dx=6*np.sin(yy/90)+4*np.sin(yy/37+1); dy=5*np.sin(xx/110)+3*np.cos(xx/45)
    out=cv2.remap(img,xx+dx,yy+dy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    for (x,a) in [(int(w*.5),1),(None,0)]:
        pass
    fold=np.ones((h,w),np.float32); fold[:,w//2-3:w//2+3]=0.8; fold[h//3-2:h//3+2,:]*=0.85
    tex=cv2.GaussianBlur(rng.normal(1,0.04,(h//8,w//8)).astype(np.float32),(0,0),1.2); tex=cv2.resize(tex,(w,h))
    return np.clip(out*(fold*tex)[...,None],0,255).astype(np.uint8)
VARS=[("원본",None),("① 기울기 · 원근",tilt),("② 흔들림 · 저화질",blur),("③ 그림자 · 조명",shadow),("④ 구김 · 접힘",crumple)]
