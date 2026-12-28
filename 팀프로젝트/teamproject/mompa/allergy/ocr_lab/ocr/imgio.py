"""그림 읽기 · 저장 (Windows 한글 경로용) — 코드: Claude / 기준값: 해당 없음 (12/28)

Windows 의 OpenCV 는 경로에 한글('팀프로젝트')이나 '①' 같은 글자가 있으면
cv2.imread 는 None 을 돌려주고 cv2.imwrite 는 말없이 실패한다.
→ 파일은 파이썬(numpy)으로 읽고 쓰고, OpenCV 는 바이트를 그림으로 바꾸는 일만 한다.
"""
from pathlib import Path

import cv2
import numpy as np


def imread_u(path, flags=cv2.IMREAD_COLOR):
    """cv2.imread 대신 · 못 읽으면 None (cv2.imread 와 같게)"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, flags) if data.size else None


def imwrite_u(path, img, params=()):
    """cv2.imwrite 대신 · 실패하면 IOError (말없이 넘어가지 않게)"""
    ok, buf = cv2.imencode(Path(path).suffix, img, list(params))
    if not ok:
        raise IOError(f'그림 저장 실패: {path}')
    buf.tofile(str(path))
    return True
