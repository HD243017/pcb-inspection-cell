"""회귀 시험: 고정된 사진 묶음 (2026-12-21 기준. 12/8~12/9 원본·실제 불량 사진은 윈도우 PC 에만 있어 이 PC 에 없다)
  - bank_jigcase 정상 84장 (정렬된 사진): 같은 보드는 비교에서 뺀다(lobo) = "처음 보는 보드" 조건
  - 같은 사진에 가짜 불량(ROI 자리를 검은 사각형으로 덮기) 33장: ROI 11개 x 3장, 위치 고정
  - 검사대 실물 원본 (data/station_data*/2026121*/*_raw.png, data/shots/20261215_*): 펴기·ID·ECC·칩 높이까지 전체 경로

사용
  python dev_tools/regress.py save            기준 결과 저장 (data/eval/regress_base.json)
  python dev_tools/regress.py check           지금 코드 결과를 기준과 비교
  python dev_tools/regress.py check --tol 0   점수까지 완전히 같아야 통과
"""
import argparse, csv, glob, json, os, sys, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import parts_inspect as pi  # noqa: E402

BASE = paths.eval_out("regress_base.json")
BANK = "jigcase"
STATION_LIGHT = "station1"   # 검사대 원본의 지그 자리 조건
FAKE_PER_ROI = 3


def fake_tape(img, box_mm):
    """ROI 자리를 검은 테이프처럼 덮는다(가운데 80%). 회귀 시험용이라 위치·색을 고정한다."""
    v = img.copy()
    x0, y0, x1, y1 = pi._box_px(box_mm, v.shape)
    dx, dy = (x1 - x0) // 10, (y1 - y0) // 10
    v[y0 + dy:y1 - dy, x0 + dx:x1 - dx] = (28, 30, 32)
    return v


def photo_set(bank, rois):
    out = []
    for i, r in enumerate(bank.index):
        f = os.path.join(bank.dir, r["file"])
        out.append({"key": f"bank/{r['file']}", "kind": "bank", "file": f, "board": r["board"], "i": i})
    names = list(rois)
    for j, nm in enumerate(names):
        for k in range(FAKE_PER_ROI):
            i = (j * 7 + k * 29) % len(bank.index)          # 보드가 섞이게 고정 간격으로 고른다
            r = bank.index[i]
            out.append({"key": f"fake/{nm}/{r['file']}", "kind": "fake", "roi": nm, "board": r["board"], "i": i,
                        "file": os.path.join(bank.dir, r["file"])})
    raws = sorted(glob.glob(os.path.join(paths.DATA, "station_data*", "2026121*", "*_raw.png")) +
                  glob.glob(os.path.join(paths.SHOTS, "20261215_*", "*_raw.png")))
    out += [{"key": paths.rel_data(f), "kind": "raw", "file": f} for f in raws]
    return out


def items(res):
    d = {}
    for x in res or []:
        d[f"{x['item']}:{x['roi']}"] = {"verdict": x["verdict"],
                                        "score": None if x["score"] is None else round(float(x["score"]), 5)}
    return d


def run_one(p, bank, rois):
    img = cv2.imread(p["file"])
    if p["kind"] == "raw":
        res, _, info = pi.check_raw(img, STATION_LIGHT, rois, bank_name=BANK)
        return {"board": info.get("board"), "reason": info.get("reason", ""),
                "ecc": round(float(info["ecc"]), 4) if info.get("ecc") not in ("", None) else None,
                "ng": pi.ng_list(res) if res else [], "items": items(res)}
    if p["kind"] == "fake":
        img = fake_tape(img, rois[p["roi"]]["box_mm"])
    idx = bank.allowed(exclude_board=p["board"])        # 같은 보드 사진은 빼고 비교
    al, ok, cc = pi.align(img, bank.golden, bank.golden_mask)
    res = pi.check_warp(al, bank.golden, rois, bank, idx)
    return {"board": p["board"], "reason": "", "ecc": round(float(cc), 4), "ng": pi.ng_list(res), "items": items(res)}


def run_all(limit=None):
    rois = pi.load_rois()
    bank = pi.load_bank(BANK, rois)
    ps = photo_set(bank, rois)[:limit]
    out, t = {}, {"bank": [], "fake": [], "raw": []}
    for n, p in enumerate(ps):
        t0 = time.perf_counter()
        out[p["key"]] = {**run_one(p, bank, rois), "kind": p["kind"]}
        t[p["kind"]].append(time.perf_counter() - t0)
        if n % 25 == 0:
            print(f"  {n + 1}/{len(ps)}", flush=True)
    return out, t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["save", "check"])
    ap.add_argument("--tol", type=float, default=0.001, help="점수 차이 허용값 (기본 0.001)")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    t0 = time.perf_counter()
    pi.load_bank(BANK, pi.load_rois())                  # bank 는 처음 한 번만 올린다 (시간에서 뺀다)
    print(f"bank 올리기 {time.perf_counter() - t0:.1f}s")
    out, t = run_all(a.limit)
    tm = {k: float(np.median(v) * 1000) for k, v in t.items() if v}
    print(f"사진 {len(out)}장, 1장 중앙값(ms) " + ", ".join(f"{k} {v:.0f}" for k, v in tm.items()))
    if a.cmd == "save":
        with open(BASE, "w", encoding="utf-8") as fp:
            json.dump({"saved": time.strftime("%Y-%m-%d %H:%M:%S"), "median_ms": tm,
                       "photos": out}, fp, ensure_ascii=False, indent=1)
        print("기준 저장:", BASE)
        return
    with open(BASE, encoding="utf-8") as fp:
        base = json.load(fp)
    print(f"기준 {base['saved']}, 그때 중앙값(ms) {base['median_ms']}")
    bad, dmax, where = [], 0.0, ""
    for f, r in out.items():
        b = base["photos"].get(f)
        if b is None:
            bad.append(f"{f}: 기준에 없음")
            continue
        if (b["reason"], b["board"], sorted(b["ng"])) != (r["reason"], r["board"], sorted(r["ng"])):
            bad.append(f"{f}: 판정 다름 기준 {b['reason'] or b['ng']} / 지금 {r['reason'] or r['ng']}")
        for k, bi in b["items"].items():
            ri = r["items"].get(k)
            if ri is None or ri["verdict"] != bi["verdict"]:
                bad.append(f"{f} {k}: {bi} -> {ri}")
                continue
            if bi["score"] is not None and ri["score"] is not None:
                d = abs(bi["score"] - ri["score"])
                if d > dmax:
                    dmax, where = d, f"{f} {k}"
    print(f"점수 최대 차이 {dmax:.5f} ({where})")
    if bad or dmax > a.tol:
        print(f"실패: 판정 차이 {len(bad)}건, 점수 차이 {dmax:.5f} (허용 {a.tol})")
        for x in bad[:30]:
            print("  ", x)
        sys.exit(1)
    print("통과: 판정 모두 같음")


if __name__ == "__main__":
    main()
