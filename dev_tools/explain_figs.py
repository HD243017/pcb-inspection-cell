# [2026-12-17 폴더 정리] 예전 실험 기록. 경로만 새 구조(paths.py)로 바꿨고 다시 돌려 보지는 않았음.
"""설명용 그림 만들기 (12/8): ECC 정렬, 가장 좁은 ROI, 이상 지도, 가짜 상처(얇은 선) 시험.
python explain_figs.py [ecc|narrow|anom|scratch|all]  -> figs\\*.png"""
import csv, json, os, sys
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont
import os, sys  # noqa: E401
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import parts_inspect as pi, desk_inspect as di
os.makedirs(paths.EVAL, exist_ok=True)
os.chdir(paths.EVAL)  # 출력(figs/ 등)은 data/eval/ 에

os.makedirs("figs", exist_ok=True)
FONT = "C:/Windows/Fonts/malgun.ttf"
PX = pi.PXMM
rois = pi.load_rois()


def text(img, lines, xy, size=22, color=(255, 255, 255), bg=(0, 0, 0)):
    """한글 글자 쓰기 (cv2.putText 는 한글을 못 씀)"""
    im = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(FONT, size)
    x, y = xy
    for ln in ([lines] if isinstance(lines, str) else lines):
        if bg is not None:
            b = d.textbbox((x, y), ln, font=f)
            d.rectangle([b[0] - 4, b[1] - 3, b[2] + 4, b[3] + 3], fill=bg[::-1])
        d.text((x, y), ln, font=f, fill=color[::-1])
        y += int(size * 1.45)
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


def canvas(w, h, c=255):
    return np.full((h, w, 3), c, np.uint8)


def paste(dst, src, x, y):
    h, w = src.shape[:2]
    dst[y:y + h, x:x + w] = src


def crop_mm(img, box, pad=0):
    x0, y0, x1, y1 = pi._box_px([box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad], img.shape)
    return img[y0:y1, x0:x1].copy()


def fit(img, w=None, h=None):
    s = min((w or 1e9) / img.shape[1], (h or 1e9) / img.shape[0])
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST if s > 1 else cv2.INTER_AREA)


# ------------------------------------------------------------------ 1. ECC
def fig_ecc():
    idx = list(csv.DictReader(open(pi.bank_dir("jigcase") + "/index.csv", encoding="utf-8-sig")))
    gold = cv2.imread(pi.bank_dir("jigcase") + "/golden.png")
    low = min(idx[1:], key=lambda r: float(r["ecc"]))
    di.use_jig("jigcase")
    w, _, _ = pi.warp_raw(cv2.imread(low["src"]))
    a, ok, cc = pi.align(w, gold, pi._align_mask(gold))
    # 같은 원본 사진을 일부러 1mm 밀고 1° 돌려 ECC 가 되돌리는지
    M = cv2.getRotationMatrix2D((w.shape[1] / 2, w.shape[0] / 2), 1.0, 1.0)
    M[:, 2] += (PX * 1.0, PX * 0.6)
    moved = cv2.warpAffine(w, M, (w.shape[1], w.shape[0]), borderMode=cv2.BORDER_REPLICATE)
    a2, ok2, cc2 = pi.align(moved, gold, pi._align_mask(gold))

    def overlay(t):       # golden = 초록, 시험 = 자홍. 겹치면 회색, 어긋나면 색 테두리
        g1 = cv2.cvtColor(gold, cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)
        return cv2.merge([g2, g1, g2])

    box = [26, 26, 46, 40]     # 칩 왼쪽 끝 + 크리스탈 오른쪽
    cols = [("1mm·1° 어긋난 사진 (정렬 전)", overlay(moved)), (f"ECC 정렬 후  (ECC {cc2:.3f})", overlay(a2)),
            (f"가장 낮은 사진, 정렬 후 (ECC {cc:.3f})", overlay(a))]
    W = 560
    tiles = [fit(crop_mm(c, box), W) for _, c in cols]
    th = max(t.shape[0] for t in tiles)
    out = canvas(W * 3 + 80, th + 560)
    out = text(out, "ECC 정렬: 시험 사진을 기준 사진(golden)에 겹쳐 맞추는 단계", (20, 15), 30, (0, 0, 0), None)
    out = text(out, ["초록 = 기준 사진, 자홍 = 시험 사진. 잘 맞으면 회색, 어긋나면 색 테두리가 생긴다.",
                     "ECC 값 = 정렬 후 두 사진의 밝기 패턴 상관계수 (1.0 = 똑같음). 라벨·헤더는 가리고 계산한다."],
               (20, 60), 20, (60, 60, 60), None)
    for i, ((t, _), tl) in enumerate(zip(cols, tiles)):
        x = 20 + i * (W + 20)
        paste(out, tl, x, 130)
        out = text(out, t, (x, 130 + th + 8), 20, (0, 0, 0), None)
    # 조건별 ECC 분포 (점 그림)
    y0 = th + 240
    conds = [("A. 책상", "off_h117"), ("B. 지그", "jig56"), ("C. 지그+LED", "jigcase"), ("케이스만", "case_white")]
    lo, hi, x0, x1 = 0.55, 1.0, 230, W * 3 + 20
    X = lambda v: int(x0 + (v - lo) / (hi - lo) * (x1 - x0))
    for k, v in [(0.6, "0.6 (bank 제외 기준)"), (0.7, "0.7"), (0.8, "0.8"), (0.9, "0.9"), (1.0, "1.0")]:
        cv2.line(out, (X(k), y0), (X(k), y0 + 4 * 60), (200, 200, 200), 1)
        out = text(out, v, (X(k) - 15, y0 + 4 * 60 + 5), 16, (100, 100, 100), None)
    rng = np.random.default_rng(0)
    for j, (lab, c) in enumerate(conds):
        e = [float(r["ecc"]) for r in csv.DictReader(open(f"{pi.bank_dir(c)}/index.csv", encoding="utf-8-sig"))][1:]
        y = y0 + j * 60 + 30
        for v in e:
            cv2.circle(out, (X(v), y + int(rng.integers(-10, 10))), 4, (200, 120, 40), -1)
        cv2.line(out, (X(np.mean(e)), y - 20), (X(np.mean(e)), y + 20), (0, 0, 220), 3)
        cv2.line(out, (X(min(e)), y - 14), (X(min(e)), y + 14), (0, 150, 0), 3)
        out = text(out, f"{lab}  평균 {np.mean(e):.2f} / 최저 {min(e):.2f}", (10, y - 14), 17, (0, 0, 0), None)
    out = text(out, "점 = bank 사진 1장의 ECC,  빨간 선 = 평균,  초록 선 = 최저", (x0, y0 - 30), 18, (60, 60, 60), None)
    cv2.imwrite("figs/1_ecc.png", out)
    print("figs/1_ecc.png", low["file"], cc, cc2)


# ------------------------------------------------------------------ 2. 가장 좁은 ROI
def fake(img, box, kind):
    x0, y0, x1, y1 = box
    o = img.copy()
    if kind == "tape":
        o[y0:y1, x0:x1] = (28, 28, 30)
        o[y0:y1, x0:x1] = cv2.GaussianBlur(o, (0, 0), 1.5)[y0:y1, x0:x1]
    else:
        m = np.zeros(img.shape[:2], np.uint8)
        m[y0:y1, x0:x1] = 255
        o = cv2.inpaint(img, m, 7, cv2.INPAINT_TELEA)
    return o


def score(img, name, bank, idx):
    r = rois[name]
    box = pi._box_px(r["box_mm"], img.shape)
    cand = [(i, bank.tpl[name][i]) for i in idx]
    if r.get("rot180_ok"):
        cand += [(i, cv2.rotate(bank.tpl[name][i], cv2.ROTATE_180)) for i in idx]
    tf = pi.roi_feat(img, r, {("hp", 0): pi.highpass(img)})
    s, _, bi = pi._best(tf, cand, box)
    for deg in r.get("rot_search_deg", []):
        s2, _, b2 = pi._best(tf, [(i, pi._rot_tpl(bank.tpl[name][i], deg)) for i in idx], box)
        if s2 > s:
            s, bi = s2, b2
    return s, bi


def fig_narrow():
    common = ['PCB-00', 'PCB-01', 'PCB-02', 'PCB-03', 'PCB-04', 'PCB-09', 'PCB-11']
    sets = [("A. 책상 (지그 없음)", "off_h117", ["reset_button", "icsp_main_pins"]),
            ("B. 지그 + 천장 조명", "jig56", ["reset_button"]),
            ("C. 지그 + 케이스 + LED", "jigcase", ["icsp_main_pins"])]
    rows = []
    for lab, c, names in sets:
        bank = pi.Bank(pi.bank_dir(c), rois)
        per = {}
        for i, b in enumerate(bank.boards):
            if b in common and len(per.setdefault(b, [])) < 5:
                per[b].append(i)
        use = [i for v in per.values() for i in v]
        imgs = {i: cv2.imread(os.path.join(bank.dir, bank.index[i]["file"])) for i in use}
        for name in names:
            box = pi._box_px(rois[name]["box_mm"], imgs[use[0]].shape)
            nmin, fmax = (2, None, None), (-2, None, None, None)
            for i in use:
                idx = [j for j in use if bank.boards[j] != bank.boards[i]]
                s, bi = score(imgs[i], name, bank, idx)
                if s < nmin[0]:
                    nmin = (s, i, bi)
                for kind in ("tape", "fill"):
                    fi = fake(imgs[i], box, kind)
                    s, bi = score(fi, name, bank, idx)
                    if s > fmax[0]:
                        fmax = (s, fi, kind, bi)
            rows.append((lab, c, name, nmin, fmax, imgs, bank))
            print(lab, name, round(nmin[0], 3), round(fmax[0], 3))
    T = 300
    out = canvas(20 + 5 * (T + 20), 150 + len(rows) * (T + 110))
    out = text(out, "조건별 '가장 좁은 ROI': 정상인데 가장 낮게 나온 사진 vs 가짜 불량인데 가장 높게 나온 사진", (20, 15), 28, (0, 0, 0), None)
    out = text(out, ["틈 = 정상 최저 - 가짜 불량 최고. 음수면 가려도 정상보다 점수가 높을 수 있다(구분 불가).",
                     "점수 = 다른 보드 정상 조각 중 가장 닮은 것과의 NCC (고주파 흐림 비교, icsp_main 은 회색조)."],
               (20, 58), 19, (60, 60, 60), None)
    heads = ["정상 최저 (시험)", "그때 가장 닮은 정상", "가짜 불량 최고 (시험)", "그때 가장 닮은 정상", "기준 golden"]
    for k, h in enumerate(heads):
        out = text(out, h, (20 + k * (T + 20), 115), 18, (0, 0, 0), None)
    for j, (lab, c, name, nmin, fmax, imgs, bank) in enumerate(rows):
        y = 150 + j * (T + 110)
        bx = rois[name]["box_mm"]
        def tile(img, col):
            pb = [bx[0] - 1.5, bx[1] - 1.5, bx[2] + 1.5, bx[3] + 1.5]
            cb, rb = pi._box_px(pb, img.shape), pi._box_px(bx, img.shape)
            c = img[cb[1]:cb[3], cb[0]:cb[2]]
            t = fit(c, T, T)
            s = t.shape[1] / c.shape[1]
            v = canvas(T, T, 230)
            ox, oy = (T - t.shape[1]) // 2, (T - t.shape[0]) // 2
            paste(v, t, ox, oy)
            cv2.rectangle(v, (ox + int((rb[0] - cb[0]) * s), oy + int((rb[1] - cb[1]) * s)),
                          (ox + int((rb[2] - cb[0]) * s) - 1, oy + int((rb[3] - cb[1]) * s) - 1), col, 2)
            return v
        ref_n = cv2.imread(os.path.join(bank.dir, bank.index[nmin[2]]["file"]))
        ref_f = cv2.imread(os.path.join(bank.dir, bank.index[fmax[3]]["file"]))
        tiles = [tile(imgs[nmin[1]], (0, 200, 0)), tile(ref_n, (150, 150, 150)), tile(fmax[1], (0, 0, 230)),
                 tile(ref_f, (150, 150, 150)), tile(bank.golden, (150, 150, 150))]
        for k, t in enumerate(tiles):
            paste(out, t, 20 + k * (T + 20), y)
        gap = nmin[0] - fmax[0]
        kind = "검은 테이프" if fmax[2] == "tape" else "주변 기판으로 메움"
        out = text(out, f"{lab}   ROI {name}   정상 최저 {nmin[0]:.2f} ({bank.boards[nmin[1]]})   "
                        f"가짜 최고 {fmax[0]:.2f} ({kind})   틈 {gap:+.2f}",
                   (20, y + T + 10), 19, (0, 0, 0) if gap > 0 else (0, 0, 200), None)
    cv2.imwrite("figs/2_narrow_roi.png", out)
    print("figs/2_narrow_roi.png")


# ------------------------------------------------------------------ 3·4. 이상 지도와 가짜 상처
SRC = paths.resolve_data(r"shots\20261208_152356\152404_003_raw.png")     # PCB-05, jigcase


def _prep():
    di.use_jig("jigcase")
    bank = pi.load_bank("jigcase", rois)
    w, _, _ = pi.warp_raw(cv2.imread(SRC))
    a, ok, cc = pi.align(w, bank.golden, bank.golden_mask)
    idx = bank.allowed(exclude_board="PCB-05")
    return bank, a, idx


def fig_anom():
    res, view, info = pi.check_raw(cv2.imread(SRC), "jigcase", rois, src=SRC, lobo=True)
    p = info.get("anom_view")
    an = [r for r in res if r["item"] == "anomaly"][0]
    out = text(p, [f"PCB-05 정상 사진, 다른 보드 7개와 비교 (처음 보는 보드 조건). 피크 {an['score']:.1f} / 정상 최대 {an['thr']:.1f}",
                   "오른쪽 색: 파랑 = 정상과 같음, 노랑~빨강 = 정상 최대에 가까움. 라벨·잭·헤더·가장자리는 계산에서 뺌(0, 파랑)"],
               (15, 12), 26)
    cv2.imwrite("figs/3_anomaly.png", out)
    print("figs/3_anomaly.png", an["score"], an["thr"], len(an["blobs"]))


SCR = [  # (x0, y0, x1, y1 mm, 굵기 px, 종류)  1px = 0.05mm
    (31, 29.0, 36, 29.0, 1, "strong"), (37.5, 29.0, 42.5, 29.0, 2, "strong"),
    (44, 29.0, 49, 29.0, 4, "strong"), (50.5, 29.0, 55.5, 29.0, 6, "strong"),
    (31, 30.6, 36, 30.6, 1, "weak"), (37.5, 30.6, 42.5, 30.6, 2, "weak"),
    (44, 30.6, 49, 30.6, 4, "weak"), (50.5, 30.6, 55.5, 30.6, 6, "weak"),
    (8, 42, 13, 46, 2, "strong"), (25, 9, 29, 14, 1, "strong"),        # 대각선 2개
]


def add_scratch(img, s):
    x0, y0, x1, y1, t, kind = s
    m = np.zeros(img.shape[:2], np.uint8)
    cv2.line(m, (int(x0 * PX), int(y0 * PX)), (int(x1 * PX), int(y1 * PX)), 255, t, cv2.LINE_AA)
    a = (m.astype(np.float32) / 255)[..., None]
    if kind == "strong":      # 솔더마스크가 벗겨져 구리·기판색이 드러난 상처
        col = np.array([90, 170, 200], np.float32)
        return (img * (1 - a * 0.85) + col * a * 0.85).astype(np.uint8)
    return np.clip(img + a * 30, 0, 255).astype(np.uint8)   # 약한 상처: 조금 밝아짐


def fig_scratch():
    bank, a, idx = _prep()
    t = a.copy()
    for s in SCR:
        t = add_scratch(t, s)
    d0 = pi.anomaly_map(a, bank, idx)
    d1 = pi.anomaly_map(t, bank, idx)
    thr = bank.anom_thr()
    k = PX * pi.ANOM_SCALE
    rep = []
    for s in SCR:
        x0, y0, x1, y1 = s[:4]
        bx = [int((min(x0, x1) - 0.3) * k), int((min(y0, y1) - 0.3) * k), int((max(x0, x1) + 0.3) * k) + 1, int((max(y0, y1) + 0.3) * k) + 1]
        p0 = float(d0[bx[1]:bx[3], bx[0]:bx[2]].max()); p1 = float(d1[bx[1]:bx[3], bx[0]:bx[2]].max())
        rep.append((s, p0, p1))
        print(f"  {s[4] * 0.05:.2f}mm {s[5]:<6} 원래 {p0:5.1f} -> 상처 {p1:5.1f}  (임계 {thr:.1f})")
    # 그림: 상처 넣은 사진 + 이상 지도
    res = pi.check_warp(t, bank.golden, rois, bank, idx)
    pv = pi.draw_parts(t, res)
    panel = pi.anomaly_panel(pv, t, res)
    h = panel.shape[0]
    # 확대 줄: 상처별 (사진, 지도)
    heat = lambda d: cv2.applyColorMap((np.clip(cv2.resize(d, (t.shape[1], t.shape[0])) / thr, 0, 1.2) / 1.2 * 255).astype(np.uint8), cv2.COLORMAP_JET)
    H1 = heat(d1)
    Z = 240
    strip = canvas(panel.shape[1], Z * 2 + 120, 255)
    for j, (s, p0, p1) in enumerate(rep):
        x0, y0, x1, y1 = s[:4]
        bb = [min(x0, x1) - 1, min(y0, y1) - 1.5, max(x0, x1) + 1, max(y0, y1) + 1.5]
        c1 = fit(crop_mm(t, bb), Z, Z); c2 = fit(crop_mm(H1, bb), Z, Z)
        x = 10 + j * (Z + 12)
        if x + Z > strip.shape[1]:
            break
        paste(strip, c1, x, 40); paste(strip, c2, x, 50 + Z)
        hit = "보임" if p1 > thr else ("약하게" if p1 > p0 + 5 else "안 보임")
        strip = text(strip, f"{s[4] * 0.05:.2f}mm {'진한' if s[5] == 'strong' else '옅은'}", (x, 5), 17, (0, 0, 0), None)
        strip = text(strip, f"{p0:.0f}->{p1:.0f} {hit}", (x, 60 + 2 * Z), 17, (0, 0, 200) if p1 > thr else (0, 0, 0), None)
    out = np.vstack([panel, strip])
    out = text(out, [f"가짜 상처 10개를 넣은 PCB-05 정상 사진 (굵기 0.05~0.30mm, 길이 5~6mm). 이상 지도 임계 {thr:.1f} (정상 최대 피크)",
                     "아래 줄: 상처별 확대 (위 = 사진, 아래 = 이상 지도). 숫자 = 그 자리 피크 원래 -> 상처 넣은 뒤"],
               (15, 12), 24)
    cv2.imwrite("figs/4_scratch.png", out)
    json.dump([{"line": list(s[:4]), "width_mm": s[4] * 0.05, "kind": s[5], "peak_before": p0, "peak_after": p1, "thr": thr}
               for s, p0, p1 in rep], open("figs/4_scratch.json", "w"), indent=1)
    print("figs/4_scratch.png")


if __name__ == "__main__":
    w = sys.argv[1] if len(sys.argv) > 1 else "all"
    for nm, fn in [("ecc", fig_ecc), ("narrow", fig_narrow), ("anom", fig_anom), ("scratch", fig_scratch)]:
        if w in (nm, "all"):
            fn()
