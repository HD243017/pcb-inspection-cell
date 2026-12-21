"""비지도 이상 지도 실험 (PatchCore 방식, 정상 사진만으로). 판정(PASS/FAIL)에는 아직 넣지 않는다.

방법
  1. ImageNet 으로 학습된 CNN(ResNet) 중간층 특징으로 정렬된 기판 사진을 작은 조각(patch)마다 특징 벡터로 바꾼다.
  2. 정상 사진들의 조각 특징을 모아 둔다(학습 = 모으기, 불량 사진 필요 없음).
  3. 검사 사진의 각 조각을 "같은 자리 근처(±R칸)의 정상 조각 중 가장 가까운 것"과의 거리로 점수 매긴다 -> 이상 지도.
     사진이 이미 같은 좌표로 정렬돼 있어서(지그 + ECC) 전체가 아니라 근처만 보면 된다. 빠르고, 다른 자리의 비슷한 부품과 헷갈리지 않는다.

평가 (기본: 처음 보는 보드 = 같은 보드 빼기 / --seen: 이미 본 보드 = 시험 사진 자신만 빼기)
  - 정상: bank_jigcase 84장(8보드)
  - 가짜 이물질: 나사(금속 원), 전선 조각(색 있는 선), 납 덩어리(밝은 점), 종이·테이프 조각(흰/검은 사각) 을 크기별로 합성
  - 가짜 가림: 회귀 시험과 같은 ROI 검은 사각형 덮기(지금 NCC 가 놓치는 것이 있는지 비교)
  - 임계 방식 몇 가지(전체 최대 / 자리별 최대 3x3 x1.2·x1.4 / 칩 윗면은 전체 최대 / 헤더 뺌)를 같은 점수 지도로 비교.
    시험 사진(처음 보는 보드 조건이면 그 보드 전체)은 임계값을 만들 때 쓰지 않는다

결과 (2026-12-21, GPU, resnet18, 1/2 크기, 특징 1장 9ms + 비교 약 150ms)
  - 처음 보는 보드: 정상 오검출이 높다(전체 최대 9/84, 자리별 22~35/84). 원인은 잡음이 아니라 보드마다 다른 것
    (PCB-05 레귤레이터 주변, PCB-00 칩 각인, PCB-09 비뚤게 납땜된 칩 소켓·헤더). 8보드로는 처음 보는 변형을 못 배운다
  - 이미 본 보드(--seen): 자리별 x1.4 + 헤더 뺌 = 정상 오검출 2/84, 나사·종이·전선 거의 100%, 납 1.0mm 23/24,
    검은 테이프 1.5mm 22/24, 가림 12개 ROI 모두 8/8 (NCC 가 놓치던 usb_chip 가림 포함)
  - 주의: bank 사진은 보드마다 한 번에 연달아 찍은 10장이라 "이미 본 보드" 결과는 낙관적이다. 다른 날 다시 넣은 사진으로 확인해야 한다

사용
  python dev_tools/patchcore_test.py                     기본 (resnet18, 1/2 크기)
  python dev_tools/patchcore_test.py --backbone wrn50 --scale 1.0
결과: data/eval/patchcore/summary.json, 그림 *.jpg
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
import torchvision  # noqa: E402
import parts_inspect as pi  # noqa: E402

PXMM = pi.PXMM
OUT = paths.eval_out("patchcore")
LABEL_MARGIN_MM = 3.0      # 라벨은 사람이 붙여서 보드마다 자리가 5~6mm 다르다 -> 찾은 라벨 + 3mm 를 뺀다
EDGE_MM = 1.5              # 기판 가장자리(warp 오차)
IGNORE = {k: v for k, v in pi.ANOM_IGNORE_MM.items() if k in ("usb_jack", "dc_jack")}   # 기판 밖으로 튀어나온 잭


# ---------------------------------------------------------------- 특징
class Feat:
    def __init__(self, backbone, dev):
        if backbone == "resnet18":
            m = torchvision.models.resnet18(weights="IMAGENET1K_V1")
        else:
            m = torchvision.models.wide_resnet50_2(weights="IMAGENET1K_V1")
        self.m = m.eval().to(dev)
        self.dev = dev
        self.mean = torch.tensor([0.485, 0.456, 0.406], device=dev).view(1, 3, 1, 1)
        self.std = torch.tensor([0.229, 0.224, 0.225], device=dev).view(1, 3, 1, 1)

    @torch.no_grad()
    def __call__(self, bgr):
        x = torch.from_numpy(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).to(self.dev).permute(2, 0, 1)[None].float() / 255
        x = (x - self.mean) / self.std
        m = self.m
        x = m.maxpool(m.relu(m.bn1(m.conv1(x))))
        l2 = m.layer2(m.layer1(x))
        l3 = m.layer3(l2)
        # PatchCore: 이웃 3x3 평균으로 조각 특징을 조금 넓게 보고, layer3 를 layer2 크기로 키워 붙인다
        l2 = F.avg_pool2d(l2, 3, 1, 1)
        l3 = F.interpolate(F.avg_pool2d(l3, 3, 1, 1), size=l2.shape[-2:], mode="bilinear", align_corners=False)
        f = torch.cat([l2, l3], 1)[0]
        return f.half() if self.dev == "cuda" else f          # (C, h, w), stride 8


def nn_dist(f, bank, r, bank_sq=None):
    """f (C,h,w), bank (N,C,h,w) -> (h,w): 같은 자리 ±r 칸 안에서 가장 가까운 정상 조각까지의 거리.
    |f-b|^2 = |f|^2 + |b|^2 - 2 f.b, |b|^2 는 미리 계산(bank_sq)."""
    C, h, w = f.shape
    if bank_sq is None:
        bank_sq = (bank.float() ** 2).sum(1)
    bp = F.pad(bank, (r, r, r, r), mode="replicate")
    sp = F.pad(bank_sq[:, None], (r, r, r, r), mode="replicate")[:, 0]
    ff = (f.float() ** 2).sum(0)
    best = torch.full((h, w), float("inf"), device=f.device)
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            # einsum 은 이 GPU 에서 12배 느렸다(12/21 측정 2.3s vs 0.19s). 곱하고 더하기로
            dot = (bp[:, :, dy:dy + h, dx:dx + w] * f[None]).sum(1).float()
            best = torch.minimum(best, (sp[:, dy:dy + h, dx:dx + w] - 2 * dot).min(0).values)
    return (best + ff).clamp_min(0).sqrt()


# ---------------------------------------------------------------- 가짜 이물질
def _blob(v, c, rad, col, rng, shade=True):
    yy, xx = np.mgrid[:v.shape[0], :v.shape[1]]
    d = np.hypot(yy - c[1], xx - c[0])
    m = d < rad
    if shade:   # 가운데가 밝은 금속 느낌
        k = (1 - d[m] / rad)[:, None]
        v[m] = np.clip(np.array(col)[None] * (0.6 + 0.6 * k), 0, 255)
    else:
        v[m] = col
    return m


def add_object(img, kind, size_mm, rng, valid):
    """img 위 아무 자리(valid 안)에 가짜 이물질. 반환 (새 그림, 물체 마스크)."""
    v = img.copy().astype(np.float32)
    h, w = v.shape[:2]
    ys, xs = np.nonzero(valid)
    for _ in range(200):
        j = rng.integers(len(xs))
        cx, cy = int(xs[j]), int(ys[j])
        if valid[max(0, cy - 40):cy + 40, max(0, cx - 40):cx + 40].mean() > 0.95:
            break
    s = size_mm * PXMM
    mask = np.zeros((h, w), np.uint8)
    if kind == "screw":           # 나사 머리: 회색 금속 원 + 십자 홈
        m = _blob(v, (cx, cy), s / 2, (170, 170, 175), rng)
        cv2.line(v, (int(cx - s / 3), cy), (int(cx + s / 3), cy), (60, 60, 60), max(1, int(s / 10)))
        cv2.line(v, (cx, int(cy - s / 3)), (cx, int(cy + s / 3)), (60, 60, 60), max(1, int(s / 10)))
        mask[m] = 1
    elif kind == "solder":        # 납 덩어리: 밝은 은색 점
        m = _blob(v, (cx, cy), s / 2, (215, 215, 220), rng)
        mask[m] = 1
    elif kind == "wire":          # 전선 조각: 길이 size_mm, 굵기 0.6mm, 색 있는 피복
        col = [(30, 30, 200), (40, 200, 230), (20, 20, 20), (200, 200, 200)][rng.integers(4)]
        a = rng.uniform(0, np.pi)
        p0 = (int(cx - np.cos(a) * s / 2), int(cy - np.sin(a) * s / 2))
        p1 = (int(cx + np.cos(a) * s / 2), int(cy + np.sin(a) * s / 2))
        cv2.line(v, p0, p1, col, max(2, int(0.6 * PXMM)), cv2.LINE_AA)
        cv2.line(mask, p0, p1, 1, max(2, int(0.6 * PXMM)))
    elif kind in ("paper", "tape"):   # 종이(흰) / 검은 테이프 조각: 정사각형, 살짝 돌림
        col = (235, 235, 230) if kind == "paper" else (28, 30, 32)
        box = cv2.boxPoints(((cx, cy), (s, s), rng.uniform(0, 90))).astype(np.int32)
        cv2.fillPoly(v, [box], col)
        cv2.fillPoly(mask, [box], 1)
    v = np.clip(v, 0, 255).astype(np.uint8)
    # 경계를 조금 흐리게(카메라 초점) — 물체 근처만
    bl = cv2.GaussianBlur(v, (0, 0), 1.2)
    near = cv2.dilate(mask, np.ones((9, 9), np.uint8)) > 0
    v[near] = bl[near]
    return v, mask


def tape_roi(img, box_mm):
    v = img.copy()
    x0, y0, x1, y1 = pi._box_px(box_mm, v.shape)
    dx, dy = (x1 - x0) // 10, (y1 - y0) // 10
    v[y0 + dy:y1 - dy, x0 + dx:x1 - dx] = (28, 30, 32)
    m = np.zeros(v.shape[:2], np.uint8)
    m[y0 + dy:y1 - dy, x0 + dx:x1 - dx] = 1
    return v, m


# ---------------------------------------------------------------- 점수에서 빼는 곳
def valid_mask(img):
    """1 = 점수를 보는 곳. 라벨(+3mm), 가장자리, 기판 밖 잭은 뺀다. 원본(20px/mm) 크기."""
    h, w = img.shape[:2]
    v = np.ones((h, w), np.uint8)
    lab = pi.label_mask(img)
    k = int(2 * LABEL_MARGIN_MM * PXMM) | 1
    v[cv2.dilate(lab, np.ones((k, k), np.uint8)) > 0] = 0
    e = int(EDGE_MM * PXMM)
    v[:e] = v[-e:] = 0
    v[:, :e] = v[:, -e:] = 0
    for x0, y0, x1, y1 in IGNORE.values():
        v[int(y0 * PXMM):int(y1 * PXMM), int(x0 * PXMM):int(x1 * PXMM)] = 0
    return v


def small(m, shape):
    return cv2.resize(m.astype(np.uint8), (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST) > 0


# ---------------------------------------------------------------- 실행
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default="resnet18", choices=["resnet18", "wrn50"])
    ap.add_argument("--scale", type=float, default=0.5, help="입력 크기 (1.0 = 20px/mm, 0.5 = 10px/mm)")
    ap.add_argument("--r", type=int, default=2, help="같은 자리 근처 탐색 범위(특징 칸)")
    ap.add_argument("--per", type=int, default=3, help="보드당 가짜 이물질 사진 수(종류·크기마다)")
    ap.add_argument("--seen", action="store_true",
                    help="이미 본 보드 조건: 같은 보드의 다른 사진도 정상 묶음에 둔다(시험 사진 자신만 뺀다). "
                         "검사대는 라벨 붙은 정해진 보드만 돌리므로 운용 조건에 가깝다. 기본은 처음 보는 보드(같은 보드 빼기)")
    a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
    os.makedirs(OUT, exist_ok=True)
    rois = pi.load_rois()
    bank = pi.load_bank("jigcase", rois)
    fe = Feat(a.backbone, dev)
    imgs = [cv2.imread(os.path.join(bank.dir, r["file"])) for r in bank.index]
    boards = np.array(bank.boards)
    rs = lambda im: cv2.resize(im, None, fx=a.scale, fy=a.scale, interpolation=cv2.INTER_AREA)  # noqa: E731

    t0 = time.perf_counter()
    feats = torch.stack([fe(rs(im)) for im in imgs])          # (N,C,h,w)
    t_feat = (time.perf_counter() - t0) / len(imgs)
    N, C, fh, fw = feats.shape
    print(f"{dev} {a.backbone} scale {a.scale}: 특징 {C}x{fh}x{fw}, 1장 {t_feat * 1000:.0f}ms, "
          f"조각 1칸 = {8 / (PXMM * a.scale):.2f}mm, 메모리 {feats.numel() * feats.element_size() / 1e6:.0f}MB")
    valid = [valid_mask(im) for im in imgs]
    vsm = [small(v, (fh, fw)) for v in valid]

    feats_sq = (feats.float() ** 2).sum(1)

    def excl(i):
        """시험 사진 i 와 함께 정상 묶음·임계값에서 뺄 사진들"""
        return (np.arange(N) == i) if a.seen else (boards == boards[i])

    def score(img_feat, i):
        keep = torch.from_numpy(~excl(i)).to(feats.device)
        return nn_dist(img_feat, feats[keep], a.r, feats_sq[keep]).float().cpu().numpy()

    # 1) 정상 점수 지도 (같은 보드 빼기)
    t0 = time.perf_counter()
    nmap = np.stack([score(feats[i], i) for i in range(N)])        # (N,fh,fw)
    t_nn = (time.perf_counter() - t0) / N
    nmax = np.array([nmap[i][vsm[i]].max() for i in range(N)])
    print(f"비교 1장 {t_nn * 1000:.0f}ms. 정상 최대 점수: 중앙 {np.median(nmax):.2f}, 최대 {nmax.max():.2f}")

    # 2) 가짜 이물질·가림 점수 지도 (한 번만 계산하고 임계 방식을 바꿔 가며 평가)
    rng = np.random.default_rng(1221)
    tests = [("screw", 3.0), ("screw", 2.0), ("solder", 1.5), ("solder", 1.0), ("wire", 8.0), ("wire", 4.0),
             ("paper", 3.0), ("paper", 1.5), ("tape", 3.0), ("tape", 1.5)]
    ub = sorted(set(boards))
    cases = []                       # (이름, 보드, 사진 번호, 점수 지도, 물체 마스크(작은 크기))
    for kind, sz in tests:
        for b in ub:
            ids = np.nonzero(boards == b)[0]
            for i in rng.choice(ids, size=min(a.per, len(ids)), replace=False):
                v, m = add_object(imgs[i], kind, sz, rng, valid[i])
                d = score(fe(rs(v)), i)
                cases.append((f"{kind}_{sz}mm", b, i, d, small(cv2.dilate(m, np.ones((21, 21), np.uint8)), d.shape), v))
    for nm, r in rois.items():
        for b in ub:
            i = np.nonzero(boards == b)[0][0]
            v, m = tape_roi(imgs[i], r["box_mm"])
            cases.append((f"cover_{nm}", b, i, score(fe(rs(v)), i), small(m, (fh, fw)), None))
    print(f"시험 사진 {len(cases)}장 점수 계산 끝 ({time.perf_counter() - t0:.0f}s)")

    # 헤더(검사 대상 아님, 높이 8.5mm 라 시차가 큼)를 점수에서 빼는 마스크
    hdr = np.ones((fh, fw), bool)
    k = fh / imgs[0].shape[0]
    for nm in ("header_digital", "header_bottom"):
        x0, y0, x1, y1 = pi.ANOM_IGNORE_MM[nm]
        hdr[int(y0 * PXMM * k):int(np.ceil(y1 * PXMM * k)), int(x0 * PXMM * k):int(np.ceil(x1 * PXMM * k))] = False
    V = np.stack(vsm)

    chip = np.zeros((fh, fw), bool)
    x0, y0, x1, y1 = pi.CHIP_BODY_MM
    chip[int((y0 - 1) * PXMM * k):int(np.ceil((y1 + 1) * PXMM * k)), int((x0 - 1) * PXMM * k):int(np.ceil((x1 + 1) * PXMM * k))] = True

    def variants(i):
        """임계 방식들. 시험 사진(처음 보는 보드 조건이면 그 보드 전체)은 쓰지 않는다. 반환 {이름: (임계 지도, 쓰는 자리)}"""
        o = ~excl(i)
        allv = {}
        for tag, use in (("", None), ("+헤더 뺌", hdr)):
            vv = V[o] if use is None else V[o] & use[None]
            mx = np.array([nmap[j][vv[n]].max() for n, j in enumerate(np.nonzero(o)[0])])
            allv[f"전체 최대{tag}"] = (np.full((fh, fw), mx.max()), use)
            loc = np.max(np.where(vv, nmap[o], 0), axis=0)
            locd = cv2.dilate(loc, np.ones((3, 3), np.uint8))           # 한 칸 밀려도 같은 자리로
            for kk in (1.2, 1.4):
                allv[f"자리별 최대(3x3)x{kk}, 하한 중앙{tag}"] = (np.maximum(locd * kk, np.median(mx)), use)
            t = np.maximum(locd * 1.2, np.median(mx))
            t[chip] = np.maximum(t[chip], mx.max())        # 칩 윗면(각인이 칩마다 다름)은 전체 최대 이상
            allv[f"자리별 x1.2, 칩 윗면은 전체 최대{tag}"] = (t, use)
        return allv

    names = list(variants(0))
    stat = {n: {"fp": 0, "det": {}} for n in names}
    cache = {}

    def getv(i):
        key = i if a.seen else boards[i]
        if key not in cache:
            cache[key] = variants(i)
        return cache[key]
    over = lambda d, thr_use, valid_i: bool(((d > thr_use[0]) & valid_i & (True if thr_use[1] is None else thr_use[1])).any())  # noqa: E731
    for i in range(N):
        for n in names:
            stat[n]["fp"] += over(nmap[i], getv(i)[n], vsm[i])
    for nm, b, i, d, m, _ in cases:
        for n in names:
            st = stat[n]["det"].setdefault(nm, [0, 0])
            st[0] += over(d, getv(i)[n], vsm[i])
            st[1] += 1
    print()
    for n in names:
        print(f"[{n}] 정상 오검출 {stat[n]['fp']}/{N}")
        print("   " + "  ".join(f"{k} {v[0]}/{v[1]}" for k, v in stat[n]["det"].items()))

    # 예시 그림 (첫 번째 방식 기준 아님: 점수 지도 / 정상 최대)
    shown = 0
    for nm, b, i, d, m, v in cases:
        if v is None or shown >= 6 or not nm.endswith(("2.0mm", "1.5mm")):
            continue
        g = getv(i)[names[0]][0].max()
        dd = np.where(vsm[i], d, 0)
        hh = cv2.applyColorMap(cv2.resize((np.clip(dd / g, 0, 1.3) / 1.3 * 255).astype(np.uint8),
                                          (v.shape[1], v.shape[0])), cv2.COLORMAP_JET)
        cv2.imwrite(os.path.join(OUT, f"ex_{nm}_{b}.jpg"), np.hstack([v, cv2.addWeighted(v, 0.5, hh, 0.5, 0)]))
        shown += 1
    summ = {"seen": a.seen, "backbone": a.backbone, "scale": a.scale, "r": a.r, "device": dev, "feat_ms": t_feat * 1000,
            "nn_ms": t_nn * 1000, "feat_shape": [C, fh, fw], "n_normal": N,
            "normal_max_median": float(np.median(nmax)), "variants": stat}
    with open(os.path.join(OUT, f"summary_{a.backbone}_{a.scale}{'_seen' if a.seen else ''}.json"), "w", encoding="utf-8") as fp:
        json.dump(summ, fp, ensure_ascii=False, indent=1)
    print("저장:", OUT)


if __name__ == "__main__":
    main()
