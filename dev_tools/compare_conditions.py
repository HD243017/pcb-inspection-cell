# [2026-12-17 폴더 정리] 예전 실험 기록. 경로만 새 구조(paths.py)로 바꿨고 다시 돌려 보지는 않았음.
"""세 조건 성능 비교: 책상(off_h117) / 지그+천장(jig56) / 지그+케이스+LED(jigcase) (+ 참고 case_white)."""
import csv, json, os, sys, time, collections
import cv2, numpy as np
import os, sys  # noqa: E401
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import parts_inspect as pi, desk_inspect as di
os.makedirs(paths.EVAL, exist_ok=True)
os.chdir(paths.EVAL)  # 출력(figs/ 등)은 data/eval/ 에

CONDS = ["off_h117", "jig56", "jigcase", "case_white"]
OUT = sys.argv[1]
rois = pi.load_rois()
rows = list(csv.DictReader(open(di.RESULTS_CSV, encoding="utf-8-sig")))
res = {}

def f(x):
    try: return float(x)
    except: return None

# 1) 촬영 품질 (정상 촬영: none, none_test)
for c in CONDS:
    rr = [r for r in rows if r["light"] == c and r["defect"] in ("none", "none_test") and r["board"] != "unknown"]
    br = [f(r["bright_board"]) for r in rr]; bg = [f(r["bright_bg"]) for r in rr]
    gl = [f(r["glare_pct"]) for r in rr]; sh = [f(r["sharpness"]) for r in rr]
    pm = [f(r["pxmm_label"]) for r in rr if f(r["pxmm_label"])]
    res[c] = {"n_shots": len(rr),
              "id_ok": sum(r["id_ok"] == "True" for r in rr) / len(rr),
              "pose_ok": sum(r["pose_ok"] == "True" for r in rr) / len(rr),
              "pose_fail": collections.Counter(r["pose_fail"] for r in rr if r["pose_ok"] != "True"),
              "bright_board": (np.mean(br), np.std(br)), "bright_bg": np.mean(bg),
              "glare": (np.mean(gl), np.max(gl)), "sharp": (np.mean(sh), np.std(sh) / np.mean(sh)),
              "pxmm": np.median(pm)}

# 2) bank: 정렬 ECC, 칩 높이
for c in CONDS:
    idx = list(csv.DictReader(open(f"{pi.bank_dir(c)}/index.csv", encoding="utf-8-sig")))
    ecc = [float(r["ecc"]) for r in idx[1:]]
    t = json.load(open(f"{pi.bank_dir(c)}/thresholds.json", encoding="utf-8"))
    ch = collections.defaultdict(list)
    for r in idx:
        ch[r["board"]].append(float(r["chip_h"]))
    within = np.sqrt(np.mean([np.var(v) for v in ch.values()]))
    allh = [x for v in ch.values() for x in v]
    exc = len(os.listdir(f"{pi.bank_dir(c)}/excluded")) if os.path.isdir(f"{pi.bank_dir(c)}/excluded") else 0
    res[c].update(bank_n=len(idx), boards=len(ch), excluded=len(t.get("excluded", [])),
                  ecc=(np.mean(ecc), np.min(ecc), np.percentile(ecc, 10)),
                  chip=(min(allh), max(allh), within, t["chip_height"]["thr"]),
                  anom=(t["anomaly"]["mean_normal"], t["anomaly"]["max_normal"]))

# 3) 같은 조건에서 비교: 공통 보드, 보드당 5장, LOBO 정상 점수 + 가짜 불량(검은 테이프, 메우기) 점수
common = None
for c in CONDS[:3]:
    b = {r["board"] for r in csv.DictReader(open(f"{pi.bank_dir(c)}/index.csv", encoding="utf-8-sig"))}
    common = b if common is None else common & b
common = sorted(common)
print("공통 보드", common)

def fake(img, box, kind):
    x0, y0, x1, y1 = box
    o = img.copy()
    if kind == "tape":
        o[y0:y1, x0:x1] = (28, 28, 30)
        o[y0:y1, x0:x1] = cv2.GaussianBlur(o, (0, 0), 1.5)[y0:y1, x0:x1]
    else:
        m = np.zeros(img.shape[:2], np.uint8); m[y0:y1, x0:x1] = 255
        o = cv2.inpaint(img, m, 7, cv2.INPAINT_TELEA)
    return o

def score(img, name, r, bank, idx):
    tc = {("hp", 0): pi.highpass(img)}
    box = pi._box_px(r["box_mm"], img.shape)
    cand = [(i, bank.tpl[name][i]) for i in idx]
    if r.get("rot180_ok"):
        cand += [(i, cv2.rotate(bank.tpl[name][i], cv2.ROTATE_180)) for i in idx]
    tf = pi.roi_feat(img, r, tc)
    s = pi._best(tf, cand, box)[0]
    for deg in r.get("rot_search_deg", []):
        s = max(s, pi._best(tf, [(i, pi._rot_tpl(bank.tpl[name][i], deg)) for i in idx], box)[0])
    return s

roi_res = {}
for c in CONDS:
    bank = pi.Bank(pi.bank_dir(c), rois)
    per = collections.defaultdict(list)
    for i, b in enumerate(bank.boards):
        if b in common and len(per[b]) < 5:
            per[b].append(i)
    use = [i for v in per.values() for i in v]
    sc = {k: {"n": [], "tape": [], "fill": []} for k in rois}
    t0 = time.time()
    for i in use:
        img = cv2.imread(os.path.join(bank.dir, bank.index[i]["file"]))
        idx = [j for j in use if bank.boards[j] != bank.boards[i]]
        for name, r in rois.items():
            box = pi._box_px(r["box_mm"], img.shape)
            sc[name]["n"].append(score(img, name, r, bank, idx))
            for kind in ("tape", "fill"):
                sc[name][kind].append(score(fake(img, box, kind), name, r, bank, idx))
    print(c, len(use), f"{time.time() - t0:.0f}s")
    roi_res[c] = {k: {kk: [float(x) for x in vv] for kk, vv in v.items()} for k, v in sc.items()}

# 4) 처리 시간 (원본 -> 판정, 정상 사진 5장)
for c in CONDS[:3]:
    rr = [r for r in rows if r["light"] == c and r["defect"] == "none" and r["id_ok"] == "True"][-5:]
    pi.check_raw(cv2.imread(rr[0]["file"]), c, rois)        # 캐시 데우기
    ts = []
    for r in rr:
        img = cv2.imread(r["file"])
        t0 = time.time(); pi.check_raw(img, c, rois); ts.append(time.time() - t0)
    res[c]["time"] = (np.mean(ts), np.max(ts))

json.dump({"res": {c: {k: (v if not isinstance(v, collections.Counter) else dict(v)) for k, v in d.items()} for c, d in res.items()},
           "roi": roi_res, "common": common}, open(os.path.join(OUT, "compare.json"), "w", encoding="utf-8"),
          default=lambda o: o.tolist() if hasattr(o, "tolist") else float(o), ensure_ascii=False, indent=1)
print("done")
