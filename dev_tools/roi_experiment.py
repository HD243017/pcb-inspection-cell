# [2026-12-17 폴더 정리] 예전 실험 기록. 경로만 새 구조(paths.py)로 바꿨고 다시 돌려 보지는 않았음.
"""ROI 비교 방식 실험: 흐림(blur), 180° 허용에 따라 정상 최저점(LOBO)과 가짜 불량 최고점이 어떻게 바뀌는지.
가짜 불량: (a) 흰 종이로 덮기 (b) 부품 자리를 주변 기판으로 메우기(inpaint) - 실제 '빠짐'보다 쉬운 경우라 참고용."""
import sys, csv, cv2, numpy as np
import os, sys  # noqa: E401
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import parts_inspect as pi
os.makedirs(paths.EVAL, exist_ok=True)
os.chdir(paths.EVAL)  # 출력(figs/ 등)은 data/eval/ 에

rois = pi.load_rois()
idx = list(csv.DictReader(open(pi.bank_dir("off") + "/index.csv", encoding="utf-8-sig")))
imgs = [cv2.imread(pi.bank_dir("off") + "/" + r["file"]) for r in idx]
boards = [r["board"] for r in idx]
hps = [pi.highpass(i) for i in imgs]
grs = [cv2.cvtColor(i, cv2.COLOR_BGR2GRAY).astype(np.float32) for i in imgs]
def feat(img, mode):
    return pi.highpass(img) if mode == "hp" else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
test = []
seen = {}
for i, b in enumerate(boards):           # 보드마다 3장씩 시험
    if seen.get(b, 0) < 3:
        test.append(i); seen[b] = seen.get(b, 0) + 1

def blur(x, s):
    return cv2.GaussianBlur(x, (0, 0), s) if s else x

def fake(img, box, kind):
    x0, y0, x1, y1 = box
    o = img.copy()
    if kind == "cover":
        o[y0:y1, x0:x1] = (235, 235, 235)
    else:
        m = np.zeros(img.shape[:2], np.uint8); m[y0:y1, x0:x1] = 255
        o = cv2.inpaint(img, m, 7, cv2.INPAINT_TELEA)
    return o

names = sys.argv[1].split(",") if len(sys.argv) > 1 else list(rois)
for name in names:
    box = pi._box_px(rois[name]["box_mm"], imgs[0].shape)
    print(f"\n== {name}")
    print(f"  {'방식':<14} {'정상 min':>8} {'정상 mean':>9} {'덮기 max':>8} {'메우기 max':>9} {'틈(정상min-불량max)':>18}")
    for mode, s in (("hp", 0), ("hp", 4), ("gray", 2), ("gray", 4)):
        for rot in ((False, True) if name in ("crystal_16mhz", "fuse") else (False,)):
            tpls = []
            for h in (hps if mode == "hp" else grs):
                t = blur(h, s)[box[1]:box[3], box[0]:box[2]]
                tpls.append([t] + ([cv2.rotate(t, cv2.ROTATE_180)] if rot else []))
            res = {"n": [], "cover": [], "inpaint": []}
            for i in test:
                cand = [(j, t) for j in range(len(idx)) if boards[j] != boards[i] for t in tpls[j]]
                for kind in res:
                    im = imgs[i] if kind == "n" else fake(imgs[i], box, kind)
                    tg = blur(feat(im, mode), s)
                    res[kind].append(pi._best(tg, cand, box)[0])
            nm, gap = min(res["n"]), min(res["n"]) - max(max(res["cover"]), max(res["inpaint"]))
            print(f"  {mode}{s}{' +180' if rot else '':<9} {nm:8.2f} {np.mean(res['n']):9.2f} {max(res['cover']):8.2f} {max(res['inpaint']):9.2f} {gap:18.2f}")
