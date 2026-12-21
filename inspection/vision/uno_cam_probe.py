"""UNO 검사용 웹캠 실측 도구 (TS-B7WQ30 등 UVC 웹캠)

목적: 고정 검사대가 없어도 "이 카메라로 어디까지 보이나"를 숫자로 확인한다.

1) 인쇄물 만들기
   python uno_cam_probe.py gen
   -> probe_chart_A4.pdf 한 장에 다음이 들어감. "실제 크기(100%)"로, 가능하면 레이저 프린터로 인쇄.
      ① 해상도 차트 (100x70mm)          : analyze 용
      ② ChArUco 보정판 (84x60mm, 5x5 사전) : calib 용 (렌즈 왜곡 보정)
      ③ UNO 외곽·구멍 가이드 (실제 크기)   : 같은 위치에 반복해서 놓기, 지그 치수 확인
      ④ 기판 ID 라벨 PCB-00~11 (12mm)     : 잘라서 UNO에 붙이고 aruco_test.py 로 판독 확인
      인쇄 후 자로 확인: 차트 모서리 마커 8.0mm, 차트 아래 선 50.0mm.

0) 카메라 제어 가능 여부 점검 (가장 먼저)
   python uno_cam_probe.py props 0
   윈도우: 드라이버 설정 창이 열림 / 리눅스: v4l2-ctl 로 제어 항목·해상도 목록 출력

2) 라이브 확인 (거리, 초점, 노출 맞추기)
   python uno_cam_probe.py live 0
   키: a 오토포커스 켜기/끄기 | [ ] 수동 초점 -/+ | e 자동노출 켜기/끄기 | - = 노출 -/+ | p 설정 창
       s 원본 저장 | c 저장 후 차트 분석 | 마우스 클릭: 확대 위치 지정 | q 종료
   화면 표시: 실제 해상도, 선명도(라플라시안 분산), 차트가 보이면 px/mm

3) 저장한 사진 분석
   python uno_cam_probe.py analyze shot_xxx.png
   -> 선 굵기별(1.0~0.1mm, 가로/세로/45도) 구분 가능 여부 표와 analysis_xxx.png

4) 카메라 보정 (렌즈 왜곡, 초점거리)
   python uno_cam_probe.py calib 0
   ChArUco 보정판을 여러 각도·위치로 비추며 space 로 15장 이상 수집 -> k 보정 실행
   -> camera_calib.yaml 저장, 재투영 오차(RMS) 출력. u 키로 보정 전/후 비교
   주의: 초점을 수동으로 고정한 상태에서 해야 의미가 있음 (초점이 바뀌면 다시 보정)

필요: opencv-contrib-python 4.7 이상, numpy, pillow(선택)
"""
import os
import sys
import time
import cv2
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import paths  # noqa: E402

DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
DPI = 1200
MM = DPI / 25.4
CHART_W, CHART_H = 100.0, 70.0
MARK = 8.0
MARKERS = {20: (2, 2), 21: (90, 2), 22: (2, 60), 23: (90, 60)}  # 좌상단 좌표(mm)
WIDTHS = [1.0, 0.5, 0.3, 0.2, 0.15, 0.12, 0.1]                   # 선 굵기(mm)
ROWS = {"H": 14.0, "V": 25.0, "D": 36.0}                          # 가로선, 세로선, 45도선
PATCH, COL_X0, COL_STEP = 7.0, 14.0, 9.0
TEXT_H = [1.5, 1.0, 0.7, 0.5]                                     # 글자 높이(mm)

# ChArUco 보정판: 기판 ID(4x4 0~11), 차트(4x4 20~23)와 겹치지 않게 5x5 사전 사용
CH_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_5X5_100)
CH_COLS, CH_ROWS, CH_SQ, CH_MK = 7, 5, 12.0, 9.0
CH_BOARD = cv2.aruco.CharucoBoard((CH_COLS, CH_ROWS), CH_SQ, CH_MK, CH_DICT)

# Arduino UNO R3 외곽 68.58x53.34mm, 장착 구멍 중심(좌하단 원점, mm) — 실물로 한 번 확인할 것
UNO_W, UNO_H = 68.58, 53.34
UNO_HOLES = [(13.97, 2.54), (15.24, 50.8), (66.04, 7.62), (66.04, 35.56)]
UNO_HOLE_D = 3.2


def patch_origin(row, ci):
    return COL_X0 + ci * COL_STEP, ROWS[row]


# ---------------------------------------------------------------- chart
def make_chart():
    W, H = int(CHART_W * MM), int(CHART_H * MM)
    img = np.full((H, W), 255, np.uint8)
    for mid, (x, y) in MARKERS.items():
        s = int(MARK * MM)
        img[int(y * MM):int(y * MM) + s, int(x * MM):int(x * MM) + s] = cv2.aruco.generateImageMarker(DICT, mid, s)
    n = int(PATCH * MM)
    yy, xx = np.mgrid[0:n, 0:n] / MM
    for row in ROWS:
        cv2.putText(img, row, (int(10.6 * MM), int((ROWS[row] + 4.5) * MM)), cv2.FONT_HERSHEY_SIMPLEX, 2.6, 0, 6)
        for ci, w in enumerate(WIDTHS):
            coord = {"H": yy, "V": xx, "D": (xx + yy) / np.sqrt(2)}[row]
            patch = np.where((np.floor(coord / w) % 2) == 0, 0, 255).astype(np.uint8)
            x0, y0 = patch_origin(row, ci)
            img[int(y0 * MM):int(y0 * MM) + n, int(x0 * MM):int(x0 * MM) + n] = patch
            if row == "H":
                cv2.putText(img, f"{w}", (int(x0 * MM), int((y0 - 1.2) * MM)), cv2.FONT_HERSHEY_SIMPLEX, 2.2, 0, 5)
    x = 14.0
    for h in TEXT_H:
        hp = h * MM
        cv2.putText(img, "ATMEGA328P", (int(x * MM), int((53 + h / 2) * MM)), cv2.FONT_HERSHEY_SIMPLEX,
                    hp / 22.0, 0, max(1, int(round(hp / 9))), cv2.LINE_AA)
        x += 7.5 * h + 2.5
    cv2.putText(img, "text h: 1.5 / 1.0 / 0.7 / 0.5 mm", (int(14 * MM), int(49 * MM)), cv2.FONT_HERSHEY_SIMPLEX, 2.0, 0, 4)
    for i in range(0, 71):  # 1mm 눈금자
        xm = 14 + i
        L = 3.0 if i % 10 == 0 else (2.0 if i % 5 == 0 else 1.2)
        cv2.line(img, (int(xm * MM), int(68 * MM)), (int(xm * MM), int((68 - L) * MM)), 0, 3)
    cv2.rectangle(img, (0, 0), (W - 1, H - 1), 0, 2)
    return img


def gen(path="probe_chart_A4.pdf"):
    P = lambda v: int(round(v * MM))
    page = np.full((P(297), P(210)), 255, np.uint8)

    def text(s, x, y, size_mm=2.6, th=5):
        cv2.putText(page, s, (P(x), P(y)), cv2.FONT_HERSHEY_SIMPLEX, size_mm * MM / 22.0, 0, th, cv2.LINE_AA)

    text("Print: Actual size / 100% (NOT 'Fit to page'). Laser printer, matte paper.", 15, 14)
    text("Check with a ruler: chart corner marker = 8.0 mm, line under chart = 50.0 mm.", 15, 20)

    # ① 해상도 차트
    chart = make_chart()
    page[P(30):P(30) + chart.shape[0], P(55):P(55) + chart.shape[1]] = chart
    text("1. Resolution chart  (analyze)", 55, 27.5)
    cv2.line(page, (P(80), P(108)), (P(130), P(108)), 0, 6)
    for x in (80, 130):
        cv2.line(page, (P(x), P(105.5)), (P(x), P(110.5)), 0, 6)
    text("50.0 mm", 133, 109)

    # ② ChArUco 보정판
    bw, bh = CH_COLS * CH_SQ, CH_ROWS * CH_SQ
    board = CH_BOARD.generateImage((P(bw), P(bh)), marginSize=0, borderBits=1)
    page[P(125):P(125) + board.shape[0], P(15):P(15) + board.shape[1]] = board
    text(f"2. ChArUco {CH_COLS}x{CH_ROWS}, {CH_SQ:.0f} mm squares  (calib)", 15, 121.5)
    text("Keep this area flat (tape the paper to a board).", 15, 192, 2.2, 4)

    # ③ UNO 외곽·구멍 가이드 (상면 기준, USB/전원잭이 왼쪽)
    ox, oy = 118.0, 125.0 + UNO_H  # 좌하단 원점
    cv2.rectangle(page, (P(ox), P(oy - UNO_H)), (P(ox + UNO_W), P(oy)), 0, 4)
    for hx, hy in UNO_HOLES:
        c = (P(ox + hx), P(oy - hy))
        cv2.circle(page, c, P(UNO_HOLE_D / 2), 0, 4)
        cv2.line(page, (c[0] - P(2.5), c[1]), (c[0] + P(2.5), c[1]), 0, 2)
        cv2.line(page, (c[0], c[1] - P(2.5)), (c[0], c[1] + P(2.5)), 0, 2)
    cv2.rectangle(page, (P(ox - 6.3), P(oy - 38.1 - 6)), (P(ox + 9.9), P(oy - 38.1 + 6)), 0, 2)   # USB-B 대략 위치
    cv2.rectangle(page, (P(ox - 1.8), P(oy - 7.6 - 4.5)), (P(ox + 12.0), P(oy - 7.6 + 4.5)), 0, 2)  # DC 잭 대략 위치
    text("USB", ox + 11, oy - 37, 2.2, 4)
    text("DC", ox + 13.5, oy - 6.5, 2.2, 4)
    text("3. UNO outline + holes, 1:1  (verify!)", 118, 121.5)
    text(f"{UNO_W} x {UNO_H} mm, holes d{UNO_HOLE_D}", 118, oy + 5, 2.2, 4)

    # ④ 기판 ID 라벨
    text("4. Board ID labels PCB-00..11  (ArUco 4x4, 12 mm)  - cut along the dashed boxes", 15, 204)
    s = 12.0
    for i in range(12):
        col, row = i % 6, i // 6
        x, y = 22 + col * 29, 210 + row * 30
        page[P(y):P(y) + P(s), P(x):P(x) + P(s)] = cv2.aruco.generateImageMarker(DICT, i, P(s))
        text(f"PCB-{i:02d}", x + 0.5, y + s + 4.2, 2.3, 4)
        x0, y0, x1, y1 = P(x - 3), P(y - 3), P(x + s + 3), P(y + s + 7)
        for xx in range(x0, x1, P(1.5)):
            page[y0:y0 + 3, xx:xx + P(0.8)] = 0
            page[y1:y1 + 3, xx:xx + P(0.8)] = 0
        for yy in range(y0, y1, P(1.5)):
            page[yy:yy + P(0.8), x0:x0 + 3] = 0
            page[yy:yy + P(0.8), x1:x1 + 3] = 0

    from PIL import Image
    Image.fromarray(page).convert("1").save(path, resolution=DPI)
    print("저장:", path, "(A4, 1200dpi)")


# ---------------------------------------------------------------- analysis
def detect_chart(gray):
    det = cv2.aruco.ArucoDetector(DICT, cv2.aruco.DetectorParameters())
    corners, ids, _ = det.detectMarkers(gray)
    if ids is None:
        return None
    found = {int(i): c[0] for i, c in zip(ids.flatten(), corners) if int(i) in MARKERS}
    return found if len(found) == 4 else (found or None)


def px_per_mm(found):
    sides = [np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)]) for c in found.values()]
    return float(np.mean(sides)) / MARK


def analyze_image(img, out_prefix="analysis"):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    found = detect_chart(gray)
    if not found or len(found) < 4:
        print("차트 마커 4개를 모두 찾지 못했습니다. 차트 전체가 화면에 들어오게 다시 찍어주세요.")
        return None
    ppm = px_per_mm(found)
    S = 40.0  # 분석용 정규화 해상도 (px/mm)
    src, dst = [], []
    for mid, c in found.items():
        x, y = MARKERS[mid]
        src += list(c)
        dst += [[x * S, y * S], [(x + MARK) * S, y * S], [(x + MARK) * S, (y + MARK) * S], [x * S, (y + MARK) * S]]
    Hm, _ = cv2.findHomography(np.float32(src), np.float32(dst))
    canon = cv2.warpPerspective(gray, Hm, (int(CHART_W * S), int(CHART_H * S)), flags=cv2.INTER_CUBIC)

    def profile_contrast(patch, w):
        best = (0.0, 0.0)
        for ax in (0, 1):
            prof = patch.mean(axis=ax)
            lo, hi = np.percentile(prof, 5), np.percentile(prof, 95)
            m = (hi - lo) / (hi + lo + 1e-6)
            centered = prof - prof.mean()
            crossings = np.count_nonzero(np.diff(np.sign(centered)) != 0)
            expected = len(prof) / S / w  # 선 하나당 경계 1개
            freq_ok = 0.6 * expected <= crossings <= 1.5 * expected
            if m > best[0]:
                best = (m, freq_ok)
        return best

    m_in = 1.0
    results = {}
    for row in ROWS:
        ref = None
        for ci, w in enumerate(WIDTHS):
            x0, y0 = patch_origin(row, ci)
            a = canon[int((y0 + m_in) * S):int((y0 + PATCH - m_in) * S), int((x0 + m_in) * S):int((x0 + PATCH - m_in) * S)].astype(np.float32)
            if row == "D":
                c = (a.shape[1] / 2, a.shape[0] / 2)
                a = cv2.warpAffine(a, cv2.getRotationMatrix2D(c, 45, 1.0), (a.shape[1], a.shape[0]))
                k = int(a.shape[0] * 0.2)
                a = a[k:-k, k:-k]
            m, freq_ok = profile_contrast(a, w)
            if ref is None:
                ref = max(m, 1e-6)
            rel = m / ref
            results[(row, w)] = (rel, bool(freq_ok), rel >= 0.3 and freq_ok)

    print(f"\n측정 배율: {ppm:.1f} px/mm  (1px = {1000 / ppm:.0f} µm)")
    print("선 굵기(mm) | " + " | ".join(f"{w:>5}" for w in WIDTHS))
    name = {"H": "가로선", "V": "세로선", "D": "45도선"}
    for row in ROWS:
        cells = []
        for w in WIDTHS:
            rel, fok, ok = results[(row, w)]
            cells.append(f"{'O' if ok else 'X'}{rel:4.2f}"[:5])
        print(f"{name[row]:<9} | " + " | ".join(cells))
    finest = {}
    for row in ROWS:
        ok_ws = [w for w in WIDTHS if results[(row, w)][2]]
        finest[row] = min(ok_ws) if ok_ws else None
    print("\n구분 가능한 가장 가는 선:", {name[k]: v for k, v in finest.items()})
    print("O = 대비 30% 이상 + 선 개수 일치(에일리어싱 아님), 숫자 = 1.0mm 대비 상대 대비")

    vis = cv2.cvtColor(cv2.resize(canon, None, fx=0.5, fy=0.5), cv2.COLOR_GRAY2BGR)
    for (row, w), (rel, fok, ok) in results.items():
        x0, y0 = patch_origin(row, WIDTHS.index(w))
        p1 = (int(x0 * S / 2), int(y0 * S / 2))
        p2 = (int((x0 + PATCH) * S / 2), int((y0 + PATCH) * S / 2))
        cv2.rectangle(vis, p1, p2, (0, 200, 0) if ok else (0, 0, 255), 3)
    out = f"{out_prefix}.png"
    cv2.imwrite(out, vis)
    print("시각화 저장:", out)
    return ppm, finest, results


# ---------------------------------------------------------------- live
def open_cam(index):
    api = cv2.CAP_V4L2 if sys.platform.startswith("linux") else (cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    cap = cv2.VideoCapture(index, api)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 2560)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1440)
    return cap


PROPS = {"width": cv2.CAP_PROP_FRAME_WIDTH, "height": cv2.CAP_PROP_FRAME_HEIGHT, "fps": cv2.CAP_PROP_FPS,
         "autofocus": cv2.CAP_PROP_AUTOFOCUS, "focus": cv2.CAP_PROP_FOCUS,
         "auto_exposure": cv2.CAP_PROP_AUTO_EXPOSURE, "exposure": cv2.CAP_PROP_EXPOSURE,
         "auto_wb": cv2.CAP_PROP_AUTO_WB, "wb_temperature": cv2.CAP_PROP_WB_TEMPERATURE,
         "brightness": cv2.CAP_PROP_BRIGHTNESS, "sharpness": cv2.CAP_PROP_SHARPNESS}


def print_props(cap):
    four = int(cap.get(cv2.CAP_PROP_FOURCC))
    print("FOURCC:", "".join(chr((four >> 8 * i) & 0xFF) for i in range(4)))
    for name, pid in PROPS.items():
        print(f"  {name:<15} {cap.get(pid)}")
    print("  (-1 또는 0만 나오는 항목은 이 백엔드에서 읽기를 지원하지 않는 것일 수 있음)")


def props(index=0):
    """제어 가능 항목 점검: 읽기 → 수동 초점 쓰기 → 다시 읽기"""
    if sys.platform.startswith("linux"):
        import subprocess
        for args in (["--list-devices"], ["-d", f"/dev/video{index}", "--list-ctrls-menus"],
                     ["-d", f"/dev/video{index}", "--list-formats-ext"]):
            try:
                print(subprocess.run(["v4l2-ctl"] + args, capture_output=True, text=True).stdout)
            except FileNotFoundError:
                print("v4l2-ctl 없음: sudo apt install v4l-utils")
                break
    cap = open_cam(index)
    for _ in range(10):
        cap.read()
    print("[현재 값]")
    print_props(cap)
    print("\n[수동 초점 쓰기 테스트]")
    print("  autofocus=0 :", cap.set(cv2.CAP_PROP_AUTOFOCUS, 0))
    f0 = cap.get(cv2.CAP_PROP_FOCUS)
    for target in (f0 + 30, f0):
        ok = cap.set(cv2.CAP_PROP_FOCUS, target)
        time.sleep(0.3)
        print(f"  focus={target} : set {ok}, 읽은 값 {cap.get(cv2.CAP_PROP_FOCUS)}")
    print("\n미리보기 키: p 설정 창 다시 열기(윈도우) | r 현재 값 출력 | w 현재 값 저장(cam_settings.json) | q 종료")
    if sys.platform == "win32":
        print("설정 창을 엽니다. 초점·노출·화이트밸런스 항목이 있고 '자동' 체크를 끌 수 있으면 제어 가능.")
        cap.set(cv2.CAP_PROP_SETTINGS, 1)
    win = "props preview"
    fails = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            fails += 1
            if fails > 30:
                print("프레임을 연속으로 못 읽었습니다. USB 연결이나 다른 프로그램(카메라 앱 등) 사용 여부를 확인하세요.")
                break
            continue
        fails = 0
        gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        sharp = cv2.Laplacian(gray[h // 3:2 * h // 3, w // 3:2 * w // 3], cv2.CV_64F).var()
        view = cv2.resize(fr, (w // 2, h // 2))
        cv2.putText(view, f"focus {cap.get(cv2.CAP_PROP_FOCUS):.0f}  sharp {sharp:.0f}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        cv2.imshow(win, view)
        k = cv2.waitKey(30) & 0xFF
        if k in (ord("q"), 27):
            break
        elif k == ord("p"):
            cap.set(cv2.CAP_PROP_SETTINGS, 1)
        elif k == ord("r"):
            print_props(cap)
        elif k == ord("w"):
            import json
            vals = {n: cap.get(pid) for n, pid in PROPS.items()}
            with open(paths.config("cam_settings.json"), "w", encoding="utf-8") as f:
                json.dump(vals, f, indent=2)
            print("저장: cam_settings.json", vals)
        if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:  # 창 X 버튼
            break
    cap.release()
    cv2.destroyAllWindows()


def live(index=0):
    cap = open_cam(index)
    af, ae = True, True
    focus = cap.get(cv2.CAP_PROP_FOCUS)
    expo = cap.get(cv2.CAP_PROP_EXPOSURE)
    zoom_c = None

    def on_mouse(ev, x, y, *_):
        nonlocal zoom_c
        if ev == cv2.EVENT_LBUTTONDOWN:
            zoom_c = (x * 2, y * 2)  # 표시 화면은 1/2 축소

    cv2.namedWindow("probe")
    cv2.setMouseCallback("probe", on_mouse)
    while True:
        ok, frame = cap.read()
        if not ok:
            print("프레임 읽기 실패")
            break
        h, w = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        c = gray[h // 3:2 * h // 3, w // 3:2 * w // 3]
        sharp = cv2.Laplacian(c, cv2.CV_64F).var()
        found = detect_chart(gray)
        view = cv2.resize(frame, (w // 2, h // 2))
        lines = [f"{w}x{h}  sharp {sharp:6.0f}",
                 f"AF {'on' if af else 'off'} focus {focus:.0f} | AE {'on' if ae else 'off'} exp {expo:.0f}"]
        if found:
            lines.append(f"chart markers {len(found)}/4  {px_per_mm(found):.1f} px/mm")
        for i, t in enumerate(lines):
            cv2.putText(view, t, (10, 28 + 26 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        if zoom_c:
            x, y = zoom_c
            r = 80
            x0, y0 = max(0, min(w - 2 * r, x - r)), max(0, min(h - 2 * r, y - r))
            crop = cv2.resize(frame[y0:y0 + 2 * r, x0:x0 + 2 * r], (480, 480), interpolation=cv2.INTER_NEAREST)
            view[0:min(480, view.shape[0]), view.shape[1] - 480:] = crop[:min(480, view.shape[0])]
        cv2.imshow("probe", view)
        k = cv2.waitKey(1) & 0xFF
        if k == ord("q"):
            break
        elif k == ord("a"):
            af = not af
            print("autofocus set:", cap.set(cv2.CAP_PROP_AUTOFOCUS, 1 if af else 0))
        elif k in (ord("["), ord("]")):
            af = False
            cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            focus += -5 if k == ord("[") else 5
            print("focus set:", cap.set(cv2.CAP_PROP_FOCUS, focus), focus)
        elif k == ord("e"):
            ae = not ae
            # V4L2: 3=auto, 1=manual / DSHOW: 0.75=auto, 0.25=manual
            v = (3 if ae else 1) if sys.platform.startswith("linux") else (0.75 if ae else 0.25)
            print("auto exposure set:", cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, v))
        elif k in (ord("-"), ord("=")):
            expo += -1 if k == ord("-") else 1
            print("exposure set:", cap.set(cv2.CAP_PROP_EXPOSURE, expo), expo)
        elif k == ord("p"):
            print("설정 창 열기:", cap.set(cv2.CAP_PROP_SETTINGS, 1), "(윈도우 DSHOW에서만 동작)")
            print_props(cap)
        elif k in (ord("s"), ord("c")):
            name = time.strftime("shot_%Y%m%d_%H%M%S.png")
            cv2.imwrite(name, frame)
            print("저장:", name, f"sharp={sharp:.0f}")
            if k == ord("c"):
                analyze_image(frame, name.replace("shot", "analysis").replace(".png", ""))
    cap.release()
    cv2.destroyAllWindows()


# ---------------------------------------------------------------- calibration
def charuco_points(gray, detector):
    ch_corners, ch_ids, _, _ = detector.detectBoard(gray)
    if ch_ids is None or len(ch_ids) < 8:
        return None, None
    obj, img = CH_BOARD.matchImagePoints(ch_corners, ch_ids)
    return obj, img


def calib(index=0, out=paths.config("camera_calib.yaml")):
    cap = open_cam(index)
    detector = cv2.aruco.CharucoDetector(CH_BOARD)
    objs, imgs, size = [], [], None
    K = D = None
    undist = False
    print("space: 현재 화면 수집 | k: 보정 실행 | u: 보정 전/후 보기 | q: 종료")
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        size = gray.shape[::-1]
        obj, img = charuco_points(gray, detector)
        show = cv2.undistort(frame, K, D) if (undist and K is not None) else frame.copy()
        if img is not None and not undist:
            for p in img.reshape(-1, 2):
                cv2.circle(show, (int(p[0]), int(p[1])), 6, (0, 255, 0), -1)
        n = 0 if img is None else len(img)
        cv2.putText(show, f"corners {n} | views {len(objs)} {'| UNDISTORTED' if undist else ''}",
                    (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 255), 3)
        cv2.imshow("calib", cv2.resize(show, (size[0] // 2, size[1] // 2)))
        k = cv2.waitKey(1) & 0xFF
        if k == ord("q"):
            break
        elif k == ord(" ") and img is not None:
            objs.append(obj)
            imgs.append(img)
            print(f"수집 {len(objs)}: 코너 {n}개")
        elif k == ord("k"):
            if len(objs) < 10:
                print("10장 이상 필요합니다 (권장 15~25장, 다양한 각도·위치)")
                continue
            rms, K, D, _, _ = cv2.calibrateCamera(objs, imgs, size, None, None)
            print(f"\nRMS 재투영 오차 {rms:.3f}px  (0.5px 이하면 양호, 1px 이상이면 재수집)")
            print(f"fx={K[0,0]:.1f} fy={K[1,1]:.1f} cx={K[0,2]:.1f} cy={K[1,2]:.1f}")
            print("왜곡 계수 k1 k2 p1 p2 k3:", np.round(D.ravel(), 4))
            fs = cv2.FileStorage(out, cv2.FILE_STORAGE_WRITE)
            fs.write("image_width", size[0]); fs.write("image_height", size[1])
            fs.write("camera_matrix", K); fs.write("dist_coeffs", D); fs.write("rms", rms)
            fs.release()
            print("저장:", out)
        elif k == ord("u"):
            undist = not undist
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "gen":
        gen()
    elif cmd == "props":
        props(int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    elif cmd == "calib":
        calib(int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    elif cmd == "live":
        live(int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    elif cmd == "analyze" and len(sys.argv) > 2:
        analyze_image(cv2.imread(sys.argv[2]), "analysis_" + sys.argv[2].rsplit(".", 1)[0].split("/")[-1])
    else:
        print(__doc__)
