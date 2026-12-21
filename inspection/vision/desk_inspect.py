"""책상 검사 테스트 1단계: 기판 ID 판독 + 위치·각도 + 배율·밝기·반사 기록 (지그 없음, 흰 바닥)

실행 (cmd, venv 활성화 후)
  python desk_inspect.py live [카메라번호] [--light off|stand] [--defect none] [--expect 11] [--note 메모]
      --board 를 안 주면 읽은 ID로 PCB-xx 가 자동 기록된다 (여러 보드를 번갈아 찍을 때 편함)
      --bank 이름: 다른 조명에서 만든 bank 로 부품 검사 (기본은 --light 와 같은 이름)
  python desk_inspect.py run shots\\세션폴더\\*.png      저장한 원본을 다시 분석 (알고리즘 바꾼 뒤 재실행용)
  python desk_inspect.py summary                        desk_results.csv -> desk_summary.csv (항목별 성공률)

live 키
  space  현재 프레임 기록 (원본·정렬 이미지·표시 이미지 저장 + desk_results.csv 한 줄)
  l      조명 조건 표시 전환 off -> flash_top -> flash_side -> off (조명을 실제로 바꾼 뒤 누름)
  [ ]    수동 초점 -/+5     - =  노출 -/+1     , .  화이트밸런스 -/+200K     p  드라이버 설정 창
  w      현재 카메라 값을 cam_settings.json에 저장 (다음 실행부터 자동 적용)
  j      지금 지그에 놓인 기판의 외곽을 이 조건(--light)의 지그 위치(jig_<조건>.json)로 저장.
         저장 뒤로는 이 조건의 촬영·bank·eval 이 외곽을 찾지 않고 그 사각형으로 편다(지그 모드)
  q      종료

판정 기준 (임계값은 아래 상수에서 조정)
  id   : 0~11 범위 ID가 정확히 1개 읽히고, --expect를 줬으면 그 값과 같으면 성공
  pose : 파란 기판 외곽을 찾았고, 화면 가장자리에 닿지 않고, 가로세로비가 UNO와 ASPECT_TOL 이내면 성공
  각도는 라벨 기준과 외곽 기준 두 가지를 모두 기록한다. 두 값의 차이(라벨이 붙은 각도)가
  매번 같으면 둘 다 믿을 수 있다는 뜻이다. summary에서 그 표준편차를 낸다.

주의: 렌즈 보정값은 초점 294에서 구했으므로 여기서는 왜곡 보정 없이 원본 좌표로 잰다.
"""
import csv
import glob
import json
import math
import os
import sys
import time

import cv2
import numpy as np

import os, sys  # noqa: E401  프로젝트 루트(paths.py) 찾기
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import paths  # noqa: E402
from uno_cam_probe import PROPS, UNO_H, UNO_W, open_cam

# ---------------------------------------------------------------- 상수
ID_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
ID_RANGE = range(0, 12)          # PCB-00~11
LABEL_MM = 12.0                  # 라벨 마커 검은 테두리 한 변(mm)
FX = 2325.5                      # camera_calib.yaml 의 fx (거리 추정용)

BLUE_H = (90, 130)               # OpenCV HSV 색상(0~180) 중 UNO 솔더마스크 범위
BLUE_S_MIN, BLUE_V_MIN = 130, 40   # 채도 130: 검은 케이스(채도 약 100, 푸른 기)를 빼고 파란 기판만. 150 이면 책상 사진 2장이 외곽 실패 (11/26)
OUTLINE_ROBUST = False   # 시험만 함(12/7): 크기는 라벨 배율, 위치는 변 중앙값. 책상 ECC 0.83->0.38, 케이스 0.68->0.56 으로 나빠져 끔
OUTLINE_FIT = True       # 펴기 사각형: 크기 아는 UNO 판을 파란 마스크에 겹쳐 위치·각도 탐색(_fit_quad)
SCALE_TOL = (0.95, 1.07)        # 외곽 배율/라벨 배율 허용 범위. 정상 0.99~1.03, 케이스를 외곽으로 잡았을 때 1.11
ASPECT_TOL = 0.05                # 가로세로비 허용 오차(비율)
EDGE_MARGIN = 5                  # 화면 가장자리에서 이 px 이내면 잘린 것으로 봄
GLARE_V, GLARE_S = 245, 40       # 반사로 보는 픽셀: 밝기 >= V 이고 채도 <= S
WARP_PXMM = 20.0                 # 정렬 이미지 배율

LIGHTS = ["off", "flash_top", "flash_side"]   # l 키로 순서대로 바뀜 (off = 천장 조명만)

RESULTS_CSV = paths.data("desk_results.csv")
SUMMARY_CSV = paths.eval_out("desk_summary.csv")
SETTINGS_JSON = paths.config("cam_settings.json")

FIELDS = ["time", "file", "board", "light", "defect", "note", "expect",
          "id_ok", "id", "id_fail", "n_ids", "n_rejected", "label_side_px", "pxmm_label",
          "angle_label", "pose_ok", "pose_fail", "angle_board", "angle_diff",
          "board_long_px", "board_short_px", "aspect", "pxmm_board", "est_dist_mm",
          "touches_edge", "bright_board", "bright_bg", "glare_pct", "sharpness",
          "focus", "exposure"]


# ---------------------------------------------------------------- 검사 함수
def _ang(v):
    """이미지 좌표(y 아래) 벡터의 각도, (-180, 180]"""
    return math.degrees(math.atan2(v[1], v[0]))


def _wrap(a, period=360.0):
    return (a + period / 2) % period - period / 2


def read_id(gray, expect=None):
    """ArUco 라벨 판독. 판정과 근거 수치를 함께 반환."""
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    det = cv2.aruco.ArucoDetector(ID_DICT, params)
    corners, ids, rejected = det.detectMarkers(gray)
    found = []
    if ids is not None:
        for c, i in zip(corners, ids.flatten()):
            if int(i) in ID_RANGE:
                found.append((int(i), c.reshape(4, 2)))
    r = {"n_ids": len(found), "n_rejected": len(rejected), "id": "", "corners": None,
         "label_side_px": "", "pxmm_label": "", "angle_label": "", "id_fail": ""}
    if len(found) == 1:
        i, c = found[0]
        sides = [np.linalg.norm(c[(k + 1) % 4] - c[k]) for k in range(4)]
        r.update(id=i, corners=c, label_side_px=float(np.mean(sides)),
                 pxmm_label=float(np.mean(sides)) / LABEL_MM, angle_label=_ang(c[1] - c[0]))
        if expect is not None and i != expect:
            r["id_fail"] = "wrong_id"
    else:
        r["id_fail"] = "not_found" if not found else "multiple"
    r["id_ok"] = r["id_fail"] == ""
    return r


def find_board(img, label_corners=None, fit=True):
    """흰 바닥 위 파란 기판 외곽(minAreaRect). label이 있으면 그 위치로 180° 방향을 정한다.
    기준 방향: USB 잭이 왼쪽, 라벨이 오른쪽 절반 (현재 라벨을 붙인 위치 기준)."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (BLUE_H[0], BLUE_S_MIN, BLUE_V_MIN), (BLUE_H[1], 255, 255))
    k = max(3, int(min(h, w) * 0.01)) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k * 3, k * 3), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    r = {"pose_ok": False, "pose_fail": "", "angle_board": "", "board_long_px": "", "board_short_px": "",
         "aspect": "", "pxmm_board": "", "pxmm_quad": "", "touches_edge": "", "hull": None, "quad": None, "oriented": False}
    if not cnts:
        r["pose_fail"] = "no_outline"
        return r
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < 0.05 * h * w:
        r["pose_fail"] = "no_outline"
        return r
    hull = cv2.convexHull(c)
    (cx, cy), (rw, rh), _ = cv2.minAreaRect(hull)
    box = cv2.boxPoints(cv2.minAreaRect(hull))
    e0, e1 = box[1] - box[0], box[2] - box[1]
    ux = e0 if np.linalg.norm(e0) >= np.linalg.norm(e1) else e1
    L, S = max(rw, rh), min(rw, rh)
    ux = ux / np.linalg.norm(ux)
    if ux[0] < 0:
        ux = -ux
    ctr = np.array([cx, cy])
    if label_corners is not None:
        if np.dot(label_corners.mean(axis=0) - ctr, ux) < 0:
            ux = -ux
        r["oriented"] = True
    uy = np.array([-ux[1], ux[0]])
    quad = np.array([ctr - ux * L / 2 - uy * S / 2, ctr + ux * L / 2 - uy * S / 2,
                     ctr + ux * L / 2 + uy * S / 2, ctr - ux * L / 2 + uy * S / 2], np.float32)
    pxmm_quad = L / UNO_W
    if label_corners is not None and OUTLINE_ROBUST:
        # 볼록껍질은 가장 바깥 점을 따라가서, 기판 밖으로 튀어나온 DC 잭·ICSP 핀이 마스크에 들어가면
        # 외곽이 통째로 커지고 밀린다(흰 케이스: 검은 부품이 반사광으로 파랗게 찍혀 +1.7%).
        # 크기는 라벨로 잰 배율 x UNO 치수로 정하고, 위치는 기판 가운데 60% 구간의 줄마다 잰 끝점의 중앙값으로 정한다.
        filled = np.zeros((h, w), np.uint8)
        cv2.drawContours(filled, [c], -1, 255, -1)
        side = float(np.mean([np.linalg.norm(label_corners[(k + 1) % 4] - label_corners[k]) for k in range(4)]))
        q2 = _robust_quad(filled, ctr, ux, uy, L, S, side / LABEL_MM)
        if q2 is not None:
            quad, pxmm_quad = q2, side / LABEL_MM
    if label_corners is not None and OUTLINE_FIT and fit:
        # 크기·모양을 아는 UNO 판을 파란 마스크에 가장 잘 겹치게 놓는다(_fit_quad). 볼록껍질 결과는 출발점으로만 쓴다
        side = float(np.mean([np.linalg.norm(label_corners[(k + 1) % 4] - label_corners[k]) for k in range(4)]))
        quad, r["fit_score"] = _fit_quad(mask, ctr, ux, side / LABEL_MM)
        pxmm_quad = side / LABEL_MM
    x, y, bw, bh = cv2.boundingRect(hull)
    touches = x <= EDGE_MARGIN or y <= EDGE_MARGIN or x + bw >= w - EDGE_MARGIN or y + bh >= h - EDGE_MARGIN
    aspect = L / S
    r.update(angle_board=_ang(ux), board_long_px=float(L), board_short_px=float(S), aspect=float(aspect),
             pxmm_board=float(L / UNO_W), pxmm_quad=float(pxmm_quad), touches_edge=bool(touches), hull=hull, quad=quad)
    ref = UNO_W / UNO_H
    if touches:
        r["pose_fail"] = "cut_off"
    elif abs(aspect / ref - 1) > ASPECT_TOL:
        r["pose_fail"] = "bad_aspect"
    r["pose_ok"] = r["pose_fail"] == ""
    return r


def _edge_medians(filled, ctr, u, v, span_v, half_len):
    """u 방향으로 그은 선들(v 방향 가운데 60% 구간)에서 마스크의 첫·끝 점 위치(중앙에서 u 방향 거리)의 중앙값"""
    h, w = filled.shape
    lo, hi = [], []
    t = np.arange(-half_len, half_len)
    for off in np.linspace(-0.3 * span_v, 0.3 * span_v, 41):
        pts = ctr + np.outer(t, u) + off * v
        xs, ys = np.round(pts[:, 0]).astype(int), np.round(pts[:, 1]).astype(int)
        ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        on = np.zeros(len(t), bool)
        on[ok] = filled[ys[ok], xs[ok]] > 0
        idx = np.flatnonzero(on)
        if idx.size:
            lo.append(t[idx[0]])
            hi.append(t[idx[-1]])
    if len(lo) < 10:
        return None
    return float(np.median(lo)), float(np.median(hi))


def _robust_quad(filled, ctr, ux, uy, L, S, pxmm_label):
    a = _edge_medians(filled, ctr, ux, uy, S, int(0.7 * L))
    b = _edge_medians(filled, ctr, uy, ux, L, int(0.7 * S))
    if a is None or b is None:
        return None
    c2 = ctr + ux * (a[0] + a[1]) / 2 + uy * (b[0] + b[1]) / 2
    Lt, St = UNO_W * pxmm_label, UNO_H * pxmm_label
    return np.array([c2 - ux * Lt / 2 - uy * St / 2, c2 + ux * Lt / 2 - uy * St / 2,
                     c2 + ux * Lt / 2 + uy * St / 2, c2 - ux * Lt / 2 + uy * St / 2], np.float32)


FIT_DS = 4               # 모양 맞추기는 1/4 크기 마스크에서 한다
FIT_R = 2.0              # 맞추기용 기판 판 해상도(px/mm)
FIT_BAND_MM = 4.0        # 판 바로 바깥에서 "파랑이 없어야 하는" 띠 폭


def _fit_score(maskf, c, ux, pxl, inside, band):
    """판(크기 고정)을 중심 c, 방향 ux 로 놓았을 때: 판 안 파랑 비율 - 바깥 띠 파랑 비율"""
    uy = np.array([-ux[1], ux[0]])
    W, H = inside.shape[1], inside.shape[0]
    k = pxl / FIT_R                       # 판 1px -> 사진(작은) px
    # 판 좌표 (u, v) -> 사진 좌표: c + ux*(u - W/2)*k + uy*(v - H/2)*k
    M = np.array([[ux[0] * k, uy[0] * k, c[0] - (ux[0] * W / 2 + uy[0] * H / 2) * k],
                  [ux[1] * k, uy[1] * k, c[1] - (ux[1] * W / 2 + uy[1] * H / 2) * k]], np.float32)
    s = cv2.warpAffine(maskf, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=0)
    return float(s[inside].mean() - s[band].mean())


def _fit_quad(mask, ctr, ux, pxmm_label):
    """크기·모양을 아는 UNO 판을 파란 마스크에 가장 잘 겹치게 놓는다(위치·각도 탐색).
    튀어나온 잭·핀이나 파랗게 찍힌 검은 부품은 판 일부에만 걸려서 결과를 거의 못 움직인다."""
    small = cv2.resize(mask, None, fx=1 / FIT_DS, fy=1 / FIT_DS, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    small = cv2.GaussianBlur(small, (0, 0), 1.0)
    pxl = pxmm_label / FIT_DS
    m = FIT_BAND_MM
    W, H = int((UNO_W + 2 * m) * FIT_R), int((UNO_H + 2 * m) * FIT_R)
    inside = np.zeros((H, W), bool)
    inside[int(m * FIT_R):int((m + UNO_H) * FIT_R), int(m * FIT_R):int((m + UNO_W) * FIT_R)] = True
    band = ~inside
    c0, a0 = np.asarray(ctr, float) / FIT_DS, np.arctan2(ux[1], ux[0])
    best = (-9, c0, a0)
    for step_mm, rng_mm, step_deg, rng_deg in ((0.5, 4.0, 0.5, 2.0), (0.1, 0.5, 0.1, 0.5)):
        cb, ab = best[1], best[2]
        offs = np.arange(-rng_mm, rng_mm + 1e-6, step_mm) * pxl
        angs = np.radians(np.arange(-rng_deg, rng_deg + 1e-6, step_deg)) + ab
        for a in angs:
            u = np.array([np.cos(a), np.sin(a)])
            for dx in offs:
                for dy in offs:
                    c = cb + np.array([dx, dy])
                    sc = _fit_score(small, c, u, pxl, inside, band)
                    if sc > best[0]:
                        best = (sc, c, a)
    sc, c, a = best
    u = np.array([np.cos(a), np.sin(a)])
    v = np.array([-u[1], u[0]])
    c = c * FIT_DS
    Lt, St = UNO_W * pxmm_label, UNO_H * pxmm_label
    quad = np.array([c - u * Lt / 2 - v * St / 2, c + u * Lt / 2 - v * St / 2,
                     c + u * Lt / 2 + v * St / 2, c - u * Lt / 2 + v * St / 2], np.float32)
    return quad, sc


def _scale_quad(q, k):
    c = q.mean(axis=0)
    return ((q - c) * k + c).astype(np.int32)


def label_paper_mask(hsv, corners):
    """마커를 둘러싼 흰 라벨 종이 영역. 마커 바로 바깥(흰 여백) 밝기를 기준으로
    채도가 낮고 밝은 픽셀 중 그 여백과 이어진 덩어리를 종이로 본다.
    종이가 기판 밖으로 번지면(면적이 마커의 8배 초과) 2.2배 사각형으로 대신한다."""
    h, w = hsv.shape[:2]
    side = float(np.mean([np.linalg.norm(corners[(k + 1) % 4] - corners[k]) for k in range(4)]))
    ring = np.zeros((h, w), np.uint8)
    cv2.fillPoly(ring, [_scale_quad(corners, 1.25)], 255)
    cv2.fillPoly(ring, [_scale_quad(corners, 1.08)], 0)
    v_ref = float(np.median(hsv[..., 2][ring > 0])) if (ring > 0).any() else 255.0
    white = cv2.inRange(hsv, (0, 0, int(0.7 * v_ref)), (180, 70, 255))
    marker = np.zeros((h, w), np.uint8)
    cv2.fillPoly(marker, [_scale_quad(corners, 1.08)], 255)
    white = cv2.bitwise_or(white, marker)
    ko = max(3, int(side * 0.08)) | 1   # 얇은 흰 실크 선으로 이어진 부분을 끊는다
    white = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((ko, ko), np.uint8))
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, lab = cv2.connectedComponents(white)
    keep = np.unique(lab[(ring > 0) & (white > 0)])
    keep = keep[keep > 0]
    paper = np.isin(lab, keep).astype(np.uint8) * 255
    if (paper > 0).sum() > 8 * side * side or not keep.size:
        paper = np.zeros((h, w), np.uint8)
        cv2.fillPoly(paper, [_scale_quad(corners, 2.2)], 255)
    k = max(3, int(side * 0.05)) | 1
    return cv2.dilate(paper, np.ones((k, k), np.uint8))


def photometry(img, hull, label_corners):
    """밝기·반사·선명도. 반사 비율은 기판 영역에서 흰 라벨을 뺀 부분 기준."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    r = {"bright_board": "", "bright_bg": "", "glare_pct": "", "sharpness": "", "glare_mask": None}
    if hull is None:
        r["bright_bg"] = float(gray.mean())
        return r
    board = np.zeros((h, w), np.uint8)
    cv2.fillPoly(board, [hull.reshape(-1, 2).astype(np.int32)], 255)
    bg = cv2.bitwise_not(cv2.dilate(board, np.ones((31, 31), np.uint8)))
    roi = board.copy()
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    if label_corners is not None:
        roi[label_paper_mask(hsv, label_corners) > 0] = 0
    glare = cv2.inRange(hsv, (0, 0, GLARE_V), (180, GLARE_S, 255))
    glare = cv2.bitwise_and(glare, roi)
    x, y, bw, bh = cv2.boundingRect(hull)
    r.update(bright_board=float(gray[board > 0].mean()),
             bright_bg=float(gray[bg > 0].mean()) if (bg > 0).any() else "",
             glare_pct=100.0 * float((glare > 0).sum()) / max(1, int((roi > 0).sum())),
             sharpness=float(cv2.Laplacian(gray[y:y + bh, x:x + bw], cv2.CV_64F).var()),
             glare_mask=glare)
    return r


def warp_board(img, quad):
    W, H = int(round(UNO_W * WARP_PXMM)), int(round(UNO_H * WARP_PXMM))
    dst = np.array([[0, 0], [W, 0], [W, H], [0, H]], np.float32)
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(quad, dst), (W, H))


# ---------------------------------------------------------------- 지그 모드 (고정 위치)
# 조건(--light) 이름마다 jig_<조건>.json 이 있으면 외곽을 찾지 않고 저장된 사각형으로 편다.
# live 에서 j 키로 저장한다. 로봇이 놓을 때 생기는 1~2mm 차이는 뒤의 ECC 정렬이 흡수한다.
JIG = {"light": None, "quad": None, "size": None}
JIG_MIN_BLUE = 0.20      # 고정 사각형 안 파란 비율이 이 이상이면 "기판 있음". 12/7 실측: 정상 기판 0.33~(중앙 0.51), 빈 자리 0.10


def jig_path(light):
    return paths.config(f"jig_{light}.json")


def use_jig(light):
    """조건 이름에 맞는 지그 사각형을 불러온다(없으면 지그 모드 꺼짐). 같은 조건이면 다시 읽지 않는다."""
    if JIG["light"] == light:
        return JIG["quad"] is not None
    JIG.update(light=light, quad=None, size=None)
    p = jig_path(light)
    if light and os.path.exists(p):
        with open(p, encoding="utf-8") as fp:
            j = json.load(fp)
        JIG.update(quad=np.array(j["quad"], np.float32), size=tuple(j["size"]))
        print(f"[지그 모드] {p} 의 고정 사각형으로 편다 (저장 {j.get('time', '')})")
    return JIG["quad"] is not None


def save_jig(light, quad, shape, src=""):
    with open(jig_path(light), "w", encoding="utf-8") as fp:
        json.dump({"quad": np.asarray(quad).tolist(), "size": [shape[1], shape[0]], "src": src,
                   "time": time.strftime("%Y-%m-%d %H:%M:%S")}, fp, indent=1)
    JIG.update(light=None)          # 다음 use_jig 에서 다시 읽게
    print("지그 위치 저장:", jig_path(light))


def jig_board(img, label_corners):
    """고정 사각형을 그대로 외곽으로 쓴다. 기판이 들어 있는지, 거꾸로 들어갔는지만 확인한다."""
    h, w = img.shape[:2]
    quad = JIG["quad"] * np.array([w / JIG["size"][0], h / JIG["size"][1]], np.float32)
    e0, e1 = quad[1] - quad[0], quad[3] - quad[0]
    L, S = float(np.linalg.norm(e0)), float(np.linalg.norm(e1))
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    blue = cv2.inRange(hsv, (BLUE_H[0], BLUE_S_MIN, BLUE_V_MIN), (BLUE_H[1], 255, 255))
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [quad.astype(np.int32)], 255)
    frac = float((blue[inside > 0] > 0).mean())
    r = {"pose_ok": True, "pose_fail": "", "angle_board": _ang(e0), "board_long_px": L, "board_short_px": S,
         "aspect": L / S, "pxmm_board": L / UNO_W, "pxmm_quad": L / UNO_W, "touches_edge": False,
         "hull": quad.reshape(-1, 1, 2), "quad": quad, "oriented": True, "jig_blue": frac}
    if frac < JIG_MIN_BLUE:
        r["pose_fail"] = "no_board"
    elif label_corners is not None:
        c = label_corners.mean(axis=0)
        u = e0 / L
        if cv2.pointPolygonTest(quad.reshape(-1, 1, 2), (float(c[0]), float(c[1])), False) < 0:
            r["pose_fail"] = "label_outside"
        elif np.dot(c - quad.mean(axis=0), u) < 0:
            r["pose_fail"] = "reversed_in_jig"      # 라벨이 USB 쪽(왼쪽)에 있음 = 기판이 180° 돌아 들어감
    r["pose_ok"] = r["pose_fail"] == ""
    return r


def inspect(img, expect=None, fit=True, photo=True):
    """한 장 분석. CSV에 들어갈 수치(dict)와 그림용 데이터를 반환.
    지그 모드(use_jig 로 켜짐)면 외곽을 찾지 않고 고정 사각형을 쓴다.
    photo=False: 밝기·반사·선명도(기록용, 판정에 안 씀, 약 55ms)를 건너뛴다. 값은 "" 로 둔다."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    rid = read_id(gray, expect)
    rb = jig_board(img, rid["corners"]) if JIG["quad"] is not None else find_board(img, rid["corners"], fit)
    rp = photometry(img, rb["hull"], rid["corners"]) if photo else \
        {"bright_board": "", "bright_bg": "", "glare_pct": "", "sharpness": "", "glare_mask": None}
    row = {k: v for d in (rid, rb, rp) for k, v in d.items()
           if k not in ("corners", "hull", "quad", "glare_mask", "oriented")}
    if rid["angle_label"] != "" and rb["angle_board"] != "":
        row["angle_diff"] = _wrap(rid["angle_label"] - rb["angle_board"])
    if rb["pose_ok"] and rid["pxmm_label"] != "":
        # 외곽을 기판이 아닌 다른 것(검은 케이스 등)으로 잡으면 외곽 배율이 라벨 배율과 어긋난다
        k = rb["pxmm_board"] / rid["pxmm_label"]
        if not SCALE_TOL[0] <= k <= SCALE_TOL[1]:
            row["pose_ok"], row["pose_fail"] = False, "scale_mismatch"
    pxmm = rb["pxmm_board"] if row["pose_ok"] else rid["pxmm_label"]
    row["est_dist_mm"] = FX / pxmm if pxmm else ""
    return row, {"corners": rid["corners"], "hull": rb["hull"], "quad": rb["quad"],
                 "oriented": rb["oriented"], "glare": rp["glare_mask"]}


def draw(img, row, geo, extra=()):
    view = img.copy()
    s = img.shape[1] / 1280.0
    t = max(1, int(round(2 * s)))
    if geo["glare"] is not None:
        view[geo["glare"] > 0] = (0, 0, 255)
    if geo["hull"] is not None:
        cv2.polylines(view, [geo["hull"].astype(np.int32)], True, (0, 255, 255), t)
    if geo["quad"] is not None:
        q = geo["quad"].astype(np.int32)
        cv2.polylines(view, [q], True, (0, 255, 0) if row["pose_ok"] else (0, 0, 255), t)
        if geo["oriented"]:
            cv2.circle(view, tuple(int(v) for v in q[0]), int(8 * s), (255, 0, 255), -1)  # 기판 좌상단(USB 쪽)
    if geo["corners"] is not None:
        cv2.polylines(view, [geo["corners"].astype(np.int32)], True, (255, 0, 0), t)

    def f(v, fmt):
        return format(v, fmt) if v != "" else "-"
    lines = [f"ID {row['id'] if row['id_ok'] else 'FAIL ' + row['id_fail']}  "
             f"POSE {'OK' if row['pose_ok'] else 'FAIL ' + row['pose_fail']}",
             f"ang label {f(row['angle_label'], '.2f')}  board {f(row['angle_board'], '.2f')}  "
             f"diff {f(row.get('angle_diff', ''), '.2f')}",
             f"px/mm label {f(row['pxmm_label'], '.2f')}  board {f(row['pxmm_board'], '.2f')}  "
             f"aspect {f(row['aspect'], '.3f')}  dist~{f(row['est_dist_mm'], '.0f')}mm",
             f"bright board {f(row['bright_board'], '.0f')} bg {f(row['bright_bg'], '.0f')}  "
             f"glare {f(row['glare_pct'], '.2f')}%  sharp {f(row['sharpness'], '.0f')}"] + list(extra)
    for i, ln in enumerate(lines):
        p = (int(10 * s), int((28 + 26 * i) * s))
        cv2.putText(view, ln, p, cv2.FONT_HERSHEY_SIMPLEX, 0.65 * s, (255, 255, 255), 4 * t)
        cv2.putText(view, ln, p, cv2.FONT_HERSHEY_SIMPLEX, 0.65 * s, (0, 0, 0), t)
    return view


# ---------------------------------------------------------------- 카메라 설정
def apply_settings(cap, path=SETTINGS_JSON):
    """cam_settings.json 값을 수동 모드로 적용하고 다시 읽어서 보여준다."""
    if not os.path.exists(path):
        print(f"{path} 없음: 자동 설정 상태로 시작합니다. 맞춘 뒤 w 로 저장하세요.")
        return
    with open(path, encoding="utf-8") as fp:
        s = json.load(fp)
    manual_ae = 1 if sys.platform.startswith("linux") else 0.25
    steps = [("autofocus", cv2.CAP_PROP_AUTOFOCUS, 0), ("focus", cv2.CAP_PROP_FOCUS, s.get("focus")),
             ("auto_exposure", cv2.CAP_PROP_AUTO_EXPOSURE, manual_ae),
             ("exposure", cv2.CAP_PROP_EXPOSURE, s.get("exposure")),
             ("auto_wb", cv2.CAP_PROP_AUTO_WB, 0), ("wb_temperature", cv2.CAP_PROP_WB_TEMPERATURE, s.get("wb_temperature"))]
    print("[cam_settings.json 적용]")
    for name, pid, v in steps:
        if v is None:
            continue
        ok = cap.set(pid, v)
        print(f"  {name:<15} set {v:<8} {'ok' if ok else 'FAIL'}  읽은 값 {cap.get(pid)}")


def save_settings(cap, path=SETTINGS_JSON):
    vals = {n: cap.get(pid) for n, pid in PROPS.items()}
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(vals, fp, indent=2)
    print("저장:", path, vals)


def append_row(row, path=RESULTS_CSV):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            wr.writeheader()
        wr.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()})


# ---------------------------------------------------------------- 모드
def parse_opts(argv):
    o = {"light": "off", "defect": "none", "board": None, "expect": None, "note": "", "bank": None, "noid": None}
    rest, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and a[2:] in o and i + 1 < len(argv):
            o[a[2:]] = argv[i + 1]
            i += 2
        else:
            rest.append(a)
            i += 1
    if o["expect"] is not None:
        o["expect"] = int(o["expect"])
    return o, rest


def live(index, o):
    cap = open_cam(index)
    for _ in range(5):
        cap.read()
    apply_settings(cap)
    use_jig(o["light"])
    focus, expo = cap.get(cv2.CAP_PROP_FOCUS), cap.get(cv2.CAP_PROP_EXPOSURE)
    wb = cap.get(cv2.CAP_PROP_WB_TEMPERATURE)
    session = os.path.join(paths.SHOTS, time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(session, exist_ok=True)
    print(f"세션 폴더: {session}   조건: {o}")
    n = 0
    win = "desk_inspect"
    while True:
        ok, frame = cap.read()
        if not ok:
            print("프레임 읽기 실패")
            break
        small = cv2.resize(frame, (frame.shape[1] // 2, frame.shape[0] // 2), interpolation=cv2.INTER_AREA)
        row, geo = inspect(small, o["expect"], fit=False)   # 미리보기는 모양 맞춤 생략(0.36초 -> 0.03초). 저장할 때는 원본으로 다시 맞춤
        view = draw(small, row, geo, [f"light {o['light']}  defect {o['defect']}  saved {n}  "
                                      f"focus {focus:.0f} exp {expo:.0f} wb {wb:.0f}K   (live=1/2 res)"])
        cv2.imshow(win, view)
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("q"), 27):
            break
        elif k == ord(" "):
            row, geo = inspect(frame, o["expect"])   # 저장은 원본 해상도로 다시 분석
            stamp = time.strftime("%H%M%S") + f"_{n:03d}"
            raw = os.path.join(session, f"{stamp}_raw.png")
            cv2.imwrite(raw, frame)
            cv2.imwrite(raw.replace("_raw.png", "_view.jpg"), cv2.resize(draw(frame, row, geo), (1280, 720)))
            if geo["quad"] is not None and geo["oriented"]:
                cv2.imwrite(raw.replace("_raw.png", "_warp.png"), warp_board(frame, geo["quad"]))
            board = o["board"] or (f"PCB-{row['id']:02d}" if row["id_ok"] else "unknown")
            row.update(time=time.strftime("%Y-%m-%d %H:%M:%S"), file=paths.rel_data(raw), board=board, light=o["light"],
                       defect=o["defect"], note=o["note"], expect=o["expect"] if o["expect"] is not None else "",
                       focus=cap.get(cv2.CAP_PROP_FOCUS), exposure=cap.get(cv2.CAP_PROP_EXPOSURE))
            append_row(row)
            n += 1
            print(f"[{n}] {raw}  id={row['id'] if row['id_ok'] else row['id_fail']}  "
                  f"pose={'OK' if row['pose_ok'] else row['pose_fail']}  glare={row['glare_pct']}")
            import parts_inspect   # golden_<조명>.png 가 있으면 부품·칩 방향 검사도 기록
            pv = parts_inspect.check_and_log(frame, {**o, "board": board}, raw)
            if pv is not None:
                cv2.imshow("parts", cv2.resize(pv, (pv.shape[1] * 2 // 3, pv.shape[0] * 2 // 3)))
            elif not (os.path.exists(os.path.join(parts_inspect.bank_dir(o['bank'] or o['light']), "index.csv"))
                      or os.path.exists(parts_inspect.golden_path(o["light"]))):
                print(f"    (부품 검사 생략: {parts_inspect.bank_dir(o['bank'] or o['light'])} 또는 "
                      f"{parts_inspect.golden_path(o['light'])} 없음)")
        elif k == ord("l"):
            lights = LIGHTS if o["light"] in LIGHTS else LIGHTS + [o["light"]]
            o["light"] = lights[(lights.index(o["light"]) + 1) % len(lights)]
            print("조명 조건:", o["light"])
            use_jig(o["light"])
        elif k in (ord("["), ord("]")):
            cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            focus += -5 if k == ord("[") else 5
            cap.set(cv2.CAP_PROP_FOCUS, focus)
            print("focus", focus)
        elif k in (ord(","), ord(".")):
            cap.set(cv2.CAP_PROP_AUTO_WB, 0)
            wb += -200 if k == ord(",") else 200
            cap.set(cv2.CAP_PROP_WB_TEMPERATURE, wb)
            wb = cap.get(cv2.CAP_PROP_WB_TEMPERATURE)
            print("wb_temperature", wb)
        elif k in (ord("-"), ord("=")):
            if sys.platform.startswith("linux"):     # V4L2: 100us 단위 정수 -> 한 번에 약 25%씩
                expo = max(1, round(expo * (0.8 if k == ord("-") else 1.25)))
            else:                                    # 윈도우 DSHOW: 2의 거듭제곱(-4 = 1/16초)
                expo += -1 if k == ord("-") else 1
            cap.set(cv2.CAP_PROP_EXPOSURE, expo)
            print("exposure", expo)
        elif k == ord("p"):
            cap.set(cv2.CAP_PROP_SETTINGS, 1)
        elif k == ord("w"):
            save_settings(cap)
        elif k == ord("j"):
            saved = JIG["quad"]
            JIG["quad"] = None                       # 지그 위치는 평소 방식(외곽 + 모양 맞춤)으로 원본에서 잰다
            rj, gj = inspect(frame, o["expect"])
            if gj["quad"] is not None and gj["oriented"] and rj["pose_ok"]:
                save_jig(o["light"], gj["quad"], frame.shape, "live")
                use_jig(o["light"])
            else:
                JIG["quad"] = saved
                print(f"지그 위치 저장 실패: id={rj['id'] if rj['id_ok'] else rj['id_fail']} pose={rj['pose_fail'] or 'OK'}")
        if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
            break
    cap.release()
    cv2.destroyAllWindows()


def rerun(paths, o, out="rerun_results.csv"):
    files = [f for p in paths for f in (glob.glob(p) or [p])]
    if os.path.exists(out):
        os.remove(out)
    for f in files:
        img = cv2.imread(f)
        if img is None:
            print("읽기 실패:", f)
            continue
        row, geo = inspect(img, o["expect"])
        row.update(file=f, expect=o["expect"] if o["expect"] is not None else "")
        append_row(row, out)
        cv2.imwrite(os.path.splitext(f)[0] + "_rerun.jpg", draw(img, row, geo))
        print(f"{f}: id={row['id'] if row['id_ok'] else row['id_fail']} pose={'OK' if row['pose_ok'] else row['pose_fail']} "
              f"ang_diff={row.get('angle_diff', '')} pxmm(label/board)={row['pxmm_label']}/{row['pxmm_board']} "
              f"glare%={row['glare_pct']}")
    print("저장:", out)


def summary(path=RESULTS_CSV, out=SUMMARY_CSV):
    with open(path, encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    groups = {}
    for r in rows:
        groups.setdefault(f"light={r['light']} defect={r['defect']} board={r['board']}", []).append(r)
    res = []
    for cond, rs in sorted(groups.items()):
        for item, okk, failk in (("id", "id_ok", "id_fail"), ("pose", "pose_ok", "pose_fail")):
            succ = sum(r[okk] == "True" for r in rs)
            fails = {}
            for r in rs:
                if r[okk] != "True":
                    fails[r[failk]] = fails.get(r[failk], 0) + 1
            res.append({"항목": item, "조건": cond, "시도 수": len(rs), "성공 수": succ,
                        "실패 원인": " ".join(f"{k}:{v}" for k, v in fails.items())})
        diffs = [float(r["angle_diff"]) for r in rs if r.get("angle_diff")]
        pl = [float(r["pxmm_label"]) for r in rs if r["pxmm_label"]]
        pb = [float(r["pxmm_board"]) for r in rs if r["pxmm_board"] and r["pose_ok"] == "True"]
        gl = [float(r["glare_pct"]) for r in rs if r["glare_pct"]]
        res.append({"항목": "angle_diff 표준편차(도)", "조건": cond, "시도 수": len(diffs),
                    "성공 수": f"{np.std(diffs):.3f}" if diffs else "", "실패 원인":
                    f"mean {np.mean(diffs):.2f}" if diffs else ""})
        res.append({"항목": "px/mm label/board", "조건": cond, "시도 수": len(pl),
                    "성공 수": f"{np.mean(pl):.2f}±{np.std(pl):.2f} / " + (f"{np.mean(pb):.2f}±{np.std(pb):.2f}" if pb else "-")
                    if pl else "", "실패 원인": f"glare% mean {np.mean(gl):.2f} max {np.max(gl):.2f}" if gl else ""})
    with open(out, "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=["항목", "조건", "시도 수", "성공 수", "실패 원인"])
        wr.writeheader()
        wr.writerows(res)
    for r in res:
        print(f"{r['항목']:<24} {r['조건']:<40} {r['시도 수']:>4} {r['성공 수']:>14}  {r['실패 원인']}")
    print("저장:", out)


if __name__ == "__main__":
    opts, args = parse_opts(sys.argv[1:])
    cmd = args[0] if args else ""
    if cmd == "live":
        live(int(args[1]) if len(args) > 1 else 0, opts)
    elif cmd == "setjig" and len(args) > 1:
        # 저장된 사진 한 장으로 지그 위치 저장: python desk_inspect.py setjig --light 조건 사진_raw.png
        im = cv2.imread(args[1])
        rj, gj = inspect(im)
        if gj["quad"] is not None and gj["oriented"] and rj["pose_ok"]:
            save_jig(opts["light"], gj["quad"], im.shape, args[1])
        else:
            print("외곽을 못 잡아 저장하지 않음:", rj["pose_fail"] or rj["id_fail"])
    elif cmd == "run" and len(args) > 1:
        rerun(args[1:], opts)
    elif cmd == "summary":
        summary()
    else:
        print(__doc__)
