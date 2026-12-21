"""검사대 화면 (BIOS 스타일, 키보드만으로 조작). 검사 로직은 station_core.py 에 있고 여기서는 그리기만 한다.

실행:  python inspection/main.py      (설정: inspection/config/station_config.json)

키 (모든 화면 공통)
  Space        검사 시작 (로봇암 신호 대신)
  <- ->, 1~4   화면 바꾸기: Main / Results / Files / System
  L / K        조명 켜기 / 끄기
  F            전체화면 <-> 창
  Q            끝내기 (Y 로 확인)
Results / Files
  Up Down      고르기          PgUp PgDn  한 쪽씩      Home End  처음 / 끝
  Tab          그림 종류 바꾸기 (판정 / 이상지도 / 원본)
  Enter        그림 크게 보기 (크게 보기에서 <- -> 이전·다음, Esc 돌아가기) / Files 에서는 폴더 들어가기
  Backspace    Files: 상위 폴더
  O            Files: 지금 폴더를 탐색기로 열기
System
  R            bank·지그·ROI 다시 읽기
  P            카메라 미리보기 켜기/끄기
"""
import os
import subprocess
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402,F401  (코드 폴더를 sys.path 에 넣음)

from station_core import Station  # noqa: E402
import desk_inspect as di  # noqa: E402

W, H = 1280, 720
TOP, TABS_Y, BODY_Y, FOOT_Y = 0, 32, 64, H - 30
SPLIT = 760
TABS = ["Main", "Results", "Files", "System"]

# 색 (RGB, PIL 기준)
C_BLUE = (0, 0, 170)
C_GRAY = (192, 192, 192)
C_WHITE = (255, 255, 255)
C_BLACK = (0, 0, 0)
C_DBLUE = (0, 0, 120)
C_LABEL = (0, 0, 170)
C_HI = (255, 255, 255)
RES_COL = {"PASS": (0, 140, 0), "FAIL": (200, 0, 0), "RETEST": (190, 120, 0)}

# 방향키 등 (Windows / Linux GTK)
# (Windows / Linux GTK / Linux Qt). 리눅스에서 키가 안 먹으면 python station_ui.py --keys 로 코드를 확인해 여기에 넣는다
K_LEFT, K_RIGHT = {2424832, 65361, 16777234}, {2555904, 65363, 16777236}
K_UP, K_DOWN = {2490368, 65362, 16777235}, {2621440, 65364, 16777237}
K_PGUP, K_PGDN = {2162688, 65365, 16777238}, {2228224, 65366, 16777239}
K_HOME, K_END = {2359296, 65360, 16777232}, {2293760, 65367, 16777233}
K_ENTER, K_ESC, K_TAB, K_BS = {13, 10, 16777220, 16777221}, {27, 16777216}, {9, 16777217}, {8, 65288, 16777219}


_FONT_CACHE = {}


def _font(names, size):
    """글꼴 정의만 돌려준다. 실제 글꼴은 화면 배율에 맞춰 Canvas 가 만든다."""
    return (tuple(names), size)


def _load_font(spec, k):
    key = (spec, round(spec[1] * k))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    names, size = spec
    f = None
    for n in names:
        for d in ("", "C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/truetype/nanum/"):
            try:
                f = ImageFont.truetype(d + n, max(8, round(size * k)))
                break
            except OSError:
                continue
        if f is not None:
            break
    _FONT_CACHE[key] = f or ImageFont.load_default()
    return _FONT_CACHE[key]


def screen_size():
    """모니터 해상도. 모르면 1920x1080."""
    try:
        if sys.platform == "win32":
            import ctypes
            u = ctypes.windll.user32
            u.SetProcessDPIAware()
            return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        import tkinter
        t = tkinter.Tk()
        wh = t.winfo_screenwidth(), t.winfo_screenheight()
        t.destroy()
        return wh
    except Exception:                       # noqa: BLE001
        return 1920, 1080


F_MONO = _font(["consola.ttf", "DejaVuSansMono.ttf"], 17)
F_MONO_B = _font(["consolab.ttf", "DejaVuSansMono-Bold.ttf"], 17)
F_KO = _font(["malgun.ttf", "NanumGothicCoding.ttf", "NanumGothic.ttf", "DejaVuSans.ttf"], 16)
F_BIG = _font(["consolab.ttf", "DejaVuSansMono-Bold.ttf"], 44)


class Canvas:
    """사각형·그림은 numpy(BGR)로, 글자는 PIL 로 모았다가 한 번에 그린다.
    좌표는 모두 1280x720 기준으로 쓰고, 실제로는 k 배(모니터 크기)로 그린다."""

    def __init__(self, k=1.0):
        self.k = k
        self.img = np.zeros((round(H * k), round(W * k), 3), np.uint8)
        self.texts = []
        self.clip = None            # (x, y) -> 글자가 넘으면 안 되는 오른쪽 끝(1280 기준). None 이면 화면 끝

    @staticmethod
    def font_of(s, font=None):
        return font or (F_KO if any(ord(c) > 127 for c in str(s)) else F_MONO)

    def width(self, s, font=None):
        """글자 폭(1280 기준 좌표)."""
        return _load_font(self.font_of(s, font), self.k).getlength(str(s)) / self.k

    def fit(self, s, maxw, font=None):
        """maxw 안에 들어가게 뒤를 자르고 '~' 를 붙인다."""
        s = str(s)
        if self.width(s, font) <= maxw:
            return s
        lo, hi = 0, len(s)
        while lo < hi:
            m = (lo + hi + 1) // 2
            if self.width(s[:m] + "~", font) <= maxw:
                lo = m
            else:
                hi = m - 1
        return s[:lo] + "~"

    def wrap(self, s, maxw, font=None, lines=3):
        """maxw 폭으로 줄을 나눈다. 띄어쓰기·'/'·'_' 에서 끊고, 없으면 글자 단위로 끊는다. 넘치면 마지막 줄을 자른다."""
        s, out = str(s), []
        while s and len(out) < lines:
            if self.width(s, font) <= maxw:
                out.append(s)
                s = ""
                break
            lo, hi = 1, len(s)
            while lo < hi:                          # 들어가는 가장 긴 앞부분
                m = (lo + hi + 1) // 2
                if self.width(s[:m], font) <= maxw:
                    lo = m
                else:
                    hi = m - 1
            cut = max(s.rfind(ch, 0, lo) for ch in " /_,")
            cut = cut + 1 if cut > lo // 2 else lo
            out.append(s[:cut].rstrip())
            s = s[cut:].lstrip()
        if s and out:
            out[-1] = self.fit(out[-1] + " " + s, maxw, font)
        return out or [""]

    def _p(self, *v):
        return [round(a * self.k) for a in v]

    def rect(self, x0, y0, x1, y1, rgb, fill=True, t=1):
        x0, y0, x1, y1 = self._p(x0, y0, x1, y1)
        cv2.rectangle(self.img, (x0, y0), (x1, y1), rgb[::-1], -1 if fill else max(1, round(t * self.k)))

    def line(self, x0, y0, x1, y1, rgb):
        x0, y0, x1, y1 = self._p(x0, y0, x1, y1)
        cv2.line(self.img, (x0, y0), (x1, y1), rgb[::-1], max(1, round(self.k)))

    def text(self, x, y, s, rgb=C_BLACK, font=None):
        s = str(s)
        font = self.font_of(s, font)
        right = self.clip(x, y) if self.clip else W - 4
        if x + self.width(s, font) > right:
            s = self.fit(s, right - x, font)
        self.texts.append((round(x * self.k), round(y * self.k), s, rgb, _load_font(font, self.k)))

    def image(self, im, x0, y0, w, h):
        """비율을 지켜 (w,h) 칸 안에 넣는다."""
        if im is None:
            return
        x0, y0, w, h = self._p(x0, y0, w, h)
        s = min(w / im.shape[1], h / im.shape[0])
        r = cv2.resize(im, (max(1, int(im.shape[1] * s)), max(1, int(im.shape[0] * s))), interpolation=cv2.INTER_AREA)
        ox, oy = x0 + (w - r.shape[1]) // 2, y0 + (h - r.shape[0]) // 2
        self.img[oy:oy + r.shape[0], ox:ox + r.shape[1]] = r

    def render(self):
        pil = Image.fromarray(cv2.cvtColor(self.img, cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil)
        for x, y, s, rgb, f in self.texts:
            d.text((x, y), s, fill=rgb, font=f)
        return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


class ImgCache:
    def __init__(self, n=24):
        self.n, self.d = n, {}

    def get(self, path):
        if not path or not os.path.exists(path):
            return None
        k = (path, os.path.getmtime(path))
        if k not in self.d:
            im = cv2.imread(path)
            if im is None:
                return None
            if im.shape[1] > 1600:                 # 원본(2560)은 줄여서 보관
                s = 1600 / im.shape[1]
                im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            self.d[k] = im
            if len(self.d) > self.n:
                self.d.pop(next(iter(self.d)))
        return self.d[k]


class JigOverlay:
    """카메라 미리보기 위에 저장된 지그 자리를 겹친다.
    노란 사각형 = jig_<조건>.json 의 자리, 반투명 그림 = 기준 기판(roi_ref.png)을 그 자리에 편 모양.
    카메라나 지그가 밀리면 실제 기판과 겹친 모양이 어긋나 보인다."""

    def __init__(self):
        self.key, self.quad, self.size, self.time, self.ref = None, None, None, "", None
        self.cache = {}

    def load(self, light):
        jp, rp = paths.config(f"jig_{light}.json"), paths.config("roi_ref.png")
        key = tuple((q, os.path.getmtime(q) if os.path.exists(q) else 0) for q in (jp, rp))
        if key == self.key:
            return
        self.key, self.quad, self.cache = key, None, {}
        if os.path.exists(jp):
            import json
            with open(jp, encoding="utf-8") as fp:
                j = json.load(fp)
            self.quad, self.size, self.time = np.array(j["quad"], np.float32), tuple(j["size"]), j.get("time", "")
        self.ref = cv2.imread(rp) if os.path.exists(rp) else None

    def draw(self, frame, light, ghost=True, maxw=1280):
        """반환: (그린 그림, 설명 한 줄)."""
        self.load(light)
        s = min(1.0, maxw / frame.shape[1])
        v = cv2.resize(frame, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else frame.copy()
        h, w = v.shape[:2]
        cv2.drawMarker(v, (w // 2, h // 2), (255, 255, 255), cv2.MARKER_CROSS, max(12, w // 40), 1)
        if self.quad is None:
            return v, f"no jig saved for '{light}' (jig_{light}.json)"
        q = self.quad * np.array([w / self.size[0], h / self.size[1]], np.float32)
        ck = (w, h)
        if ck not in self.cache:
            mask = np.zeros((h, w), np.uint8)
            cv2.fillPoly(mask, [q.astype(np.int32)], 255)
            g = None
            if self.ref is not None:
                rh, rw = self.ref.shape[:2]
                M = cv2.getPerspectiveTransform(np.float32([[0, 0], [rw, 0], [rw, rh], [0, rh]]), q)
                g = cv2.warpPerspective(self.ref, M, (w, h))
            self.cache = {ck: (mask, g)}
        mask, g = self.cache[ck]
        hsv = cv2.cvtColor(v, cv2.COLOR_BGR2HSV)
        blue = cv2.inRange(hsv, (di.BLUE_H[0], di.BLUE_S_MIN, di.BLUE_V_MIN), (di.BLUE_H[1], 255, 255))
        frac = float((blue[mask > 0] > 0).mean()) if mask.any() else 0.0
        if ghost and g is not None:
            m = mask > 0
            v[m] = (v[m] * 0.55 + g[m] * 0.45).astype(np.uint8)
        t = max(2, w // 400)
        cv2.polylines(v, [q.astype(np.int32)], True, (0, 255, 255), t)
        for a, b in ((0, 1), (0, 3)):                # 모서리 표시(왼쪽 위 = USB 쪽)
            d = (q[b] - q[a]) / np.linalg.norm(q[b] - q[a]) * max(20, w // 25)
            cv2.line(v, tuple(q[a].astype(int)), tuple((q[a] + d).astype(int)), (0, 0, 255), t * 2)
        c = q.mean(axis=0).astype(int)
        cv2.drawMarker(v, tuple(c), (0, 255, 255), cv2.MARKER_CROSS, max(16, w // 30), t)
        fs = max(0.5, w / 1600)
        for txt, pt in (("USB", q[0] * 0.75 + q[3] * 0.25 + np.float32([8, 0])),
                        ("ID", q[1] * 0.75 + q[2] * 0.25 - np.float32([60 * fs, 0]))):
            cv2.putText(v, txt, tuple(pt.astype(int)), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), 4)
            cv2.putText(v, txt, tuple(pt.astype(int)), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 255, 255), 2)
        ok = "board" if frac >= di.JIG_MIN_BLUE else "EMPTY?"
        return v, f"jig {light} (saved {self.time})   blue in jig {frac * 100:.0f}% ({ok}, >= {di.JIG_MIN_BLUE * 100:.0f}%)"


class UI:
    def __init__(self, st):
        self.st = st
        self.tab = 0
        self.sel = {"Results": 0, "Files": 0}
        self.kind = 0                               # 0 판정, 1 이상지도, 2 원본
        self.full = None                            # 크게 보기: (그림 경로 목록, 위치)
        self.quit_ask = False
        self.preview = False
        self.live_full = False                       # C: 카메라 맞추기 (전체 화면 미리보기 + 지그 모양)
        self.ghost = True
        self.jig = JigOverlay()
        self.root = os.path.abspath(st.save_dir)
        self.cwd = self.root
        self.cache = ImgCache()

    # ---------------------------------------------------------------- 공통 틀
    def frame(self, c, snap):
        c.rect(0, 0, W, H, C_GRAY)
        c.rect(0, TOP, W, TABS_Y, C_BLUE)
        c.text(W // 2 - 190, 6, f"PCB INSPECTION STATION  {snap['cfg']['station_id']}", C_WHITE, F_MONO_B)
        c.text(W - 110, 6, time.strftime("%H:%M:%S"), C_WHITE)
        c.rect(0, TABS_Y, W, BODY_Y - 2, C_BLUE)
        x = 16
        for i, t in enumerate(TABS):
            w = 14 + 10 * len(t) + 14
            if i == self.tab:
                c.rect(x - 4, TABS_Y + 3, x + w, BODY_Y - 5, C_GRAY)
                c.text(x + 8, TABS_Y + 6, f"{i + 1} {t}", C_BLUE, F_MONO_B)
            else:
                c.text(x + 8, TABS_Y + 6, f"{i + 1} {t}", C_WHITE)
            x += w + 16
        st = snap["state"].upper() + (f" ({snap['step']})" if snap["step"] else "")
        col = (255, 255, 0) if snap["state"] == "busy" else C_WHITE
        c.text(W - 330, TABS_Y + 6, f"STATE: {st}", col, F_MONO_B)
        c.rect(6, BODY_Y + 4, SPLIT - 4, FOOT_Y - 6, C_BLUE, fill=False, t=2)
        c.rect(SPLIT + 4, BODY_Y + 4, W - 6, FOOT_Y - 6, C_BLUE, fill=False, t=2)
        c.rect(0, FOOT_Y, W, H, C_BLUE)

    def footer(self, c, s):
        c.text(12, FOOT_Y + 5, s, C_WHITE)

    def kv(self, c, x, y, k, v, vcol=C_BLACK, kw=150, lh=22, lines=2):
        """값이 칸을 넘으면 다음 줄로 넘긴다(최대 lines 줄). 반환: 쓴 높이."""
        c.text(x, y, k, C_LABEL)
        right = c.clip(x, y) if c.clip else W - 4
        rows = c.wrap(": " + str(v), right - x - kw, lines=lines)
        for i, r in enumerate(rows):
            c.text(x + kw + (0 if i == 0 else c.width(": ")), y + i * lh, r, vcol)
        return lh * len(rows)

    def section(self, c, x, y, title):
        c.text(x, y, title, C_BLUE, F_MONO_B)
        c.line(x, y + 22, x + 700, y + 22, C_BLUE)

    @staticmethod
    def rpaths(r):
        return [r.get("view") or "", r.get("anom") or "", r.get("raw") or ""]

    def pick_img(self, r):
        ps = self.rpaths(r)
        p = ps[self.kind] or next((q for q in ps if q), "")
        return p, self.cache.get(p)

    # ---------------------------------------------------------------- Main
    def draw_main(self, c, snap):
        x, y = 22, BODY_Y + 14
        self.section(c, x, y, "System Status")
        y += 32
        cam, led, link = snap["camera"], snap["led"], snap["link"]
        ok_col = lambda b: (0, 120, 0) if b else (200, 0, 0)   # noqa: E731
        y += self.kv(c, x, y, "Camera", "OK" if cam["ok"] else f"ERROR {cam['error']}", ok_col(cam["ok"])) + 2
        y += self.kv(c, x, y, "Light (serial)", f"{led['port']} " + ("connected, " + led["state"] + (f" ({led['error']})" if led.get("error") else "")
                                                                       if led["connected"]
                                                                       else "NOT CONNECTED"), ok_col(led["connected"])) + 2
        y += self.kv(c, x, y, "Link", f"{link['link']}  {'connected' if link['connected'] else 'not connected'}  "
                                      f"unsent {link['pending']}  acked {link['acked']}"
                                      + (f"  ({link['error']})" if link.get("error") and not link["connected"] else ""),
                     ok_col(link["connected"])) + 2
        y += self.kv(c, x, y, "Condition", f"{snap['light']}   jig {'OK' if snap['jig'] else 'NONE'}   "
                                           f"bank {'OK' if snap['bank'] else 'NONE'}", ok_col(snap["jig"] and snap["bank"])) + 2
        pr = snap.get("present")
        y += self.kv(c, x, y, "Board in jig", f"{pr}  (light on)" if pr else "- (no label seen)",
                     (0, 120, 0) if pr else C_DBLUE) + 2
        t = snap["today"]
        y += self.kv(c, x, y, "Today", f"PASS {t.get('PASS', 0)}   FAIL {t.get('FAIL', 0)}   RETEST {t.get('RETEST', 0)}") + 8

        self.section(c, x, y, "Last Inspection")
        y += 34
        if snap["results"]:
            r = snap["results"][-1]
            c.text(x, y, r["result"], RES_COL.get(r["result"], C_BLACK), F_BIG)
            c.text(x + 200, y + 4, r["board_id"], C_BLACK, F_MONO_B)
            c.text(x + 200, y + 28, r["time"], C_DBLUE)
            y += 62
            y += self.kv(c, x, y, "Reasons", r["reasons"] or "-", RES_COL.get(r["result"], C_BLACK)) + 2
            y += self.kv(c, x, y, "Chip height", f"{r['chip_h_mm']} mm" if r["chip_h_mm"] else "-") + 2
            y += self.kv(c, x, y, "Cycle / ECC",
                         f"{r['cycle_ms']} ms   ECC {r['ecc'] or '-'}   light {r['led']}  gray {r['gray']}") + 12
        else:
            c.text(x, y, "no inspection yet", C_DBLUE); y += 34
        self.section(c, x, y, "Events")
        y += 30
        lv = {"error": (200, 0, 0), "warn": (150, 80, 0)}
        room = max(1, (FOOT_Y - 12 - y) // 20)          # 남은 줄 수. 최근 것부터 채운 뒤 위에서 아래로 그린다
        maxw = SPLIT - 12 - x
        blocks = []
        for tm, level, text in reversed(snap["events"]):
            rows = c.wrap(f"{tm} {text}", maxw - 70, lines=3)
            if sum(len(b[1]) for b in blocks) + len(rows) > room:
                break
            blocks.append((level, rows))
        for level, rows in reversed(blocks):
            for i, r in enumerate(rows):
                c.text(x + (0 if i == 0 else 70), y, r, lv.get(level, C_BLACK))
                y += 20

        # 오른쪽: 최근 그림 + 최근 목록
        rx = SPLIT + 16
        if self.preview:
            f = self.st.cam.preview()
            c.text(rx, BODY_Y + 12, "CAMERA + JIG (P: off, C: large)", C_BLUE, F_MONO_B)
            if f is None:
                c.text(rx, BODY_Y + 60, "no camera frame", (200, 0, 0))
            else:
                v, info = self.jig.draw(f, snap["light"], self.ghost, maxw=800)
                c.image(v, rx, BODY_Y + 36, W - rx - 16, 290)
                c.text(rx, BODY_Y + 328, info, C_DBLUE)
        elif snap["results"]:
            p, im = self.pick_img(snap["results"][-1])
            c.text(rx, BODY_Y + 12, ["VIEW", "ANOMALY", "RAW"][self.kind] + "  " + os.path.basename(p), C_BLUE)
            c.image(im, rx, BODY_Y + 36, W - rx - 16, 300)
        y = BODY_Y + 350
        c.text(rx, y, "Recent", C_BLUE, F_MONO_B)
        y += 26
        for r in reversed(snap["results"][-10:]):
            c.text(rx, y, r["time"][11:], C_DBLUE)
            c.text(rx + 90, y, r["board_id"][:8], C_BLACK)
            c.text(rx + 180, y, r["result"], RES_COL.get(r["result"], C_BLACK), F_MONO_B)
            c.text(rx + 260, y, (r["reasons"] or "")[:22], C_BLACK)
            y += 22
        self.footer(c, "Space: inspect   L/K: light on/off   <- ->/1-4: screen   Tab: image   P: preview   C: camera+jig   F: full   Q: quit")

    # ---------------------------------------------------------------- Results
    def draw_results(self, c, snap):
        rs = list(reversed(snap["results"]))
        n = len(rs)
        s = self.sel["Results"] = max(0, min(self.sel["Results"], n - 1))
        x, y = 22, BODY_Y + 14
        self.section(c, x, y, f"Results ({n})")
        y += 32
        rows = (FOOT_Y - 20 - y) // 24
        top = max(0, min(s - rows // 2, n - rows))
        for i in range(top, min(n, top + rows)):
            r = rs[i]
            if i == s:
                c.rect(x - 4, y - 2, SPLIT - 12, y + 21, C_BLUE)
            fg = C_WHITE if i == s else C_BLACK
            c.text(x, y, r["time"][5:], fg)
            c.text(x + 160, y, r["board_id"][:8], fg)
            c.text(x + 250, y, r["result"], C_WHITE if i == s else RES_COL.get(r["result"], C_BLACK), F_MONO_B)
            c.text(x + 330, y, (r["reasons"] or "")[:38], fg)
            y += 24
        if n:
            r = rs[s]
            rx = SPLIT + 16
            p, im = self.pick_img(r)
            c.text(rx, BODY_Y + 12, ["VIEW", "ANOMALY", "RAW"][self.kind] + " (Tab)", C_BLUE, F_MONO_B)
            c.image(im, rx, BODY_Y + 36, W - rx - 16, 330)
            y = BODY_Y + 380
            for k, v in [("Board", r["board_id"]), ("Result", r["result"]), ("Reasons", r["reasons"] or "-"),
                         ("Chip h", r["chip_h_mm"] or "-"), ("ECC", r["ecc"] or "-"), ("Cycle", f"{r['cycle_ms']} ms"),
                         ("Trigger", r["trigger"]), ("Msg id", r["msg_id"]), ("File", os.path.basename(p))]:
                self.kv(c, rx, y, k, str(v)[:44], kw=80)
                y += 22
        self.footer(c, "Up/Down PgUp/PgDn Home/End: select   Tab: image type   Enter: full view   Space: inspect")

    # ---------------------------------------------------------------- Files
    def entries(self):
        try:
            names = os.listdir(self.cwd)
        except OSError:
            return []
        dirs = sorted([n for n in names if os.path.isdir(os.path.join(self.cwd, n))], reverse=True)
        files = sorted([n for n in names if not os.path.isdir(os.path.join(self.cwd, n))], reverse=True)
        return [n + "/" for n in dirs] + files

    def draw_files(self, c, snap):
        es = self.entries()
        n = len(es)
        s = self.sel["Files"] = max(0, min(self.sel["Files"], n - 1))
        x, y = 22, BODY_Y + 14
        rel = os.path.relpath(self.cwd, os.path.dirname(self.root))
        self.section(c, x, y, f"{rel}  ({n})")
        y += 32
        rows = (FOOT_Y - 20 - y) // 24
        top = max(0, min(s - rows // 2, n - rows))
        for i in range(top, min(n, top + rows)):
            if i == s:
                c.rect(x - 4, y - 2, SPLIT - 12, y + 21, C_BLUE)
            c.text(x, y, es[i][:70], C_WHITE if i == s else (C_BLUE if es[i].endswith("/") else C_BLACK))
            y += 24
        if n and not es[s].endswith("/"):
            p = os.path.join(self.cwd, es[s])
            rx = SPLIT + 16
            if es[s].lower().endswith((".png", ".jpg", ".jpeg")):
                c.image(self.cache.get(p), rx, BODY_Y + 16, W - rx - 16, 360)
            st = os.stat(p)
            self.kv(c, rx, BODY_Y + 400, "Size", f"{st.st_size / 1024:.0f} KB", kw=80)
            self.kv(c, rx, BODY_Y + 422, "Modified", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)), kw=80)
        self.footer(c, "Up/Down: select   Enter: open   Backspace: up   O: open in file explorer   Space: inspect")

    # ---------------------------------------------------------------- System
    def draw_system(self, c, snap):
        x, y = 22, BODY_Y + 14
        self.section(c, x, y, "Configuration (station_config.json)")
        y += 32
        for k, v in snap["cfg"].items():
            if y > FOOT_Y - 190:
                c.text(x, y, "... (more in station_config.json)", C_DBLUE)
                y += 22
                break
            y += self.kv(c, x, y, k, repr(v) if isinstance(v, str) else str(v), kw=170, lines=1)
        y += 10
        self.section(c, x, y, "Devices")
        y += 32
        cam, led, link = snap["camera"], snap["led"], snap["link"]
        y += self.kv(c, x, y, "camera", f"{cam['source']}  ok={cam['ok']}  frames={cam['frames']}  {cam['error']}", kw=170)
        y += self.kv(c, x, y, "serial", f"{led['port']}  connected={led['connected']}  state={led['state']}", kw=170)
        y += self.kv(c, x, y, "serial error", led["error"] or "-", kw=170)
        y += self.kv(c, x, y, "link", f"{link['link']}  unsent={link['pending']}  acked={link['acked']}", kw=170)
        self.kv(c, x, y, "link error", link["error"] or "-", kw=170, lines=3)
        rx = SPLIT + 16
        for i, line in enumerate(["L : light ON (test)", "K : light OFF", "R : reload bank / jig / ROI",
                                  "P : camera preview on Main", "C : camera + jig (align camera)", "Edit station_config.json and",
                                  "restart to change port, camera,", "condition (light) or link."]):
            c.text(rx, BODY_Y + 16 + i * 26, line, C_BLUE)
        self.footer(c, "L/K: light on/off   R: reload   P: preview   Space: inspect   Q: quit")

    # ---------------------------------------------------------------- 카메라 맞추기
    def draw_live_full(self, c, snap):
        c.rect(0, 0, W, H, C_BLACK)
        f = self.st.cam.preview()
        if f is None:
            c.text(40, 60, "no camera frame (replay mode or camera lost)", (255, 80, 80), F_MONO_B)
            info = ""
        else:
            v, info = self.jig.draw(f, snap["light"], self.ghost, maxw=round(W * c.k))
            c.image(v, 0, 0, W, H - 54)
        c.rect(0, H - 54, W, H, C_BLUE)
        c.text(12, H - 50, info, C_WHITE)
        c.text(12, H - 27, "Yellow = saved jig  Red corner = USB side top-left  Ghost = reference board   "
                           "Tab: ghost on/off  L/K: light  C/Esc: back", C_WHITE)

    # ---------------------------------------------------------------- 크게 보기
    def draw_full(self, c):
        paths, i = self.full
        c.rect(0, 0, W, H, C_BLACK)
        c.image(self.cache.get(paths[i]), 0, 0, W, H - 30)
        c.rect(0, H - 30, W, H, C_BLUE)
        c.text(12, H - 25, f"[{i + 1}/{len(paths)}] {paths[i]}   <- ->: prev/next   Esc/Enter: back", C_WHITE)

    # ---------------------------------------------------------------- 키
    def on_key(self, k, snap):
        ch = chr(k & 0xFF).lower() if 0 <= (k & 0xFF) < 128 and k < 256 else ""
        if self.quit_ask:
            if ch == "y":
                return False
            self.quit_ask = False
            return True
        if self.live_full:
            if k in K_ESC or ch == "c" or k in K_ENTER:
                self.live_full = False
            elif k in K_TAB:
                self.ghost = not self.ghost
            elif ch == "l":
                self.st.led_test(True)
            elif ch == "k":
                self.st.led_test(False)
            elif ch == "q":
                self.live_full, self.quit_ask = False, True
            return True
        if self.full:
            paths, i = self.full
            if k in K_ESC or k in K_ENTER:
                self.full = None
            elif k in K_LEFT:
                self.full = (paths, max(0, i - 1))
            elif k in K_RIGHT:
                self.full = (paths, min(len(paths) - 1, i + 1))
            return True
        if ch == " ":
            self.st.trigger("manual")
        elif ch == "q":
            self.quit_ask = True
        elif k in K_LEFT:
            self.tab = (self.tab - 1) % len(TABS)
        elif k in K_RIGHT:
            self.tab = (self.tab + 1) % len(TABS)
        elif ch in "1234" and ch:
            self.tab = int(ch) - 1
        elif k in K_TAB:
            self.kind = (self.kind + 1) % 3
        elif ch == "p":
            self.preview = not self.preview
        elif ch == "c":
            self.live_full = True
        elif ch == "l":
            self.st.led_test(True)
        elif ch == "k":
            self.st.led_test(False)
        else:
            name = TABS[self.tab]
            if name in ("Results", "Files"):
                self.list_key(k, ch, name, snap)
            elif name == "System" and ch == "r":
                self.st.reload_bank()
        return True

    def list_key(self, k, ch, name, snap):
        n = len(snap["results"]) if name == "Results" else len(self.entries())
        s = self.sel[name]
        step = 10
        if k in K_UP:
            s -= 1
        elif k in K_DOWN:
            s += 1
        elif k in K_PGUP:
            s -= step
        elif k in K_PGDN:
            s += step
        elif k in K_HOME:
            s = 0
        elif k in K_END:
            s = n - 1
        self.sel[name] = max(0, min(s, n - 1))
        if name == "Results" and k in K_ENTER and n:
            rs = list(reversed(snap["results"]))
            ps = [p for p in self.rpaths(rs[self.sel[name]]) if p]
            if ps:
                self.full = (ps, min(self.kind, len(ps) - 1))
        elif name == "Files":
            es = self.entries()
            if k in K_ENTER and es:
                e = es[self.sel[name]]
                if e.endswith("/"):
                    self.cwd, self.sel[name] = os.path.join(self.cwd, e[:-1]), 0
                elif e.lower().endswith((".png", ".jpg", ".jpeg")):
                    imgs = [os.path.join(self.cwd, x) for x in es if x.lower().endswith((".png", ".jpg", ".jpeg"))]
                    self.full = (imgs, imgs.index(os.path.join(self.cwd, e)))
            elif k in K_BS and os.path.abspath(self.cwd) != self.root:
                prev = os.path.basename(self.cwd)
                self.cwd = os.path.dirname(self.cwd)
                es = self.entries()
                self.sel[name] = es.index(prev + "/") if prev + "/" in es else 0
            elif ch == "o":
                if sys.platform == "win32":
                    os.startfile(self.cwd)          # noqa: S606
                else:
                    subprocess.Popen(["xdg-open", self.cwd])

    # ---------------------------------------------------------------- 반복
    def run(self):
        sw, sh = self.st.cfg.get("ui_size") or screen_size()
        k = min(sw / W, sh / H)
        cv2.namedWindow("station", cv2.WINDOW_NORMAL)
        cv2.setWindowProperty("station", cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        full = True
        while True:
            snap = self.st.snapshot()
            c = Canvas(k)
            if not self.full and not self.live_full:
                c.clip = lambda x, y: (SPLIT - 10 if x < SPLIT else W - 12) if BODY_Y <= y < FOOT_Y else W - 4
            if self.live_full:
                self.draw_live_full(c, snap)
            elif self.full:
                self.draw_full(c)
            else:
                self.frame(c, snap)
                [self.draw_main, self.draw_results, self.draw_files, self.draw_system][self.tab](c, snap)
                if self.quit_ask:
                    c.rect(W // 2 - 200, H // 2 - 50, W // 2 + 200, H // 2 + 50, C_BLUE)
                    c.text(W // 2 - 150, H // 2 - 12, "Quit station?  Y / N", C_WHITE, F_MONO_B)
            img = c.render()
            if img.shape[1] < sw or img.shape[0] < sh:      # 모니터 비율이 16:9 가 아니면 가운데에 놓는다
                pad = np.zeros((sh, sw, 3), np.uint8)
                pad[:] = C_BLUE[::-1]
                oy, ox = (sh - img.shape[0]) // 2, (sw - img.shape[1]) // 2
                pad[oy:oy + img.shape[0], ox:ox + img.shape[1]] = img
                img = pad
            cv2.imshow("station", img)
            key = cv2.waitKeyEx(50)
            if key != -1 and (key & 0xFF) == ord("f") and key < 256:   # F: 전체화면 <-> 창
                full = not full
                cv2.setWindowProperty("station", cv2.WND_PROP_FULLSCREEN,
                                      cv2.WINDOW_FULLSCREEN if full else cv2.WINDOW_NORMAL)
                if not full:
                    cv2.resizeWindow("station", sw * 2 // 3, sh * 2 // 3)
                continue
            if key != -1 and SHOW_KEYS:
                print("key code:", key)
            if key != -1 and not self.on_key(key, snap):
                break
            if cv2.getWindowProperty("station", cv2.WND_PROP_VISIBLE) < 1:
                break
        cv2.destroyAllWindows()


SHOW_KEYS = "--keys" in sys.argv


def main():
    st = Station()
    try:
        UI(st).run()
    finally:
        st.close()


if __name__ == "__main__":
    main()
