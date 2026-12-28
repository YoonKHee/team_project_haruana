"""⑤ 펜 자국 변형 만들기 — 부모가 결과지에 볼펜으로 표시한 사진처럼
양성 줄: Class 칸 옆 체크 · 수치에 동그라미 / 음성 줄 몇 개: X 표시 / 양성 줄들 왼쪽: 큰 괄호
rects: 가짜 결과지를 만들 때 저장한 칸 위치 (samples/*_rects.json) — 줄마다 {'c': Class 칸, 'num': 수치 칸, 'en': 영문 이름 칸, 'cls': 정답 Class}
실행: python pen.py ../samples/mast_003_p3   → mast_003_p3_⑤.jpg 저장
"""
import cv2, numpy as np, json, sys
rng=np.random.default_rng(3)   # 난수 고정
def wob(pts,n=30):
    """손으로 그린 듯 떨리는 선: 점 사이를 n 개로 나누고 조금씩 흔듦"""
    pts=np.array(pts,float); out=[]
    for a,b in zip(pts[:-1],pts[1:]):
        for t in np.linspace(0,1,n): out.append(a+(b-a)*t+rng.normal(0,0.8,2))
    return np.array(out,np.int32)
def pen(img,rects,S=2):
    """img 위에 파란 볼펜 자국을 그린 사본 · S: rects 좌표 → 이미지 좌표 배율(2배로 그린 결과지)"""
    o=img.copy(); col=(150,60,20)  # 파란 볼펜 (BGR)
    th=3
    for r in rects:
        x,y,w,h=[v*S for v in r['c']]; c=r['cls']
        if c.strip() not in ('0',''):
            # 체크 표시 (Class 칸 오른쪽)
            cx,cy=x+w*0.75,y+h*0.5
            cv2.polylines(o,[wob([(cx-10,cy-2),(cx-2,cy+10),(cx+18,cy-16)])],False,col,th,cv2.LINE_AA)
            # 결과 숫자에 동그라미
            nx,ny,nw,nh=[v*S for v in r['num']]
            cv2.ellipse(o,(int(nx+nw/2),int(ny+nh/2)),(int(nw*0.33),int(nh*0.75)),rng.uniform(-8,8),20,380,col,th,cv2.LINE_AA)
    # 몇몇 음성 줄에 X, 괄호
    neg=[r for r in rects if r['cls'].strip()=='0']
    for r in rng.choice(len(neg),4,replace=False):
        x,y,w,h=[v*S for v in neg[r]['en']]; cx,cy=x-14,y+h/2
        cv2.polylines(o,[wob([(cx-9,cy-9),(cx+9,cy+9)])],False,col,th,cv2.LINE_AA)
        cv2.polylines(o,[wob([(cx+9,cy-9),(cx-9,cy+9)])],False,col,th,cv2.LINE_AA)
    pos=[r for r in rects if r['cls'].strip() not in ('0','')]
    if pos:
        y0=pos[0]['en'][1]*S; y1=(pos[-1]['en'][1]+pos[-1]['en'][3])*S; x=(pos[0]['en'][0]-4)*S
        cv2.polylines(o,[wob([(x+12,y0),(x,y0+10),(x,y1-10),(x+12,y1)],12)],False,col,th,cv2.LINE_AA)
    return o
if __name__=="__main__":
    from imgio import imread_u, imwrite_u   # Windows 한글 경로 · '⑤' 파일 이름 (12/28)
    n=sys.argv[1]; img=imread_u(n+'.png'); r=json.load(open(n+'_rects.json',encoding='utf-8'))
    imwrite_u(n+'_⑤.jpg',pen(img,r),[cv2.IMWRITE_JPEG_QUALITY,92])
