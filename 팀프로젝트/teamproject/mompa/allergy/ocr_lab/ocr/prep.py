"""사진 전처리 v1 — 지금은 flatten_doc(펴기) · upright(똑바로 세우기 · 12/23)만 씀 (prep2 · Django 가 가져다 씀)
나머지(drop_color · binarize · full · drop_lines · full2)는 예전 실험용 (prep2.py 가 새 버전)
"""
import re, cv2, numpy as np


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


# ─────────────────────────────────────────────
# 똑바로 세우기 (12/23) — 옆으로 누운(90도) · 거꾸로(180도) · 조금 기운(±15도) 결과지
#   전: 3도만 기울어도 75줄 중 4줄 · 90도 · 180도는 0줄 (흰 책상 · 스캔 앱 PDF · 평판 스캐너 · 옆으로 든 휴대폰)
#   ① 글자 줄이 가로인지 세로인지 (줄 방향 = 가로로 더한 값이 줄마다 크게 달라지는 쪽) → 세로면 90도 돌림
#      12/28: 돌린 쪽에서 수치 · 코드가 더 많이 읽힐 때만 (막대 그래프 양식을 누운 사진으로 잘못 봤음)
#   ② 같은 방법으로 기운 각도를 재서 수평으로 (0.3도보다 크게 기울었을 때만)
#   ③ 가운데 띠를 Tesseract 로 똑바로 · 뒤집어 읽어 보고 훨씬 잘 읽히는 쪽 (거꾸로 = 180도)
#   ※ Tesseract OSD(방향 판단)는 한글 · 영어가 섞인 결과지에서 똑바른 사진도 180도로 봐서 안 씀
#   똑바른 사진은 그대로 지나감 (같은 그림을 돌려줌)
# ─────────────────────────────────────────────
def _text_bw(img, side=1000):
    """글자 = 1 인 작은 흑백 그림 (긴 변 side px) · 줄 방향 · 기울기 재기용"""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY) if img.ndim==3 else img
    k=side/max(g.shape); g=cv2.resize(g,None,fx=k,fy=k,interpolation=cv2.INTER_AREA)
    _,bw=cv2.threshold(g,0,1,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
    return bw.astype(np.float32)


def _line_score(bw, angle):
    """angle 만큼 돌렸을 때 가로줄이 얼마나 또렷한가 (줄마다 더한 값의 분산 · 클수록 글자 줄이 수평)"""
    h,w=bw.shape
    m=cv2.getRotationMatrix2D((w/2,h/2),angle,1)
    r=cv2.warpAffine(bw,m,(w,h),flags=cv2.INTER_NEAREST,borderValue=0)
    return float((r.sum(1)/w).var())   # 줄 길이(w)로 나눔 → 가로로 긴 그림이 저절로 유리하지 않게


def _skew(bw):
    """가장 또렷한 각도 (−15 ~ 15도 · 1도 간격으로 찾고 0.1도 간격으로 다듬음) → (각도, 점수)"""
    best=max(np.arange(-15,15.5,1.0),key=lambda a:_line_score(bw,a))
    fine=max(np.arange(best-1,best+1.05,0.1),key=lambda a:_line_score(bw,a))
    return float(fine),_line_score(bw,fine)


def _rotate(img, angle, expand=False):
    """angle 도 돌리기 · 빈 곳은 흰색
    expand=False (기울기 바로잡기): 크기 그대로 → 글자 크기가 그대로라 OCR 기준(A4 1588×2246)과 맞음
      (기운 종이는 원래 그림 안에 들어 있었으니 수평으로 돌려도 그림 안에 들어감)
    expand=True (시험용 · 기운 사진 만들기): 잘리지 않게 캔버스를 넓힘"""
    h,w=img.shape[:2]
    m=cv2.getRotationMatrix2D((w/2,h/2),angle,1); W,H=w,h
    if expand:
        c,s=abs(m[0,0]),abs(m[0,1]); W,H=int(h*s+w*c),int(h*c+w*s)
        m[0,2]+=W/2-w/2; m[1,2]+=H/2-h/2
    return cv2.warpAffine(img,m,(W,H),flags=cv2.INTER_CUBIC,borderValue=(255,255,255))


_SHEET_WORD=re.compile(r'^[<(]?\d{1,3}[.,]\d{1,2}$|^[a-zA-Z]\d{1,3}$')   # 수치(0.35 · <0.35) · 항목 코드(f1 · d2)


def _read_score(img):
    """가운데 띠(높이 25 ~ 55%)를 Tesseract 로 읽어 '결과지다운 글자'(수치 · 항목 코드) 개수 · Tesseract 가 없으면 None
    거꾸로 된 결과지에선 이런 모양이 거의 안 나옴 (그냥 '잘 읽힌 낱말'은 거꾸로여도 꽤 나와서 구분이 안 됐음)"""
    try:
        import pytesseract
    except ImportError:
        return None
    h,w=img.shape[:2]; band=img[int(h*.25):int(h*.55)]
    k=min(1,1800/max(band.shape[:2])); band=cv2.resize(band,None,fx=k,fy=k,interpolation=cv2.INTER_AREA)   # 줄이면 글자가 작아져 못 읽음 → 거의 원래 크기
    try:   # psm 11: 표처럼 흩어진 글자를 낱낱이 (psm 6 은 여러 칸 표에서 거의 못 읽었음 · 12/23 시험)
        d=pytesseract.image_to_data(band,lang='eng',config='--psm 11',output_type=pytesseract.Output.DICT)
    except Exception:
        return None
    return sum(1 for c,t in zip(d['conf'],d['text']) if float(c)>30 and _SHEET_WORD.match(t.strip()))


def _best_read(img):
    """똑바로 · 뒤집어 읽은 '결과지다운 글자' 중 많은 쪽 · Tesseract 가 없으면 None"""
    a,b=_read_score(img),_read_score(cv2.rotate(img,cv2.ROTATE_180))
    return None if a is None or b is None else max(a,b)


def _lying(img, strict=False):
    """① 확인 (12/28) · 가짜 결과지 새 양식에서 줄 방향만으로는 틀렸음
      - Class 막대 · 칸이 많은 양식(c1)은 똑바른데 누운 사진으로 봄 → 돌린 쪽이 덜 읽히면 안 돌림
      - 표 선이 많은 양식(a1 · c1 · d1)은 누운 사진인데 줄 방향 점수가 거의 같음 (strict: 돌린 쪽이 2배 · 5개 이상 많을 때만)
    Tesseract 가 없으면 예전처럼 줄 방향만 믿음 (strict 면 돌리지 않음)"""
    now=_best_read(img)
    turned=_best_read(cv2.rotate(img,cv2.ROTATE_90_CLOCKWISE))
    if now is None or turned is None:
        return not strict
    return turned>=max(now*2,now+5) if strict else turned>=now   # 같으면(흐려서 둘 다 0 등) 줄 방향을 믿고 돌림 (예전처럼)


def upright(img):
    """결과지를 똑바로 세우기 (위 설명 ① ~ ③) · 똑바르면 원본 그대로"""
    bw=_text_bw(img)
    a0,s0=_skew(bw)                                       # 지금 방향에서 가장 또렷한 각도
    a1,s1=_skew(np.ascontiguousarray(np.rot90(bw,-1)))    # 시계 방향 90도 돌린 방향
    out=img
    if s1>s0*1.3: lying=_lying(img)                       # ① 글자 줄이 세로 → 눕힌 사진 (12/28: 글자로 한 번 더 확인)
    elif s1>s0*0.6: lying=_lying(img,strict=True)         #   줄 방향이 애매함 (0.6 ~ 1.3배 · 표 선 · 칸이 많은 양식) → 글자가 훨씬 많이 읽힐 때만 (12/28)
    else: lying=False
    if lying:
        out=cv2.rotate(out,cv2.ROTATE_90_CLOCKWISE); a0=a1
    if abs(a0)>=0.3:                                      # ② 조금 기움 → 수평으로
        out=_rotate(out,a0)
    up,down=_read_score(out),_read_score(cv2.rotate(out,cv2.ROTATE_180))
    if up is not None and down is not None and down>=max(up*2,up+5):     # ③ 거꾸로 → 180도 (뒤집은 쪽이 훨씬 많을 때만)
        out=cv2.rotate(out,cv2.ROTATE_180)
    return out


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
