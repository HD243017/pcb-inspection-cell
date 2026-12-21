"""책상 검사 테스트 2단계: 부품 유무(3번) + ATmega328P 방향(4번) + 이상 영역 지도

방식
  1) desk_inspect 로 기판을 찾아 정면 좌표(20px/mm, USB 왼쪽)로 편다 (warp)
  2) 정상 기판 여러 장(보드 5장 x 여러 번 놓기)을 기준 묶음(bank)으로 만든다.
     bank 는 기준 한 장(golden.png)에 ECC 로 맞춘 정상 warp 들이다.
  3) 검사 사진을 golden 에 ECC 로 미세 정렬한다
  4) 부품 ROI(rois.json, mm 좌표)마다 bank 의 같은 조각들과 정규화 상관(NCC)을 ±SEARCH_MM 에서 구해
     **가장 닮은 정상 조각의 점수**를 쓴다. 점수 >= thr 이면 "있음".
     보드마다 부품 인쇄·위치가 조금씩 달라도, 정상 중 하나와 닮으면 통과한다.
  5) 칩 방향: bank 칩 몸통 조각과 그것을 180° 돌린 조각 중 어느 쪽과 더 닮았는지 비교
  6) 이상 영역 지도: 고주파 이미지에서 "가장 닮은 정상과의 차이"를 픽셀마다 구해 큰 덩어리를 표시.
     ROI 밖의 불량(이물, 브리지 등, 아직 모르는 불량) 후보를 찾는 참고용. PASS/FAIL 에는 넣지 않는다.
     라벨 종이(보드마다 다름), 튀어나온 잭, 헤더(시차가 큼)는 뺀다.
  7) 임계값은 감으로 정하지 않는다. bank 를 만들 때 "보드 하나 빼고 나머지로 검사"(leave-one-board-out)를
     해서 정상 점수 분포를 구하고, 그 최솟값 - THR_MARGIN 을 ROI별 임계값으로 쓴다(thresholds.json).
     처음 보는 보드(불량 보드 등)를 검사하는 상황과 같은 조건이라 정직한 추정이다.

실행 (cmd, venv 활성화 후)
  python parts_inspect.py bank --light off
      desk_results.csv 에서 light=off, defect=none, ID·외곽 OK 인 사진으로 bank_off\\ 생성 + 임계값 계산
      --light off,stand 처럼 여러 조명을 묶을 수 있다 (bank_off+stand\\)
  python parts_inspect.py roiedit --light jig56 [사진_raw.png]
      정면으로 편 사진 위에서 ROI 를 마우스로 다시 그린다(사진을 안 주면 그 조건의 최근 정상 사진).
      s 로 저장하면 rois.json 과 roi_ref.png 가 바뀐다(이전 것은 rois_before_*.json, roi_ref_before_*.png)
  python parts_inspect.py rois --light off
      bank(없으면 golden) 위에 ROI를 그려 rois_off.png 저장. 칸이 부품과 어긋나면 rois.json 수치를 고친다
  python parts_inspect.py run --light off [--bank off] [--defect 이름] 파일...
      저장한 원본(_raw.png)을 검사 -> parts_rerun.csv, 파일명_parts.jpg
      --bank 를 주면 다른 조명의 bank 로 검사한다 (조명 민감도 확인용)
  python parts_inspect.py eval --light off
      시험 사진을 지금 bank·임계값으로 다시 검사해 오검출률·검출률 표 -> eval_results.csv, eval_summary.csv
      --defect 이름 규칙: none_test(정상 시험), cover_<ROI>, half_<ROI>, chip_lift, foreign
      틀린 사진은 eval_fail\\ 에 표시 이미지로 저장
      --noid 1 : 라벨(ID)을 못 읽어도 부품 판정을 한다(시험용. 실제 운용에서는 ID 없으면 재검사)
  python parts_inspect.py summary [parts_results.csv]
      조건·ROI별 집계 -> parts_summary.csv
  python parts_inspect.py golden --light off [--n 1]
      (예전 방식) bank 없이 쓸 기준 한 장 golden_off.png 생성

desk_inspect.py live 에서 space 를 누르면, 현재 조명의 bank(또는 golden)가 있을 때 이 검사도 함께 돌고
parts_results.csv 에 기록된다.
"""
import csv
import glob
import json
import os
import sys
import time

import cv2
import numpy as np

import os, sys  # noqa: E401  프로젝트 루트(paths.py) 찾기
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import paths  # noqa: E402
import desk_inspect as di  # noqa: E402

ROIS_JSON = paths.config("rois.json")
ROI_REF = paths.config("roi_ref.png")      # ROI 좌표를 잰 기준 사진(11/23, 카메라 117mm, PCB-00). bank 기준 사진을 여기에 맞춘다
PARTS_CSV = paths.data("parts_results.csv")
RERUN_CSV = paths.eval_out("parts_rerun.csv")
PXMM = di.WARP_PXMM
SEARCH_MM = 1.0          # 정렬 후 남는 오차를 흡수할 탐색 범위
DEFAULT_THR = 0.5        # bank 임계값이 없을 때 쓰는 있음/없음 NCC 임계값 (rois.json)
THR_MARGIN = 0.10        # bank 임계값 = 정상 최소 점수 - 이 값 (12/7 0.05->0.10: 처음 보는 보드가 0.01 차로 걸려서, 사용자 결정)
THR_FLOOR = 0.15         # 임계값 하한 (정상 점수가 너무 낮게 나와도 이 아래로는 안 내린다)
ORIENT_MARGIN = 0.10     # 방향 판정: 두 점수 차가 이보다 커야 확정
CHECK_ORIENTATION = False  # 칩 역삽 판정. 책상 조명에서 정상과 180° 돌린 칩의 점수가 겹쳐 일단 뺀다(2026-11-20)
MIN_ECC = 0.6            # bank 에 넣을 사진의 최소 정렬 점수
CHIP = "atmega328p"
CHIP_BODY_MM = [30.0, 34.2, 65.0, 40.3]   # 칩 몸통 안쪽(핀 제외)
CHIP_END_MM = 7.0        # 방향 판정은 몸통 양 끝 이 길이만 본다(홈·1번 점). 가운데 각인은 칩마다 달라서 뺀다
PIN_ROW_MM = [30.0, 30.0, 65.0, 36.0]     # 칩 윗줄 핀을 찾을 범위
PIN_PITCH_MM = 2.54
CHIP_H_MARGIN = 1.0      # 칩 높이 임계값 = 정상 최대 + 이 값(mm)
ALIGN_MAX_SCALE = 0.06   # ECC 결과 배율이 이보다 많이 바뀌면 정렬 실패로 본다 (외곽 warp 는 세로가 4% 정도 틀릴 수 있다)
ALIGN_MAX_SHIFT_MM = 3.0
ALIGN_MASK_CHIP = False  # ECC 정렬에서 칩 자리를 가린다 (11/23 시험: 오검출에 효과 없어 끔)
ALIGN_CHIP_MM = [28.5, 31.5, 67.5, 43.0]
OUTLIER_K = 5.0          # bank 이상 사진: ROI 점수가 (중앙값 - K x MAD) 아래인 ROI 가
SUSPECT_DROP = 0.15     # [확인 필요] 경고: 정상 중앙값보다 이만큼 이상 낮은 ROI (11/23 테이프 사례는 0.4~0.5 차이)
OUTLIER_N = 3            # 이 개수 이상이면 정렬 실패 사진으로 보고 bank 에서 뺀다
ROI_BLUR_PX = 4.0        # ROI 비교 전 흐림(px, 0.2mm). roi_feat 참고
HP_SIGMA = 8.0           # 고주파 필터 크기(px, 0.4mm). 조명 기울기 제거용

MATCH_THREADS = max(1, (os.cpu_count() or 2) // 2)  # 템플릿 매칭 스레드 수 = 물리 코어 수 (12/21 측정: 6 이 12·16 보다 빠름)
MATCH_CHUNK = 12        # 한 작업이 맡는 정상 조각 수

ANOM_SCALE = 0.5         # 이상 지도는 1/2 크기에서 계산 (10px/mm)
ANOM_BLUR = 3.0          # 차이 지도 흐림(1/2 크기 px). 남는 정렬 오차·잡음 억제
ANOM_EDGE_MM = 1.5       # 기판 가장자리는 warp 오차가 커서 뺀다
ANOM_THR_K = 1.0         # 이상 후보 임계값 = 정상(leave-one-board-out) 최대 피크 x 이 값
                         # 이상 지도는 참고용(후보 위치 표시)이고 PASS/FAIL 에는 넣지 않는다.
                         # 책상에서는 높은 부품의 시차 때문에 정상 피크가 커서 분리가 약하다(지그에서 다시 평가)
ANOM_MIN_AREA_MM2 = 0.5  # 이보다 작은 덩어리는 무시
# 이상 지도에서 빼는 곳(mm). 기판 밖으로 튀어나온 잭은 높이 때문에 놓을 때마다 모양이 달라지고,
# 헤더는 검사 대상에서 뺐다.
ANOM_IGNORE_MM = {
    "usb_jack":       [0.0, 4.0, 10.5, 22.5],
    "dc_jack":        [0.0, 38.5, 12.5, 53.3],
    "header_digital": [17.0, 0.0, 68.6, 6.0],     # 헤더는 높아서(8.5mm) 기판 위치에 따라 윗면이 밀려 보인다(시차)
    "header_bottom":  [26.0, 47.0, 68.6, 53.3],
}

# 정면 좌표(mm), 원점 = 기판 좌상단(USB 쪽 위), x 오른쪽, y 아래. 20px/mm warp 이미지에서 눈으로 잡은 값
DEFAULT_ROIS = {
    "atmega328p":     [28.5, 31.5, 66.0, 42.5],
    "crystal_16mhz":  [14.5, 24.0, 26.0, 29.5],
    "cap_left":       [14.5, 40.0, 22.5, 48.0],
    "cap_right":      [22.5, 39.5, 29.8, 48.0],
    "usb_chip_16u2":  [18.5, 14.8, 24.8, 21.8],
    "regulator":      [3.6, 31.6, 13.0, 39.0],    # 오른쪽 핀 3개 + 왼쪽 큰 방열 탭까지
    "fuse":           [2.5, 23.0, 6.6, 29.4],     # 폴리퓨즈(A050)
    "opamp":          [17.3, 30.8, 23.3, 34.8],
    "reset_button":   [3.5, 0.3, 11.0, 5.5],
    "icsp_16u2":      [15.5, 2.5, 23.8, 9.8],
    "icsp_main":      [62.3, 21.5, 67.5, 30.0],
}

FIELDS = ["time", "file", "board", "light", "bank", "defect", "align_ok", "ecc", "item", "roi",
          "score", "score_alt", "thr", "verdict", "shift_px"]


def fix_path(p):
    """CSV 에 적힌 사진 경로(윈도우 'shots\\...', data/ 기준 상대 경로)를 실제 경로로."""
    return paths.resolve_data(p)


def load_rois(path=ROIS_JSON):
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fp:
            json.dump({k: {"box_mm": v, "thr": DEFAULT_THR} for k, v in DEFAULT_ROIS.items()}, fp, indent=1)
        print("기본 ROI 생성:", path)
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def golden_path(light):
    return os.path.join(paths.BANKS, f"golden_{light}.png")


def bank_dir(light):
    return os.path.join(paths.BANKS, "bank_" + light.replace(",", "+"))


def board_name(id_):
    return f"PCB-{int(id_):02d}" if id_ not in ("", None) else "unknown"


def _box_px(box_mm, shape):
    h, w = shape[:2]
    x0, y0, x1, y1 = [int(round(v * PXMM)) for v in box_mm]
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def chip_end_boxes(shape):
    x0, y0, x1, y1 = CHIP_BODY_MM
    return (_box_px([x0, y0, x0 + CHIP_END_MM, y1], shape), _box_px([x1 - CHIP_END_MM, y0, x1, y1], shape))


# ---------------------------------------------------------------- 정렬
def warp_raw(img, expect=None):
    """원본 -> 정면 warp. 방향(라벨)을 못 정하면 None."""
    row, geo = di.inspect(img, expect, photo=False)   # 밝기·반사 기록은 판정에 안 쓴다
    if geo["quad"] is None or not geo["oriented"]:
        return None, row, geo
    return di.warp_board(img, geo["quad"]), row, geo


def highpass(img, sigma=HP_SIGMA):
    """조명 기울기(저주파)를 빼고 윤곽·글자(고주파)만 남긴 float32 이미지.
    조명 방향이 바뀌어도(기판 180° 회전, 측면 조명) 비교가 흔들리지 않게 한다."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) if img.ndim == 3 else img.astype(np.float32)
    return g - cv2.GaussianBlur(g, (0, 0), sigma)


def _align_gray(img, mask):
    """ECC 입력: 1/2 크기 회색조. 라벨·헤더처럼 보드마다 다르거나 시차가 큰 곳은 기판 평균 밝기로 칠한다.
    (라벨은 크고 대비가 커서 그대로 두면 ECC 가 라벨 위치에 끌려가 기판 전체가 몇 % 늘어난다)"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g[mask > 0] = int(np.median(g[mask == 0]))
    return cv2.resize(g, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def _align_mask(img):
    m = label_mask(img)
    for nm in ("header_digital", "header_bottom"):
        x0, y0, x1, y1 = [int(v * PXMM) for v in ANOM_IGNORE_MM[nm]]
        m[y0:y1, x0:x1] = 255
    if ALIGN_MASK_CHIP:
        # 칩은 기판에서 가장 큰 검은 덩어리라, 빠지거나 들뜨면 ECC 가 끌려가 주변 ROI 까지 점수가 떨어진다(11/23 칩 뽑은 사진 4건)
        x0, y0, x1, y1 = [int(v * PXMM) for v in ALIGN_CHIP_MM]
        m[y0:y1, x0:x1] = 255
    return cv2.dilate(m, np.ones((15, 15), np.uint8))


def align(warp, golden, golden_mask=None):
    """ECC(affine)로 golden 좌표에 맞춘다. 1/2 크기에서 구하고 원본 크기에 적용.
    결과 변환이 비정상(배율 ±ALIGN_MAX_SCALE, 이동 ALIGN_MAX_SHIFT_MM 초과)이면 정렬하지 않은 warp 를 돌려준다."""
    m = _align_mask(warp) | (golden_mask if golden_mask is not None else _align_mask(golden))
    gs, ts = _align_gray(golden, m), _align_gray(warp, m)
    M = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5)
    try:
        cc, M = cv2.findTransformECC(gs, ts, M, cv2.MOTION_AFFINE, crit, None, 5)
    except cv2.error:
        return warp, False, 0.0
    M[:, 2] *= 2
    sc = np.linalg.norm(M[:, :2], axis=0)
    if np.abs(sc - 1).max() > ALIGN_MAX_SCALE or np.abs(M[:, 2]).max() > ALIGN_MAX_SHIFT_MM * PXMM:
        return warp, False, float(cc)
    out = cv2.warpAffine(warp, M, (golden.shape[1], golden.shape[0]),
                         flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    return out, True, float(cc)


# ---------------------------------------------------------------- 칩 들뜸 (2D 배율로 높이 추정)
def pin_pitch_px(warp):
    """ATmega328P 윗줄 핀 간격(px). 핀 줄의 밝기 주기를 2.54mm 근처에서 찾는다."""
    g = cv2.cvtColor(warp, cv2.COLOR_BGR2GRAY).astype(np.float32)
    x0, y0, x1, y1 = [int(v * PXMM) for v in PIN_ROW_MM]
    y = y0 + int(np.argmax(g[y0:y1, x0:x1].mean(axis=1)))
    p = g[y - 5:y + 5, x0:x1].mean(axis=0)
    p = p - p.mean()
    k = np.arange(len(p))
    ts = np.arange(0.85, 1.25, 0.001) * PIN_PITCH_MM * PXMM
    pw = [abs(np.sum(p * np.exp(-2j * np.pi * k / t))) for t in ts]
    return float(ts[int(np.argmax(pw))])


def chip_height(warp, row):
    """핀 줄이 기판 면보다 얼마나 크게 찍혔는지로 칩 윗면 높이(mm)를 추정한다.
    높이 h 에 있는 것은 D/(D-h) 배 커 보인다(D = 카메라~기판 거리). 기준 배율은 기판 면에 붙은 라벨로 잡는다.
    칩이 소켓에서 들뜨면 h 가 커진다. 반환: (높이 mm, 배율)"""
    pq = row.get("pxmm_quad") or row.get("pxmm_board")   # 펴기에 쓴 사각형의 배율
    if not row.get("pxmm_label") or not pq:
        return None, None
    ratio = pin_pitch_px(warp) / (PIN_PITCH_MM * PXMM) * float(pq) / float(row["pxmm_label"])
    dist = di.FX / float(row["pxmm_label"])
    return dist * (1 - 1 / ratio), ratio


def label_mask(aligned):
    """정렬된 warp 에서 ID 라벨 종이 영역(255). 라벨은 보드마다 글자가 달라서 이상 지도에서 뺀다."""
    gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
    rid = di.read_id(gray)
    if rid["corners"] is None:
        return np.zeros(gray.shape, np.uint8)
    return di.label_paper_mask(cv2.cvtColor(aligned, cv2.COLOR_BGR2HSV), rid["corners"])


def _small_hp(aligned):
    return cv2.resize(highpass(aligned), None, fx=ANOM_SCALE, fy=ANOM_SCALE, interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- 기준 묶음(bank)
class Bank:
    """정상 warp 묶음. ROI 조각, 칩 몸통 조각, 1/2 크기 고주파 이미지만 메모리에 둔다."""

    def __init__(self, d, rois):
        self.dir, self.rois = d, rois
        self.golden = cv2.imread(os.path.join(d, "golden.png"))
        self.golden_mask = _align_mask(self.golden)
        with open(os.path.join(d, "index.csv"), encoding="utf-8-sig") as fp:
            self.index = list(csv.DictReader(fp))
        self.boards = [r["board"] for r in self.index]
        self.srcs = [os.path.normcase(os.path.abspath(fix_path(r["src"]))) for r in self.index]
        self.tpl = {k: [] for k in rois}
        self.chip, self.small = [], []
        mask = np.zeros(self.golden.shape[:2], np.uint8)
        for r in self.index:
            img = cv2.imread(os.path.join(d, r["file"]))
            hp = highpass(img)
            fc = {("hp", 0): hp}
            for k, v in rois.items():
                x0, y0, x1, y1 = _box_px(v["box_mm"], hp.shape)
                self.tpl[k].append(roi_feat(img, v, fc)[y0:y1, x0:x1].copy())
            bl, br = chip_end_boxes(hp.shape)
            self.chip.append((hp[bl[1]:bl[3], bl[0]:bl[2]].copy(), hp[br[1]:br[3], br[0]:br[2]].copy()))
            self.small.append(cv2.resize(hp, None, fx=ANOM_SCALE, fy=ANOM_SCALE, interpolation=cv2.INTER_AREA))
            mask |= label_mask(img)
        self.label_mask = mask
        # 회전한 조각은 검사 때마다 만들지 않고 미리 만들어 둔다(같은 함수라 결과는 같다)
        self.tpl_r180 = {k: [cv2.rotate(t, cv2.ROTATE_180) for t in self.tpl[k]]
                         for k, v in rois.items() if v.get("rot180_ok")}
        self.tpl_rot = {k: {deg: [_rot_tpl(t, deg) for t in self.tpl[k]] for deg in v.get("rot_search_deg", [])}
                        for k, v in rois.items() if v.get("rot_search_deg")}
        tp = os.path.join(d, "thresholds.json")
        self.thr = {}
        if os.path.exists(tp):
            with open(tp, encoding="utf-8") as fp:
                self.thr = json.load(fp)

    def allowed(self, exclude_board=None, exclude_src=None):
        """비교에 쓸 bank 번호. 같은 원본 사진은 항상 뺀다(자기 자신과 비교하면 1.0)."""
        ex = os.path.normcase(os.path.abspath(fix_path(exclude_src))) if exclude_src else None
        idx = [i for i in range(len(self.index)) if self.srcs[i] != ex]
        if exclude_board:
            other = [i for i in idx if self.boards[i] != exclude_board]
            if other:
                return other
        return idx

    def roi_thr(self, name):
        t = self.thr.get("roi", {}).get(name)
        return float(t["thr"]) if t else float(self.rois[name].get("thr", DEFAULT_THR))

    def anom_thr(self):
        return float(self.thr.get("anomaly", {}).get("thr", 0)) or None


_BANK_CACHE = {}


def load_bank(name, rois):
    d = bank_dir(name)
    if not os.path.exists(os.path.join(d, "index.csv")):
        return None
    key = (d, os.path.getmtime(os.path.join(d, "index.csv")), json.dumps(rois, sort_keys=True))
    if key not in _BANK_CACHE:
        _BANK_CACHE.clear()
        _BANK_CACHE[key] = Bank(d, rois)
    return _BANK_CACHE[key]


# ---------------------------------------------------------------- 판정
def _match(test_g, tpl, box):
    x0, y0, x1, y1 = box
    s = int(SEARCH_MM * PXMM)
    h, w = test_g.shape
    area = test_g[max(0, y0 - s):min(h, y1 + s), max(0, x0 - s):min(w, x1 + s)]
    res = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(res)
    dx = loc[0] - (x0 - max(0, x0 - s))
    dy = loc[1] - (y0 - max(0, y0 - s))
    return float(mx), float(np.hypot(dx, dy))


def roi_feat(img, r, cache):
    """ROI 비교에 쓰는 이미지. 기본은 고주파(hp)를 ROI_BLUR_PX 로 흐린 것.
    - 흐림: 각인 글자·핀 끝 반사처럼 보드마다 다른 잔무늬를 줄이고 부품 윤곽을 본다 (11/23 실험: 크리스탈 정상 최저 0.29 -> 0.84)
    - feature "gray": 고주파는 큰 덩어리 밝기(검은 헤더 블록 등)를 지우므로, 그게 핵심인 ROI 는 회색조로 본다"""
    fill = tuple(tuple(f) for f in r.get("fill_mm", []))
    key = (r.get("feature", "hp"), r.get("blur_px", ROI_BLUR_PX), fill)
    if key not in cache:
        mode, b, _ = key
        if mode == "gray":
            base = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        else:
            base = cache[("hp", 0)] if ("hp", 0) in cache else highpass(img)
        if fill:
            # fill_mm: 부품 각인처럼 제조사마다 다른 칸을 그 칸의 중앙값(회색조) 또는 0(고주파)으로 채워 비교에서 뺀다.
            # 중앙값으로 채우면 글자는 사라지고 "검은 몸통이 있다/없다"는 밝기 차이는 남는다
            base = base.copy()
            for fb in fill:
                x0, y0, x1, y1 = _box_px(fb, base.shape)
                base[y0:y1, x0:x1] = float(np.median(base[y0:y1, x0:x1])) if mode == "gray" else 0.0
        cache[key] = cv2.GaussianBlur(base, (0, 0), b) if b else base
    return cache[key]


def _rot_tpl(t, deg):
    """조각을 중심 기준으로 deg 만큼 돌린다(가장자리는 복제)."""
    h, w = t.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    return cv2.warpAffine(t, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _best(test_g, tpls, box):
    """여러 정상 조각 중 가장 닮은 것의 (점수, 이동량, 번호)"""
    best = (-1.0, 0.0, -1)
    for i, t in tpls:
        s, sh = _match(test_g, t, box)
        if s > best[0]:
            best = (s, sh, i)
    return best


def anomaly_map(aligned, bank, idx):
    """가장 닮은 정상과의 고주파 차이(1/2 크기). 라벨·가장자리는 0."""
    t = _small_hp(aligned)
    d = None                                   # 가장 닮은 정상과의 차이 = 차이의 최솟값 (쌓지 않고 바로 줄인다)
    for i in idx:
        e = cv2.absdiff(t, bank.small[i])
        d = e if d is None else cv2.min(d, e)
    d = cv2.GaussianBlur(d, (0, 0), ANOM_BLUR)
    m = cv2.resize(bank.label_mask | label_mask(aligned), (d.shape[1], d.shape[0]),
                   interpolation=cv2.INTER_NEAREST)
    d[cv2.dilate(m, np.ones((7, 7), np.uint8)) > 0] = 0
    e = int(ANOM_EDGE_MM * PXMM * ANOM_SCALE)
    d[:e, :] = d[-e:, :] = 0
    d[:, :e] = d[:, -e:] = 0
    k = PXMM * ANOM_SCALE
    for x0, y0, x1, y1 in ANOM_IGNORE_MM.values():
        d[int(y0 * k):int(y1 * k) + 1, int(x0 * k):int(x1 * k) + 1] = 0
    return d


def anomaly_blobs(d, thr, rois):
    """임계값을 넘는 덩어리 목록 (mm 박스, 피크, 겹치는 ROI)"""
    n, lab, st, _ = cv2.connectedComponentsWithStats((d > thr).astype(np.uint8))
    k = 1.0 / (PXMM * ANOM_SCALE)
    out = []
    for j in range(1, n):
        x, y, w, h, a = st[j]
        if a * k * k < ANOM_MIN_AREA_MM2:
            continue
        box = [x * k, y * k, (x + w) * k, (y + h) * k]
        hit = [nm for nm, r in rois.items() if not (box[2] < r["box_mm"][0] or box[0] > r["box_mm"][2]
                                                     or box[3] < r["box_mm"][1] or box[1] > r["box_mm"][3])]
        out.append({"box_mm": box, "peak": float(d[lab == j].max()), "area_mm2": a * k * k, "rois": hit})
    return sorted(out, key=lambda b: -b["peak"])


_POOL = None


def _pool():
    global _POOL
    if _POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(MATCH_THREADS, thread_name_prefix="match")
    return _POOL


def _match_many(jobs):
    """jobs: [(test_g, [tpl, ...], box), ...] -> 각 job 의 [(점수, 이동량), ...].
    정상 조각을 MATCH_CHUNK 개씩 나눠 스레드로 돌린다. 계산 자체는 _match 그대로라 점수는 순차 계산과 같다."""
    parts = []
    for j, (tg, tpls, box) in enumerate(jobs):
        for a in range(0, len(tpls), MATCH_CHUNK):
            parts.append((j, a, tg, tpls[a:a + MATCH_CHUNK], box))
    fut = [_pool().submit(lambda q: [_match(q[2], t, q[4]) for t in q[3]], q) for q in parts]
    out = [[None] * len(jb[1]) for jb in jobs]
    for q, f in zip(parts, fut):
        out[q[0]][q[1]:q[1] + len(q[3])] = f.result()
    return out


def _pick(scores, ids):
    """_best 와 같은 규칙: 앞에서부터 보며 더 큰 점수만 바꾼다(같으면 먼저 것)."""
    best = (-1.0, 0.0, -1)
    for (s, sh), i in zip(scores, ids):
        if s > best[0]:
            best = (s, sh, i)
    return best


def _presence_bank(aligned, rois, bank, idx, tc):
    """bank 와 ROI 비교. 모든 ROI·각도의 매칭을 한꺼번에 스레드로 돌리고, 고르는 순서는 예전 반복문과 같게 한다."""
    jobs, plan = [], []
    for name, r in rois.items():
        box = _box_px(r["box_mm"], tc[("hp", 0)].shape)
        tf = roi_feat(aligned, r, tc)
        tpls = [bank.tpl[name][i] for i in idx]
        ids = list(idx)
        if r.get("rot180_ok"):
            tpls += [bank.tpl_r180[name][i] for i in idx]
            ids += list(idx)
        jobs.append((tf, tpls, box))
        rot = []
        for deg in r.get("rot_search_deg", []):
            jobs.append((tf, [bank.tpl_rot[name][deg][i] for i in idx], box))
            rot.append(deg)
        plan.append((name, box, ids, rot))
    res = _match_many(jobs)
    out, j = {}, 0
    for name, box, ids, rot in plan:
        score, shift, bi = _pick(res[j], ids)
        j += 1
        deg_used = 0.0
        for deg in rot:
            s, sh, i = _pick(res[j], idx)
            j += 1
            if s > score:
                score, shift, bi, deg_used = s, sh, i, deg
        out[name] = (score, shift, bi, deg_used, box)
    return out


def check_warp(aligned, ref, rois, bank=None, idx=None):
    """정렬된 warp 한 장 검사. ref = bank 또는 golden 이미지. ROI별 (판정, 근거 수치) 목록 반환."""
    tg = highpass(aligned)
    tc, gc = {("hp", 0): tg}, {}
    if bank is None:
        gg = highpass(ref)
    out = []
    # 극성 없는 부품(rot180_ok, 폴리퓨즈 등)은 180° 돌린 정상 조각과도, 긴 부품(rot_search_deg, 칩 소켓)은
    # 0.5~1° 돌린 조각과도 비교한다(보드마다 비뚤게 납땜된 것이 있다. 37mm 칩이면 1°에 끝이 0.6mm 어긋난다)
    pres = _presence_bank(aligned, rois, bank, idx, tc) if bank is not None else {}
    for name, r in rois.items():
        box = _box_px(r["box_mm"], tg.shape)
        if bank is not None:
            score, shift, bi, rot, box = pres[name]
            thr = bank.roi_thr(name)
        else:
            score, shift = _match(roi_feat(aligned, r, tc), roi_feat(ref, r, gc)[box[1]:box[3], box[0]:box[2]], box)
            bi, thr, rot = -1, float(r.get("thr", DEFAULT_THR)), 0.0
        out.append({"item": "presence", "roi": name, "score": score, "score_alt": rot if rot else "", "thr": thr,
                    "verdict": "present" if score >= thr else "missing", "shift_px": shift, "box": box,
                    "ref": bank.boards[bi] if bank is not None and bi >= 0 else ""})
        if name == CHIP and CHECK_ORIENTATION:
            # 방향은 칩 몸통 양 끝(홈·1번 점)만 본다. 가운데 각인은 칩마다 달라 방향 정보보다 잡음이 크다.
            # 정방향: 왼끝<->왼끝, 오른끝<->오른끝 / 역방향: 왼끝<->180° 돌린 오른끝, 오른끝<->180° 돌린 왼끝
            bl, br = chip_end_boxes(tg.shape)
            if bank is not None:
                L = [(i, bank.chip[i][0]) for i in idx]
                R = [(i, bank.chip[i][1]) for i in idx]
            else:
                L = [(0, gg[bl[1]:bl[3], bl[0]:bl[2]])]
                R = [(0, gg[br[1]:br[3], br[0]:br[2]])]
            rot = lambda lst: [(i, cv2.rotate(t, cv2.ROTATE_180)) for i, t in lst]
            s0 = (_best(tg, L, bl)[0] + _best(tg, R, br)[0]) / 2
            s180 = (_best(tg, rot(R), bl)[0] + _best(tg, rot(L), br)[0]) / 2
            ob = _box_px(CHIP_BODY_MM, tg.shape)
            if score < thr:
                v = "absent"
            elif s0 - s180 >= ORIENT_MARGIN:
                v = "normal"
            elif s180 - s0 >= ORIENT_MARGIN:
                v = "reversed"
            else:
                v = "unknown"
            out.append({"item": "orientation", "roi": name, "score": s0, "score_alt": s180,
                        "thr": ORIENT_MARGIN, "verdict": v, "shift_px": shift, "box": ob})
    if bank is not None:
        d = anomaly_map(aligned, bank, idx)
        peak = float(d.max())
        athr = bank.anom_thr()
        blobs = anomaly_blobs(d, athr, rois) if athr else []
        out.append({"item": "anomaly", "roi": "whole", "score": peak, "score_alt": len(blobs),
                    "thr": athr if athr else "", "verdict": ("anomaly" if blobs else "clear") if athr else "no_thr",
                    "shift_px": "", "box": None, "blobs": blobs, "map": d})
    return out


NG = ("missing", "reversed", "absent", "lifted")


def draw_parts(aligned, results, head=""):
    v = aligned.copy()
    k = PXMM
    boxes = []
    for r in results:
        if r["item"] == "anomaly":
            for b in r["blobs"]:
                x0, y0, x1, y1 = [int(t * k) for t in b["box_mm"]]
                cv2.rectangle(v, (x0, y0), (x1, y1), (255, 0, 255), 3)
                cv2.putText(v, f"anom {b['peak']:.1f}", (x0, max(18, y0 - 6)), cv2.FONT_HERSHEY_SIMPLEX,
                            0.6, (255, 0, 255), 2)
            continue
        if r["item"] in ("orientation", "chip_height"):
            continue
        boxes.append(r)
    # 정상(초록, 얇게)을 먼저, NG(빨강, 굵게 + 반투명 칠)를 나중에 그려 겹쳐도 NG 가 보이게 한다 (12/18)
    boxes.sort(key=lambda r: r["verdict"] in NG)
    for r in boxes:
        x0, y0, x1, y1 = r["box"]
        bad = r["verdict"] in NG
        col = (0, 0, 255) if bad else (0, 200, 0)
        if bad:
            sub = v[max(0, y0):y1, max(0, x0):x1]
            sub[:] = (sub * 0.6 + np.array(col) * 0.4).astype(np.uint8)
        cv2.rectangle(v, (x0, y0), (x1, y1), col, 8 if bad else 3)
        txt = f"{r['roi']} {r['score']:.2f}/{r['thr']:.2f}" + (f" {r['verdict'].upper()}" if bad else "")
        org = (x0 + 4, max(18, y0 + 22))
        if bad:
            (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
            cv2.rectangle(v, (org[0] - 3, org[1] - th - 5), (org[0] + tw + 3, org[1] + 6), (0, 0, 200), -1)
            cv2.putText(v, txt, org, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        else:
            cv2.putText(v, txt, org, cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 4)
            cv2.putText(v, txt, org, cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
    ori = [r for r in results if r["item"] == "orientation"]
    if ori:
        o = ori[0]
        head += f"  chip {o['verdict']} (0deg {o['score']:.2f} / 180deg {o['score_alt']:.2f})"
    cv2.putText(v, head, (10, v.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 5)
    cv2.putText(v, head, (10, v.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    return v


def anomaly_panel(parts_view, aligned, res):
    """왼쪽: 부품 판정 그림, 오른쪽: 이상 지도(가장 닮은 정상과의 차이)를 기판 위에 겹친 그림.
    색: 파랑 = 정상과 같음, 노랑~빨강 = 정상 최대 피크(임계)에 가까움/넘음. 보라 상자 = 임계를 넘은 덩어리."""
    an = [r for r in res if r["item"] == "anomaly"]
    if not an or an[0].get("map") is None:
        return None
    d, thr = an[0]["map"], an[0]["thr"] or float(an[0]["map"].max()) or 1.0
    h, w = aligned.shape[:2]
    heat = cv2.resize(np.clip(d / thr, 0, 1.2) / 1.2, (w, h))
    heat = cv2.applyColorMap((heat * 255).astype(np.uint8), cv2.COLORMAP_JET)
    base = cv2.cvtColor(cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    v = cv2.addWeighted(base, 0.45, heat, 0.55, 0)
    for b in an[0]["blobs"]:
        x0, y0, x1, y1 = [int(t * PXMM) for t in b["box_mm"]]
        cv2.rectangle(v, (x0, y0), (x1, y1), (255, 0, 255), 3)
    txt = f"anomaly peak {an[0]['score']:.1f} / normal max {thr:.1f}  (ref only, not in PASS/FAIL)"
    cv2.putText(v, txt, (10, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 4)
    cv2.putText(v, txt, (10, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    return np.hstack([parts_view, v])


def ng_list(res):
    return [r["roi"] for r in res if r["item"] == "presence" and r["verdict"] in NG] + \
           [f"chip_{r['verdict']}" for r in res if r["item"] in ("orientation", "chip_height") and r["verdict"] in NG]


def check_raw(img, light, rois=None, expect=None, bank_name=None, src=None, lobo=False, allow_noid=False):
    """원본 한 장 -> (결과 목록, 표시 이미지, 정렬 정보). bank·golden 이 모두 없으면 None.
    src 가 bank 에 들어간 원본이면 그 사진은 비교에서 뺀다."""
    rois = rois or load_rois()
    di.use_jig(light)                  # 이 조건에 지그 위치가 저장돼 있으면 고정 사각형으로 편다
    bank = load_bank(bank_name or light, rois)
    if bank is not None:
        ref, gmask = bank.golden, bank.golden_mask
    elif os.path.exists(golden_path(light)):
        ref = cv2.imread(golden_path(light))
        gmask = None
    else:
        return None
    warp, row, _ = warp_raw(img, expect)
    board = board_name(row["id"]) if row["id_ok"] else "unknown"
    base = {"align_ok": False, "ecc": "", "board": board, "bank": os.path.basename(bank_dir(bank_name or light)) if bank else "golden"}
    if warp is None:
        return [], None, {**base, "reason": "board_not_oriented"}
    if not row["pose_ok"]:
        # 외곽을 잘못 잡으면(화면에 잘림, 가로세로비 이상) warp 가 틀어져 모든 부품이 NG 로 나온다.
        # 불량이 아니라 "다시 놓기"로 처리한다. 지그에서는 생기지 않는 경우다.
        return [], None, {**base, "reason": f"replace_board({row['pose_fail']})"}
    if not row["id_ok"] and not allow_noid:
        # ID 를 못 읽으면 결과를 어느 기판에 기록할지 모른다 -> 부품 판정 없이 재검사(RETEST).
        # 지그 모드는 라벨 없이도 펼 수 있어서 이 확인이 따로 필요하다(12/7 라벨 없는 보드가 판정됨)
        return [], None, {**base, "reason": f"no_id({row['id_fail']})"}
    aligned, ok, cc = align(warp, ref, gmask)
    # lobo=True: 같은 보드의 정상 사진을 비교에서 뺀다(평가용). 실제 검사 상황 = 처음 보는 보드
    idx = bank.allowed(exclude_board=board if lobo else None, exclude_src=src) if bank is not None else None
    res = check_warp(aligned, ref, rois, bank, idx)
    h, ratio = chip_height(warp, row)
    if h is not None:
        hthr = bank.thr.get("chip_height", {}).get("thr") if bank is not None else None
        res.append({"item": "chip_height", "roi": CHIP, "score": h, "score_alt": ratio, "thr": hthr or "",
                    "verdict": ("lifted" if h > hthr else "seated") if hthr else "no_thr", "shift_px": "", "box": None})
        if hthr and h > hthr:
            # 들뜬 칩은 핀이 길게·크게 보여 모양 비교 점수도 떨어진다. "없음"이 아니라 "들뜸"으로 표시한다
            for x in res:
                if x["roi"] == CHIP and x["item"] == "presence" and x["verdict"] == "missing":
                    x["verdict"] = "lifted"
                if x["roi"] == CHIP and x["item"] == "orientation" and x["verdict"] == "absent":
                    x["verdict"] = "unknown"
    ng = ng_list(res)
    head = f"{board}  ECC {cc:.3f}{'' if ok else '(skip)'}  NG: {', '.join(ng) if ng else 'none'}"
    if h is not None:
        head += f"  chip_h {h:.1f}mm"
    view = draw_parts(aligned, res, head)
    return res, view, {**base, "align_ok": ok, "ecc": cc, "anom_view": anomaly_panel(view, aligned, res)}


def log_rows(res, info, meta, path):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            wr.writeheader()
        meta = {**meta, "bank": info.get("bank", "")}
        if not res:
            wr.writerow({**meta, "align_ok": False, "item": "align", "verdict": info.get("reason", "fail")})
        for r in res:
            row = {**meta, **{k: v for k, v in r.items() if k not in ("box", "blobs", "ref", "map")},
                   "align_ok": info["align_ok"], "ecc": round(info["ecc"], 4) if info["ecc"] != "" else ""}
            for k in ("score", "score_alt", "shift_px", "thr"):
                if isinstance(row[k], float):
                    row[k] = round(row[k], 4)
            wr.writerow(row)


def print_result(res):
    for x in res:
        if x["item"] in ("orientation", "chip_height") or x["verdict"] in NG:
            alt = f" / {x['score_alt']:.2f}" if x["item"] == "orientation" else ""
            if x["item"] == "chip_height":
                alt = f"mm (배율 {x['score_alt']:.3f}, 임계 {x['thr']}mm)"
            print(f"    {x['item']:<11} {x['roi']:<15} {x['verdict']:<9} score {x['score']:.2f}{alt}")
        if x["item"] == "anomaly":
            for b in x["blobs"]:
                bx = ", ".join(f"{t:.1f}" for t in b["box_mm"])
                print(f"      이상 영역 [{bx}]mm  피크 {b['peak']:.1f}  면적 {b['area_mm2']:.1f}mm²  "
                      f"겹치는 ROI {b['rois'] or '-'}")


def check_and_log(frame, o, raw_path):
    """desk_inspect live 에서 호출. bank·golden 이 없으면 None."""
    r = check_raw(frame, o["light"], expect=o["expect"], bank_name=o.get("bank"), allow_noid=bool(o.get("noid")))
    if r is None:
        return None
    res, view, info = r
    meta = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "file": paths.rel_data(raw_path), "board": o.get("board") or info["board"],
            "light": o["light"], "defect": o["defect"]}
    log_rows(res, info, meta, PARTS_CSV)
    if view is not None:
        cv2.imwrite(raw_path.replace("_raw.png", "_parts.jpg"), view)
        if info.get("anom_view") is not None:
            cv2.imwrite(raw_path.replace("_raw.png", "_anom.jpg"), info["anom_view"])
    else:
        why = info.get("reason", "")
        hint = ("ID 라벨을 못 읽음(라벨이 없거나 가려짐/반사) -> 라벨을 확인하세요" if why == "board_not_oriented" or why.startswith("no_id")
                else "기판 외곽을 잘못 잡음 -> 기판을 화면 안쪽으로 다시 놓으세요")
        print(f"    부품 검사 안 함: {why}  -> {hint}")
    print_result(res)
    return view


# ---------------------------------------------------------------- 명령
def normal_rows(lights):
    with open(di.RESULTS_CSV, encoding="utf-8-sig") as fp:
        rows = [r for r in csv.DictReader(fp) if r["light"] in lights and r["defect"] == "none"
                and r["id_ok"] == "True" and r["pose_ok"] == "True"]
    for r in rows:
        r["file"] = fix_path(r["file"])
    return rows


def build_bank(light):
    lights = light.split(",")
    rows = normal_rows(lights)
    if not rows:
        print(f"{light} 조건의 정상 사진이 없습니다.")
        return
    d = bank_dir(light)
    for f in glob.glob(os.path.join(d, "*.png")) + glob.glob(os.path.join(d, "excluded", "*.png")):
        os.remove(f)
    os.makedirs(d, exist_ok=True)
    ref, gmask, index = None, None, []
    for r in rows:
        di.use_jig(r["light"])
        w, row, _ = warp_raw(cv2.imread(r["file"]))
        if w is None or not row["pose_ok"]:
            print("  warp 실패:", r["file"], row.get("pose_fail", ""))
            continue
        if ref is None:
            ref = w
            if os.path.exists(ROI_REF):
                # ROI 는 roi_ref.png 위에서 잰 좌표다. 기준 사진을 거기에 맞춰야 어느 사진이 첫 장이든 ROI 가 부품에 맞는다
                r2, ok2, cc2 = align(w, cv2.imread(ROI_REF))
                if ok2:
                    ref = r2
                print(f"  기준 사진을 {ROI_REF} 에 맞춤: ECC {cc2:.3f} {'ok' if ok2 else '실패(그대로 씀)'}")
            gmask = _align_mask(ref)
            cv2.imwrite(os.path.join(d, "golden.png"), ref)
            a, ok, cc = ref, True, 1.0
        else:
            a, ok, cc = align(w, ref, gmask)
        if not ok or cc < MIN_ECC:
            print(f"  정렬 실패(ECC {cc:.3f}) 제외: {r['file']}")
            continue
        h, ratio = chip_height(w, row)
        b = board_name(r["id"])
        name = f"{len(index):03d}_{b}_{r['light']}.png"
        cv2.imwrite(os.path.join(d, name), a)
        index.append({"file": name, "board": b, "light": r["light"], "src": r["file"], "ecc": round(cc, 4),
                      "chip_h": round(h, 3) if h is not None else "", "pin_ratio": round(ratio, 4) if ratio else ""})
    write_index(d, index)
    boards = sorted(set(x["board"] for x in index))
    print(f"bank: {d}  {len(index)}장, 보드 {len(boards)}개 {boards}")
    calibrate(light)


def write_index(d, index):
    with open(os.path.join(d, "index.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=list(index[0].keys()))
        wr.writeheader()
        wr.writerows(index)


def _lobo_scores(bank, rois):
    lobo = len(set(bank.boards)) > 1
    t0 = time.time()
    rows = []
    for i, r in enumerate(bank.index):
        img = cv2.imread(os.path.join(bank.dir, r["file"]))
        idx = [j for j in range(len(bank.index)) if (bank.boards[j] != r["board"] if lobo else j != i)]
        for x in check_warp(img, bank.golden, rois, bank, idx):
            rows.append({"file": r["file"], "board": r["board"], "light": r["light"], "item": x["item"],
                         "roi": x["roi"], "score": round(x["score"], 4),
                         "score_alt": round(x["score_alt"], 4) if isinstance(x["score_alt"], float) else "",
                         "ref": x.get("ref", "")})
        print(f"\r  보정 {i + 1}/{len(bank.index)}  ({time.time() - t0:.0f}s)", end="")
    print()
    return rows, lobo


def _single_roi_suspects(rows, rois):
    """한 ROI 만 정상 분포에서 크게 벗어난 bank 사진. 정렬 실패가 아니라 **정상으로 찍었지만 실제로는 불량**
    (테이프가 붙은 채 찍음 등)일 가능성이 크다. 자동으로 빼지 않고 경고만 한다(11/23 PCB-09 크리스탈 테이프 사례)."""
    sus = []
    for name in rois:
        sc = [(x["score"], x["file"], x["board"]) for x in rows if x["item"] == "presence" and x["roi"] == name]
        v = np.array([s for s, _, _ in sc])
        med, mad = np.median(v), 1.4826 * np.median(np.abs(v - np.median(v)))
        for s, f, b in sc:
            # 분포 기준(MAD)만 쓰면 보드 간 작은 차이(JK050 퓨즈 0.87 vs 0.97)도 걸린다. 절대 차이 SUSPECT_DROP 이상일 때만 경고
            if s < med - max(OUTLIER_K * max(mad, 0.01), SUSPECT_DROP):
                sus.append((name, f, b, s, med))
    return sus


def _outliers(rows, rois):
    """ROI 여러 개가 동시에 정상 분포에서 크게 벗어난 사진 = 부품 문제가 아니라 놓기·정렬 실패로 본다."""
    low = {}
    for name in rois:
        sc = [(x["score"], x["file"]) for x in rows if x["item"] == "presence" and x["roi"] == name]
        v = np.array([s for s, _ in sc])
        med, mad = np.median(v), 1.4826 * np.median(np.abs(v - np.median(v)))
        for s, f in sc:
            if s < med - OUTLIER_K * max(mad, 0.01):
                low.setdefault(f, []).append(name)
    return {f: n for f, n in low.items() if len(n) >= OUTLIER_N}


def calibrate(light):
    """leave-one-board-out 으로 정상 점수 분포 -> ROI별 임계값. 보드가 1개뿐이면 leave-one-image-out.
    여러 ROI가 함께 크게 낮은 사진은 정렬 실패로 보고 bank 에서 빼고(excluded 폴더) 다시 계산한다."""
    rois = load_rois()
    d = bank_dir(light)
    bank = Bank(d, rois)
    rows, lobo = _lobo_scores(bank, rois)
    out = _outliers(rows, rois)
    if out:
        os.makedirs(os.path.join(d, "excluded"), exist_ok=True)
        print(f"  정렬 실패로 보고 제외한 사진 {len(out)}장:")
        for f, n in out.items():
            src = next(r["src"] for r in bank.index if r["file"] == f)
            print(f"    {f}  ({src})  낮은 ROI: {', '.join(n)}")
            os.replace(os.path.join(d, f), os.path.join(d, "excluded", f))
        write_index(d, [r for r in bank.index if r["file"] not in out])
        bank = Bank(d, rois)
        rows, lobo = _lobo_scores(bank, rois)
    sus = _single_roi_suspects(rows, rois)
    if sus:
        print("  [확인 필요] 정상 사진인데 한 부품만 유난히 낮음 -> 실제로 가려졌거나 불량인지 사진을 보세요:")
        for name, f, b, sc, med in sus:
            src = next(r["src"] for r in bank.index if r["file"] == f)
            print(f"    {b}  {name}  {sc:.2f} (정상 중앙값 {med:.2f})  {src}")
        print("    불량이 맞으면 desk_results.csv 에서 그 줄의 defect 를 고치고 bank 를 다시 만드세요.")
    with open(os.path.join(bank.dir, "normal_scores.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    thr = {"method": "leave-one-board-out" if lobo else "leave-one-image-out (보드 1개뿐: 낙관적 추정)",
           "n_images": len(bank.index), "boards": sorted(set(bank.boards)), "margin": THR_MARGIN,
           "excluded": sorted(out), "roi": {}}
    print(f"\n임계값 ({thr['method']}, 정상 {len(bank.index)}장)")
    print(f"  {'ROI':<15} {'min':>6} {'mean':>6} {'std':>6}  -> thr   최저 점수 사진")
    for name in rois:
        sc = [(x["score"], x["file"]) for x in rows if x["item"] == "presence" and x["roi"] == name]
        v = np.array([s for s, _ in sc])
        t = max(THR_FLOOR, float(v.min()) - THR_MARGIN)
        thr["roi"][name] = {"thr": round(t, 3), "min": round(float(v.min()), 4), "mean": round(float(v.mean()), 4),
                            "std": round(float(v.std()), 4)}
        worst = min(sc)[1]
        warn = "  <- 정상끼리도 낮음: ROI·정렬 확인" if v.min() < 0.4 else ""
        print(f"  {name:<15} {v.min():6.2f} {v.mean():6.2f} {v.std():6.3f}  -> {t:.2f}  {worst}{warn}")
    od = [x["score"] - x["score_alt"] for x in rows if x["item"] == "orientation"]
    if od:
        thr["orientation_gap"] = {"min": round(min(od), 4), "mean": round(float(np.mean(od)), 4), "margin": ORIENT_MARGIN}
        print(f"  칩 방향 (0도-180도) 점수 차: min {min(od):.2f} mean {np.mean(od):.2f}  (판정 여유 {ORIENT_MARGIN})"
              + ("  <- 여유보다 작음" if min(od) < ORIENT_MARGIN else ""))
    hs = [float(r["chip_h"]) for r in bank.index if r.get("chip_h") not in ("", None)]
    if hs:
        thr["chip_height"] = {"thr": round(max(hs) + CHIP_H_MARGIN, 2), "max_normal": round(max(hs), 2),
                              "mean_normal": round(float(np.mean(hs)), 2), "std_normal": round(float(np.std(hs)), 2),
                              "margin": CHIP_H_MARGIN}
        print(f"  칩 윗면 높이(핀 배율로 추정): 정상 {min(hs):.1f}~{max(hs):.1f}mm (std {np.std(hs):.2f}) "
              f"-> 들뜸 임계 {thr['chip_height']['thr']:.1f}mm")
    pk = [x["score"] for x in rows if x["item"] == "anomaly"]
    thr["anomaly"] = {"thr": round(max(pk) * ANOM_THR_K, 3), "max_normal": round(max(pk), 3),
                      "mean_normal": round(float(np.mean(pk)), 3), "k": ANOM_THR_K}
    print(f"  이상 지도 피크(참고): 정상 max {max(pk):.1f} mean {np.mean(pk):.1f} -> thr {thr['anomaly']['thr']:.1f}")
    with open(os.path.join(bank.dir, "thresholds.json"), "w", encoding="utf-8") as fp:
        json.dump(thr, fp, indent=1, ensure_ascii=False)
    print("저장:", os.path.join(bank.dir, "thresholds.json"), os.path.join(bank.dir, "normal_scores.csv"))


def make_golden(light, n=1):
    rows = normal_rows([light])[:n]
    if not rows:
        print(f"{light} 조건의 정상 사진이 없습니다.")
        return
    warps = []
    for r in rows:
        w, _, _ = warp_raw(cv2.imread(r["file"]))
        if w is not None:
            warps.append((r["file"], w))
    ref = warps[0][1]
    stack = [ref]
    for f, w in warps[1:]:
        a, ok, cc = align(w, ref)
        print(f"  {f}  ECC {cc:.3f} {'ok' if ok else 'FAIL'}")
        if ok:
            stack.append(a)
    golden = np.median(np.stack(stack), axis=0).astype(np.uint8)
    cv2.imwrite(golden_path(light), golden)
    print(f"저장: {golden_path(light)}  ({len(stack)}장 중앙값, 마지막 사용 파일 {rows[-1]['file']})")


def show_rois(light):
    p = os.path.join(bank_dir(light), "golden.png")
    g = cv2.imread(p if os.path.exists(p) else golden_path(light))
    if g is None:
        print("bank·golden 없음. 먼저 bank 명령을 실행하세요.")
        return
    v = g.copy()
    for name, r in load_rois().items():
        x0, y0, x1, y1 = _box_px(r["box_mm"], g.shape)
        cv2.rectangle(v, (x0, y0), (x1, y1), (0, 255, 255), 2)
        cv2.putText(v, name, (x0 + 3, y0 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
    ob = _box_px(CHIP_BODY_MM, g.shape)
    cv2.rectangle(v, ob[:2], ob[2:], (255, 255, 0), 1)
    out = paths.eval_out(f"rois_{light.replace(',', '+')}.png")
    if cv2.imwrite(out, v):
        print("저장:", out)
    else:
        print(f"저장 실패: {out} (사진 뷰어에서 열려 있으면 닫고 다시 실행하세요)")


def _latest_normal_raw(light):
    """desk_results.csv 에서 이 조건의 정상(none) 사진 중 ID·자세가 OK 인 가장 최근 원본."""
    rows = normal_rows([light])
    return rows[-1]["file"] if rows else None


def roi_edit(light, files):
    """정면으로 편 사진 위에서 ROI 를 마우스로 다시 그린다. s 로 rois.json + roi_ref.png 저장."""
    di.use_jig(light)
    src = files[0] if files else _latest_normal_raw(light)
    if not src:
        print(f"{light} 조건의 정상 사진이 없습니다. 사진 파일(_raw.png)을 직접 주세요.")
        return
    img = cv2.imread(src)
    if img is None:
        print("사진을 못 읽음:", src)
        return
    w, row, geo = warp_raw(img)
    if w is None:
        print("기판을 펴지 못함(라벨 방향 실패):", src, row.get("pose_fail", ""), row.get("id_fail", ""))
        return
    print(f"사진: {src}  (ID {row.get('id')}, 지그 {'사용' if di.JIG['quad'] is not None else '없음(외곽 검출)'})")

    rois = load_rois()
    orig = {k: list(v["box_mm"]) for k, v in rois.items()}
    # 같은 박스를 쓰는 '이름_접미사' ROI(icsp_main_pins 등)는 본 ROI 를 따라간다
    linked = {k: b for k in rois for b in rois if k != b and k.startswith(b + "_") and rois[k]["box_mm"] == rois[b]["box_mm"]}
    names = [k for k in rois if k not in linked]
    st = {"i": 0, "drag": None, "cur": None, "dirty": False}
    S = 0.75                                     # 화면 배율 (warp 1372x1066 -> 약 1029x800)

    def to_mm(x, y):
        return round(x / S / PXMM * 20) / 20, round(y / S / PXMM * 20) / 20   # 0.05mm 단위

    def hit(xm, ym):
        best = None
        for k in names:
            x0, y0, x1, y1 = rois[k]["box_mm"]
            if x0 <= xm <= x1 and y0 <= ym <= y1:
                a = (x1 - x0) * (y1 - y0)
                if best is None or a < best[0]:
                    best = (a, k)
        return best[1] if best else None

    def on_mouse(ev, x, y, flags, _):
        xm, ym = to_mm(x, y)
        if ev == cv2.EVENT_LBUTTONDOWN:
            st["drag"] = (xm, ym)
            st["cur"] = None
        elif ev == cv2.EVENT_MOUSEMOVE and st["drag"]:
            st["cur"] = (xm, ym)
        elif ev == cv2.EVENT_LBUTTONUP and st["drag"]:
            (ax, ay), (bx, by) = st["drag"], (xm, ym)
            st["drag"], st["cur"] = None, None
            if abs(bx - ax) < 1.0 or abs(by - ay) < 1.0:     # 그냥 클릭 -> 그 자리 ROI 선택
                k = hit(xm, ym)
                if k:
                    st["i"] = names.index(k)
                return
            rois[names[st["i"]]]["box_mm"] = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
            st["dirty"] = True

    def render():
        v = w.copy()
        cb = _box_px(CHIP_BODY_MM, w.shape)
        cv2.rectangle(v, cb[:2], cb[2:], (255, 255, 0), 1)
        sel = names[st["i"]]
        for k in names:
            x0, y0, x1, y1 = _box_px(rois[k]["box_mm"], w.shape)
            col = (0, 0, 255) if k == sel else (0, 255, 255)
            cv2.rectangle(v, (x0, y0), (x1, y1), col, 3 if k == sel else 2)
            tag = k + ("".join(" +" + l[len(k) + 1:] for l, b in linked.items() if b == k))
            cv2.putText(v, tag, (x0 + 3, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
        if st["drag"] and st["cur"]:
            (ax, ay), (bx, by) = st["drag"], st["cur"]
            p = _box_px([min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)], w.shape)
            cv2.rectangle(v, p[:2], p[2:], (0, 0, 255), 2)
        d = cv2.resize(v, None, fx=S, fy=S, interpolation=cv2.INTER_AREA)
        b = rois[sel]["box_mm"]
        txt = f"[{st['i'] + 1}/{len(names)}] {sel}  {b[0]:.2f},{b[1]:.2f} - {b[2]:.2f},{b[3]:.2f} mm  ({b[2] - b[0]:.2f} x {b[3] - b[1]:.2f})" + ("  *" if st["dirty"] else "")
        cv2.rectangle(d, (0, 0), (d.shape[1], 30), (0, 0, 0), -1)
        cv2.putText(d, txt, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        cv2.imshow("roi edit", d)
        # 선택한 ROI 확대(주변 3mm 포함, 3배)
        m = 3.0
        z = _box_px([b[0] - m, b[1] - m, b[2] + m, b[3] + m], w.shape)
        crop = v[z[1]:z[3], z[0]:z[2]]
        if crop.size:
            f = min(3.0, 600 / max(crop.shape[:2]))
            cv2.imshow("zoom", cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_NEAREST))

    cv2.namedWindow("roi edit", cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback("roi edit", on_mouse)
    print("마우스 드래그: 선택한 ROI 다시 그리기 | 클릭: 그 ROI 선택 | Tab/n: 다음, b: 이전 | 화살표: 0.1mm 이동")
    print("r: 선택 ROI 원래대로 | s: 저장 | q/Esc: 끝내기")
    arrows = {2424832: (-0.1, 0), 2555904: (0.1, 0), 2490368: (0, -0.1), 2621440: (0, 0.1)}
    while True:
        render()
        k = cv2.waitKeyEx(30)
        if k == -1:
            continue
        sel = names[st["i"]]
        if k in arrows:
            dx, dy = arrows[k]
            b = rois[sel]["box_mm"]
            rois[sel]["box_mm"] = [round(b[0] + dx, 2), round(b[1] + dy, 2), round(b[2] + dx, 2), round(b[3] + dy, 2)]
            st["dirty"] = True
            continue
        c = k & 0xFF
        if c in (9, ord("n")):
            st["i"] = (st["i"] + 1) % len(names)
        elif c == ord("b"):
            st["i"] = (st["i"] - 1) % len(names)
        elif c == ord("r"):
            rois[sel]["box_mm"] = list(orig[sel])
        elif c == ord("s"):
            for l, b in linked.items():
                rois[l]["box_mm"] = list(rois[b]["box_mm"])
            stamp = time.strftime("%m%d_%H%M%S")
            if os.path.exists(ROIS_JSON):
                os.replace(ROIS_JSON, paths.config(f"rois_before_{stamp}.json"))
            if os.path.exists(ROI_REF):
                os.replace(ROI_REF, paths.config(f"roi_ref_before_{stamp}.png"))
            with open(ROIS_JSON, "w", encoding="utf-8") as fp:
                fp.write("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in rois.items()) + "\n}\n")
            cv2.imwrite(ROI_REF, w)
            v = w.copy()
            for n in rois:
                x0, y0, x1, y1 = _box_px(rois[n]["box_mm"], w.shape)
                cv2.rectangle(v, (x0, y0), (x1, y1), (0, 255, 255), 2)
                cv2.putText(v, n, (x0 + 3, y0 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
            cv2.imwrite(paths.eval_out(f"rois_{light.replace(',', '+')}.png"), v)
            print(f"저장: {ROIS_JSON}, {ROI_REF}, rois_{light}.png  (이전 것: rois_before_{stamp}.json, roi_ref_before_{stamp}.png)")
            for n in names:
                if rois[n]["box_mm"] != orig[n]:
                    print(f"  {n:<15} {orig[n]} -> {rois[n]['box_mm']}")
            orig = {n: list(v["box_mm"]) for n, v in rois.items()}
            st["dirty"] = False
        elif c in (ord("q"), 27):
            if st["dirty"]:
                print("저장하지 않은 변경이 있습니다. 버리려면 q 를 한 번 더, 저장하려면 s.")
                st["dirty"] = False
                continue
            break
    cv2.destroyAllWindows()


def rerun(files, o, out=RERUN_CSV):
    rois = load_rois()
    for f in [x for p in files for x in (glob.glob(p) or [p])]:
        img = cv2.imread(f)
        r = check_raw(img, o["light"], rois, o["expect"], bank_name=o.get("bank"), src=f, allow_noid=bool(o.get("noid")))
        if r is None:
            print("bank·golden 없음:", bank_dir(o.get("bank") or o["light"]))
            return
        res, view, info = r
        log_rows(res, info, {"file": f, "light": o["light"], "defect": o["defect"],
                             "board": o.get("board") or info["board"]}, out)
        if view is not None:
            cv2.imwrite(os.path.splitext(f)[0].replace("_raw", "") + "_parts.jpg", view)
            if info.get("anom_view") is not None:
                cv2.imwrite(os.path.splitext(f)[0].replace("_raw", "") + "_anom.jpg", info["anom_view"])
        if not res:
            print(f"{os.path.basename(f)}  {info['board']}  검사 안 함: {info.get('reason')}")
            continue
        ng = ng_list(res)
        ori = [x for x in res if x["item"] == "orientation"]
        an = [x for x in res if x["item"] == "anomaly"]
        ch = [x for x in res if x["item"] == "chip_height"]
        print(f"{os.path.basename(f)}  {info['board']}  ECC {round(info['ecc'], 3)}{'' if info['align_ok'] else '(정렬 생략)'}  "
              f"NG={ng}  chip={ori[0]['verdict'] if ori else '-'}"
              + (f" ({ori[0]['score']:.2f}/{ori[0]['score_alt']:.2f})" if ori else "")
              + (f"  chip_h {ch[0]['score']:.1f}mm({ch[0]['verdict']})" if ch else "")
              + (f"  anom peak {an[0]['score']:.1f}" if an else ""))
        for x in an:
            for b in x["blobs"]:
                bx = ", ".join(f"{t:.1f}" for t in b["box_mm"])
                print(f"    이상 영역 [{bx}]mm  피크 {b['peak']:.1f}  면적 {b['area_mm2']:.1f}mm²  ROI {b['rois'] or '-'}")
    print("저장:", out)


# ---------------------------------------------------------------- 평가 (오검출률·검출률)
NORMAL_DEFECTS = ("none_test", "rot180")   # 정상 시험 사진(bank 에 안 들어감)


def expected_ng(defect, rois):
    """--defect 이름 -> 나와야 하는 NG. None 이면 평가 대상 아님.
    none_test, rot180      : 정상 (NG 가 나오면 오검출)
    cover_<ROI>, half_<ROI>: 그 ROI 가 NG 여야 함
    chip_lift              : chip_lifted 여야 함
    foreign                : 아무 NG 나 나오면 검출"""
    if defect in NORMAL_DEFECTS:
        return []
    for p in ("cover_", "half_"):
        if defect.startswith(p) and defect[len(p):] in rois:
            return [defect[len(p):]]
    if defect == "chip_lift":
        return ["chip_lifted"]
    if defect == "foreign":
        return ["*"]
    return None


def evaluate(o, out=paths.eval_out("eval_results.csv"), sum_out=paths.eval_out("eval_summary.csv")):
    """desk_results.csv 의 시험 사진(정상 시험 + 이름 규칙을 따른 불량)을 지금의 bank·임계값으로 다시 검사한다.
    같은 보드의 정상 사진은 비교에서 뺀다(leave-one-board-out). 임계값을 정할 때와 같은 조건이다.
    틀린 사진은 eval_fail\\ 에 표시 이미지로 저장한다."""
    rois = load_rois()
    with open(di.RESULTS_CSV, encoding="utf-8-sig") as fp:
        rows = [r for r in csv.DictReader(fp) if r["light"] == o["light"] and r["defect"] != "none"]
    for r in rows:
        r["file"] = fix_path(r["file"])
    skipped = {}
    fail_dir = paths.eval_out("eval_fail")
    os.makedirs(fail_dir, exist_ok=True)
    for f in glob.glob(os.path.join(fail_dir, "*.jpg")):
        os.remove(f)
    res_rows = []
    t0 = time.time()
    for n, r in enumerate(rows):
        exp = expected_ng(r["defect"], rois)
        if exp is None:
            skipped[r["defect"]] = skipped.get(r["defect"], 0) + 1
            continue
        c = check_raw(cv2.imread(r["file"]), o["light"], rois, bank_name=o.get("bank"), src=r["file"], lobo=True,
                      allow_noid=bool(o.get("noid")))
        if c is None:
            print("bank 없음:", bank_dir(o.get("bank") or o["light"]))
            return
        res, view, info = c
        if not res:
            outcome, ng = "replace", []
        else:
            ng = ng_list(res)
            if not exp:
                outcome = "ok" if not ng else "false_ng"
            elif exp == ["*"]:
                outcome = "detected" if ng else "missed"
            else:
                # icsp_main_pins 처럼 같은 부품을 다른 방식으로 보는 ROI(이름_접미사)가 NG 여도 그 부품 검출로 센다
                outcome = "detected" if all(any(g == e or g.startswith(e + "_") for g in ng) for e in exp) else "missed"
        extra = [x for x in ng if not any(x == e or x.startswith(e + "_") for e in exp)]
        res_rows.append({"file": r["file"], "board": info["board"], "defect": r["defect"], "expected": " ".join(exp),
                         "ng": " ".join(ng), "extra_ng": " ".join(extra) if exp else "", "outcome": outcome,
                         "ecc": round(info["ecc"], 3) if info["ecc"] != "" else "", "reason": info.get("reason", "")})
        if outcome in ("false_ng", "missed") and view is not None:
            av = info.get("anom_view")
            cv2.imwrite(os.path.join(fail_dir, f"{r['defect']}_{os.path.basename(r['file']).replace('_raw.png', '')}.jpg"),
                        av if av is not None else view)
        print(f"\r  평가 {n + 1}/{len(rows)}  ({time.time() - t0:.0f}s)", end="")
    print()
    if not res_rows:
        print("평가할 사진이 없습니다. --defect none_test / cover_<ROI> / chip_lift 로 찍으세요.")
        return
    with open(out, "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=list(res_rows[0].keys()))
        wr.writeheader()
        wr.writerows(res_rows)

    summ = []
    print(f"\n평가 결과 (bank {bank_dir(o.get('bank') or o['light'])}, 조명 {o['light']})")
    print(f"  {'조건':<22} {'사진':>4} {'판정':>4} {'재배치':>6}  결과")
    for defect in sorted(set(x["defect"] for x in res_rows), key=lambda d: (d not in NORMAL_DEFECTS, d)):
        xs = [x for x in res_rows if x["defect"] == defect]
        judged = [x for x in xs if x["outcome"] != "replace"]
        rep = len(xs) - len(judged)
        if defect in NORMAL_DEFECTS:
            bad = [x for x in judged if x["outcome"] == "false_ng"]
            cnt = {}
            for x in bad:
                for g in x["ng"].split():
                    cnt[g] = cnt.get(g, 0) + 1
            rate = 100.0 * len(bad) / max(1, len(judged))
            txt = f"오검출 {len(bad)}/{len(judged)} ({rate:.1f}%)" + (f"  원인 ROI {cnt}" if cnt else "")
        else:
            hit = [x for x in judged if x["outcome"] == "detected"]
            rate = 100.0 * len(hit) / max(1, len(judged))
            ex = sum(1 for x in judged if x["extra_ng"])
            txt = f"검출 {len(hit)}/{len(judged)} ({rate:.1f}%)  미검출 {len(judged) - len(hit)}" + \
                  (f"  (다른 ROI 도 NG 인 사진 {ex})" if ex else "")
        summ.append({"조건": defect, "사진": len(xs), "판정": len(judged), "재배치": rep, "결과": txt})
        print(f"  {defect:<22} {len(xs):>4} {len(judged):>4} {rep:>6}  {txt}")
    boards = sorted(set(x["board"] for x in res_rows))
    print(f"  보드: {boards}")
    if skipped:
        print(f"  평가 제외(이름 규칙 밖): {skipped}")
    with open(sum_out, "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=list(summ[0].keys()))
        wr.writeheader()
        wr.writerows(summ)
    print(f"저장: {out}, {sum_out}, 틀린 사진 -> eval_fail\\")


def summary(path=PARTS_CSV, out=paths.eval_out("parts_summary.csv")):
    with open(path, encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    g = {}
    for r in rows:
        g.setdefault((r["light"], r.get("bank", ""), r["defect"], r["item"], r["roi"]), []).append(r)
    res = []
    for (light, bank, defect, item, roi), rs in sorted(g.items()):
        sc = [float(r["score"]) for r in rs if r["score"]]
        counts = {}
        for r in rs:
            counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
        res.append({"조건": f"light={light} bank={bank} defect={defect}", "항목": item, "ROI": roi,
                    "시도 수": len(rs), "판정": " ".join(f"{k}:{v}" for k, v in sorted(counts.items())),
                    "점수 min/mean/max": f"{min(sc):.2f}/{np.mean(sc):.2f}/{max(sc):.2f}" if sc else ""})
    with open(out, "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.DictWriter(fp, fieldnames=list(res[0].keys()))
        wr.writeheader()
        wr.writerows(res)
    for r in res:
        print(f"{r['조건']:<44} {r['항목']:<11} {r['ROI']:<15} {r['시도 수']:>3}  {r['판정']:<24} {r['점수 min/mean/max']}")
    print("저장:", out)


if __name__ == "__main__":
    opts, args = di.parse_opts(sys.argv[1:])
    n = 1
    if "--n" in args:
        i = args.index("--n")
        n = int(args[i + 1])
        del args[i:i + 2]
    cmd = args[0] if args else ""
    if cmd == "bank":
        build_bank(opts["light"])
    elif cmd == "golden":
        make_golden(opts["light"], n)
    elif cmd == "roiedit":
        roi_edit(opts["light"], args[1:])
    elif cmd == "rois":
        show_rois(opts["light"])
    elif cmd == "run" and len(args) > 1:
        rerun(args[1:], opts)
    elif cmd == "eval":
        evaluate(opts)
    elif cmd == "summary":
        summary(args[1] if len(args) > 1 else PARTS_CSV)
    else:
        print(__doc__)
