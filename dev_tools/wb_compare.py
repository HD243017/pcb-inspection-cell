# [2026-12-17 폴더 정리] 예전 실험 기록. 경로만 새 구조(paths.py)로 바꿨고 다시 돌려 보지는 않았음.
"""화이트밸런스(색온도)별 비교. 같은 보드를 조건 이름만 바꿔 찍은 뒤 숫자로 비교한다.

찍기 (live 에서 , . 키로 색온도를 바꾸고, 바꿀 때마다 프로그램을 다시 켜서 조건 이름을 맞춘다)
  python desk_inspect.py live --light case_white_wb4400 --defect wbtest
  python desk_inspect.py live --light case_white_wb5000 --defect wbtest
  ...
비교
  python wb_compare.py case_white_wb4400 case_white_wb5000 case_white_wb5600 [--bank case_white]

보는 숫자
  벽 B/R, B/G : 흰 케이스 벽(기판 밖의 밝고 채도 낮은 곳)의 파랑/빨강, 파랑/초록 비. 1.00 에 가까울수록 색이 중립
  외곽/라벨   : 볼록껍질 외곽 배율 / 라벨 배율. 1.00 이 정상. 검은 부품이 파랗게 찍혀 외곽에 들어가면 커진다
  검은부품 파랑% : 기판 안쪽에서 어두운(V<70) 픽셀 중 파란 마스크에 들어간 비율. 낮을수록 좋다
  ECC        : bank 기준 사진과의 정렬 점수(중앙값)
  선명도      : 기록된 sharpness 평균
"""
import csv
import sys

import cv2
import numpy as np

import os, sys  # noqa: E401
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import desk_inspect as di
import parts_inspect as pi
os.makedirs(paths.EVAL, exist_ok=True)
os.chdir(paths.EVAL)  # 출력(figs/ 등)은 data/eval/ 에


def measure(light, bank):
    rows = [r for r in csv.DictReader(open(di.RESULTS_CSV, encoding="utf-8-sig")) if r["light"] == light]
    b = pi.Bank(pi.bank_dir(bank), {}) if bank else None
    br, bg, ratio, dark_blue, ecc, sharp = [], [], [], [], [], []
    for r in rows:
        img = cv2.imread(r["file"])
        if img is None:
            continue
        row, geo = di.inspect(img)
        if geo["quad"] is None:
            continue
        h, w = img.shape[:2]
        board = np.zeros((h, w), np.uint8)
        cv2.fillPoly(board, [geo["quad"].astype(np.int32)], 255)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        out = cv2.dilate(board, np.ones((61, 61), np.uint8)) == 0
        wall = out & (hsv[..., 2] > 150) & (hsv[..., 1] < 60)
        if wall.sum() > 1000:
            m = img[wall].astype(np.float64).mean(axis=0)   # B, G, R
            br.append(m[0] / m[2]); bg.append(m[0] / m[1])
        if row["pxmm_label"] and row["pxmm_board"]:
            ratio.append(row["pxmm_board"] / row["pxmm_label"])
        blue = cv2.inRange(hsv, (di.BLUE_H[0], di.BLUE_S_MIN, di.BLUE_V_MIN), (di.BLUE_H[1], 255, 255)) > 0
        dark = (board > 0) & (hsv[..., 2] < 70)
        if dark.sum():
            dark_blue.append(100.0 * (blue & dark).sum() / dark.sum())
        if b is not None and geo["oriented"]:
            wp = di.warp_board(img, geo["quad"])
            ecc.append(pi.align(wp, b.golden, b.golden_mask)[2])
        if r["sharpness"]:
            sharp.append(float(r["sharpness"]))
    f = lambda v, fmt: format(np.mean(v), fmt) if v else "-"
    return {"n": len(rows), "벽 B/R": f(br, ".3f"), "벽 B/G": f(bg, ".3f"), "외곽/라벨": f(ratio, ".3f"),
            "검은부품 파랑%": f(dark_blue, ".1f"), "ECC": format(np.median(ecc), ".3f") if ecc else "-",
            "선명도": f(sharp, ".0f")}


if __name__ == "__main__":
    args = sys.argv[1:]
    bank = "case_white"
    if "--bank" in args:
        i = args.index("--bank")
        bank = args[i + 1]
        del args[i:i + 2]
    if not args:
        print(__doc__)
        sys.exit()
    res = [(L, measure(L, bank)) for L in args]
    keys = list(res[0][1].keys())
    print(f"{'조건':<24}" + "".join(f"{k:>14}" for k in keys))
    for L, m in res:
        print(f"{L:<24}" + "".join(f"{m[k]!s:>14}" for k in keys))
    print("벽 B/R·B/G 는 1.00 에 가까울수록, 외곽/라벨은 1.00 에 가까울수록, 검은부품 파랑%는 낮을수록 좋다")
