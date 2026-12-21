# [2026-12-17 폴더 정리] 예전 실험 기록. 경로만 새 구조(paths.py)로 바꿨고 다시 돌려 보지는 않았음.
"""이상 지도 실험 (12/8): 전체 하나의 임계값 대신 '자리별 정상 최대'(픽셀마다 정상 사진들의 최대 차이)를 임계로 쓰면
얇은 상처가 잡히는지, 정상 오검출은 어떤지. bank_jigcase, 보드 하나 빼고 계산(leave-one-board-out).
python anom_pixthr_test.py -> figs\\5_scratch_pixthr.png, 화면에 표"""
import os, json
import cv2, numpy as np
import os, sys  # noqa: E401
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import parts_inspect as pi, desk_inspect as di
import explain_figs as ef
os.makedirs(paths.EVAL, exist_ok=True)
os.chdir(paths.EVAL)  # 출력(figs/ 등)은 data/eval/ 에

K, ADD = 1.3, 4.0            # 이상 = 차이 > 자리별 정상 최대 x K + ADD
MIN_AREA_MM2 = 0.3

bank = pi.load_bank("jigcase", pi.load_rois())
n = len(bank.index)
imgs = [cv2.imread(os.path.join(bank.dir, r["file"])) for r in bank.index]
boards = bank.boards
maps = []
for i in range(n):
    idx = [j for j in range(n) if boards[j] != boards[i]]
    maps.append(pi.anomaly_map(imgs[i], bank, idx))
    print(f"\r  정상 지도 {i + 1}/{n}", end="")
print()
maps = np.stack(maps)
kern = np.ones((5, 5), np.uint8)


def pixmax(exclude):
    m = maps[[i for i in range(n) if boards[i] != exclude]].max(axis=0)
    return cv2.dilate(m, kern)          # 정렬 오차 1px 정도는 봐준다


def blobs(d, thr_map):
    over = (d > thr_map * K + ADD).astype(np.uint8)
    nl, lab, st, _ = cv2.connectedComponentsWithStats(over)
    k = 1.0 / (pi.PXMM * pi.ANOM_SCALE)
    return [st[j] for j in range(1, nl) if st[j][4] * k * k >= MIN_AREA_MM2]


# 1) 정상 오검출: 보드마다 나머지 보드로 자리별 임계를 만들고 그 보드 사진 검사
fp, tot = 0, 0
for b in sorted(set(boards)):
    pm = pixmax(b)
    for i in [i for i in range(n) if boards[i] == b]:
        tot += 1
        fp += bool(blobs(maps[i], pm))
print(f"정상 오검출(자리별 임계, K={K}, +{ADD}): {fp}/{tot}")
print(f"참고: 지금 방식(전체 하나 임계 {bank.anom_thr():.1f}) 정상 오검출 0/{tot} (임계 = 정상 최대라 정의상 0)")

# 2) 가짜 상처
_, a, idx = ef._prep()
t = a.copy()
for s in ef.SCR:
    t = ef.add_scratch(t, s)
pm = pixmax("PCB-05")
d0, d1 = pi.anomaly_map(a, bank, idx), pi.anomaly_map(t, bank, idx)
k = pi.PXMM * pi.ANOM_SCALE
thr_map = pm * K + ADD
rows = []
for s in ef.SCR:
    x0, y0, x1, y1 = s[:4]
    bx = [int((min(x0, x1) - 0.3) * k), int((min(y0, y1) - 0.3) * k), int((max(x0, x1) + 0.3) * k) + 1, int((max(y0, y1) + 0.3) * k) + 1]
    sl = (slice(bx[1], bx[3]), slice(bx[0], bx[2]))
    r0 = float((d0[sl] / thr_map[sl]).max())
    r1 = float((d1[sl] / thr_map[sl]).max())
    masked = float(d1[sl].max()) == 0
    rows.append((s, r0, r1, masked))
    print(f"  {s[4] * 0.05:.2f}mm {s[5]:<6} 차이/자리임계 원래 {r0:.2f} -> 상처 {r1:.2f}  {'(계산 제외 구역)' if masked else ('검출' if r1 > 1 else '못 잡음')}")
print("원래 사진 덩어리:", len(blobs(d0, pm)), " 상처 사진 덩어리:", len(blobs(d1, pm)))

# 그림: 상처 사진 / 지금 방식 지도 / 자리별 임계 대비 지도
thr = bank.anom_thr()
H, W = t.shape[:2]
def heat(x, scale):
    x = cv2.resize(np.clip(x / scale, 0, 1.2) / 1.2, (W, H))
    hm = cv2.applyColorMap((x * 255).astype(np.uint8), cv2.COLORMAP_JET)
    return cv2.addWeighted(cv2.cvtColor(cv2.cvtColor(t, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), 0.45, hm, 0.55, 0)
v1 = heat(d1, thr)
v2 = heat(d1 / thr_map, 1.0)
for st in blobs(d1, pm):
    x, y, w, h = [int(v / pi.ANOM_SCALE) for v in st[:4]]
    cv2.rectangle(v2, (x - 6, y - 6), (x + w + 6, y + h + 6), (255, 0, 255), 3)
v1 = ef.text(v1, [f"지금 방식: 차이 / 전체 임계 {thr:.0f}", "(가장 흔들리는 자리 = 헤더·핀 시차에 맞춘 값)"], (15, 12), 26)
v2 = ef.text(v2, [f"실험: 차이 / 자리별 정상 최대 (x{K} + {ADD:.0f})", f"보라 = 검출 덩어리. 정상 오검출 {fp}/{tot}"], (15, 12), 26)
out = np.hstack([cv2.resize(v1, None, fx=0.6, fy=0.6), cv2.resize(v2, None, fx=0.6, fy=0.6)])
cv2.imwrite("figs/5_scratch_pixthr.png", out)
json.dump({"K": K, "ADD": ADD, "fp": fp, "tot": tot,
           "scratch": [{"width_mm": s[4] * 0.05, "kind": s[5], "ratio_before": r0, "ratio_after": r1, "masked": m} for s, r0, r1, m in rows]},
          open("figs/5_scratch_pixthr.json", "w"), indent=1)
print("figs/5_scratch_pixthr.png")
