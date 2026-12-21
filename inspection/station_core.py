"""검사대 운용 프로그램 본체 (화면 없음). 화면은 inspection/main.py 가 이 모듈을 불러서 그린다.

한 번의 검사(cycle)
  1. 시작 신호: 로봇암(/inspection/trigger) 또는 수동(UI 의 space, 지금은 로봇암 대신)
  2. 조명 켜기(시리얼 led_on) -> led_settle_s 기다림 -> 그 뒤에 들어온 새 프레임 촬영
  3. 기판 있음 확인: 지그 사각형 안 파란 비율 >= JIG_MIN_BLUE (조명을 켠 뒤에 잰다)
  4. 밝기 확인: 지그 사각형 안 평균 밝기가 board_gray_range 안인지 (LED 고장·확산판 빠짐 감지)
  5. 부품 검사(parts_inspect.check_raw) -> PASS / FAIL / RETEST
  6. 조명 끄기(오류가 나도 반드시)
  7. 저장(사진, results.csv) -> 관제에 INS_RESULT(ACK 받을 때까지 다시 보냄), 로봇암에 DONE

안전 원칙: 다른 장치가 없어도 진행한다.
  - 시리얼(LED)이 없으면 경고만 하고 촬영한다. 밝기 확인이 실제 조명 상태를 판단한다.
  - 관제·ROS2 가 없으면 결과는 outbox.jsonl 에 쌓였다가 연결되면 보낸다.
  - 카메라가 끊기면 다시 연결을 시도하고, 그동안 시작 신호는 RETEST(camera) 로 답한다.
  - 검사 중 예외가 나도 프로그램은 멈추지 않고 RETEST(error) 로 기록한다.
  - 검사 중에 들어온 시작 신호는 무시하고 EVENT 로 알린다(중복 검사 방지).

화면 없이 실행:  python inspection/station_core.py      (Enter = 검사 시작, q Enter = 끝)
시험(카메라 없이): inspection/config/station_config.json 의 "camera" 를 "replay:shots/20261215_122750/*_raw.png" 로
                  (상대 경로는 data/ 기준)
"""
import csv
import glob
import json
import os
import queue
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import cv2
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))  # 프로젝트 루트
import paths  # noqa: E402,F401  (코드 폴더를 sys.path 에 넣음)

import desk_inspect as di  # noqa: E402
import parts_inspect as pi  # noqa: E402
from station_link import make_link  # noqa: E402
import checks as ck  # noqa: E402

CONFIG = paths.config("station_config.json")
RESULT_FIELDS = ["time", "msg_id", "board_id", "result", "reasons", "chip_h_mm", "ecc", "cycle_ms",
                 "trigger", "led", "gray", "jig_blue", "raw", "view", "anom"]


def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


# ---------------------------------------------------------------- 조명 (시리얼)
class Led:
    """아두이노 조명(inspection/firmware/station_light). 명령마다 응답 "LIGHT n" 을 읽어 실제로 바뀌었는지 확인한다.
    12/21 실측: 포트를 열면 아두이노가 리셋되어 약 1.5초 뒤 READY, 명령 응답은 약 4ms."""
    REPLY_S = 0.3              # 응답 기다리는 시간
    BOOT_S = 3.0               # 포트를 연 뒤 READY 를 기다리는 최대 시간

    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.ser, self.state, self.error, self._next_try = None, "off", "", 0.0
        self.level, self.port = None, ""
        self.lock = threading.RLock()            # 검사·ID 감시·화면 시험이 같이 쓴다
        self.connect()

    def _find_port(self):
        """serial_port 에 * 가 있으면 glob 으로 찾는다. 예: /dev/serial/by-id/usb-Arduino*
        (by-id 이름은 USB 를 다시 꽂아도 바뀌지 않는다. /dev/ttyACM0 은 ACM1 로 바뀔 수 있다)"""
        p = self.cfg["serial_port"]
        if any(c in p for c in "*?["):
            hit = sorted(glob.glob(p))
            return hit[0] if hit else ""
        return p

    def connect(self):
        if self.ser is not None or time.time() < self._next_try:
            return self.ser is not None
        self._next_try = time.time() + 5.0
        try:
            import serial
            self.port = self._find_port()
            if not self.port:
                raise IOError(f"no port matches {self.cfg['serial_port']}")
            self.ser = serial.Serial(self.port, self.cfg["serial_baud"], timeout=0.05)
            # 아두이노는 포트를 열면 리셋된다. 고정 2초 대신 READY 를 받으면 바로 쓴다
            end, ready = time.time() + self.BOOT_S, False
            while time.time() < end and not ready:
                ready = self.ser.readline().strip() == b"READY"
            self.error = "" if ready else "no READY (old firmware?)"
            self.log("info", f"LED serial {self.port} connected{'' if ready else ' (no READY)'}")
        except Exception as e:                 # noqa: BLE001
            self.ser, self.error = None, str(e)
        return self.ser is not None

    def _send(self, cmd):
        with self.lock:
            return self._send_locked(cmd)

    @staticmethod
    def _expect(cmd):
        if cmd == "0":
            return 0
        if cmd == "1":
            return 255
        if cmd.startswith("b") and cmd[1:].isdigit():
            return max(0, min(255, int(cmd[1:])))
        return None

    def _send_locked(self, cmd):
        """보내고 응답 LIGHT n 을 확인한다. 응답이 없거나 값이 다르면 False (조명 상태를 모름)."""
        if not self.connect():
            return False
        try:
            self.ser.reset_input_buffer()      # 지난 응답이 남아 있지 않게
            self.ser.write((cmd + self.cfg.get("line_end", "\n")).encode())
            self.ser.flush()
            want, end = self._expect(cmd), time.time() + self.REPLY_S
            while time.time() < end:
                ln = self.ser.readline().decode(errors="replace").strip()
                if ln.startswith("LIGHT "):
                    got = int(ln.split()[1])
                    self.level = got
                    if want is None or got == want:
                        self.error = ""
                        return True
                    self.error = f"reply {ln}, want {want}"
                    return False
                if ln == "ERR":
                    self.error = f"arduino ERR for {cmd!r}"
                    return False
            self.error = f"no reply to {cmd!r} in {self.REPLY_S}s"
            return False
        except Exception as e:                 # noqa: BLE001  케이블이 빠지면 다음 명령 때 다시 연결
            self.error = str(e)
            try:
                self.ser.close()
            except Exception:                  # noqa: BLE001
                pass
            self.ser = None
            return False

    def on(self):
        ok = self._send(self.cfg["led_on"])
        self.state = "on" if ok else "unknown"
        return ok

    def off(self):
        ok = self._send(self.cfg["led_off"])
        self.state = "off" if ok else "unknown"
        return ok

    def info(self):
        return {"port": self.port or self.cfg["serial_port"], "connected": self.ser is not None, "state": self.state,
                "level": self.level, "error": self.error}


# ---------------------------------------------------------------- 카메라
class Camera:
    """프레임을 계속 받아 두는 스레드. 버퍼에 남은 옛 프레임을 쓰지 않도록 '조명을 켠 뒤' 프레임을 기다린다."""

    def __init__(self, src, log):
        self.src, self.log = src, log
        self.frame, self.t, self.n = None, 0.0, 0
        self.ok, self.error = False, ""
        self.lock = threading.Lock()
        self._stop = False
        self.replay = isinstance(src, str) and src.startswith("replay:")
        self.files = sorted(glob.glob(paths.resolve_data(src[7:]))) if self.replay else []
        self.ri = 0
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def _open(self):
        cap = di.open_cam(int(self.src))
        for _ in range(5):
            cap.read()
        di.apply_settings(cap)
        return cap

    def _run(self):
        if self.replay:
            self.ok = bool(self.files)
            self.error = "" if self.files else "replay: no files"
            return
        cap = None
        while not self._stop:
            if cap is None:
                try:
                    cap = self._open()
                except Exception as e:         # noqa: BLE001
                    cap, self.error = None, str(e)
                if cap is None or not cap.isOpened():
                    self.ok, self.error, cap = False, self.error or "camera open failed", None
                    time.sleep(2.0)
                    continue
                self.log("info", "camera connected")
            ok, f = cap.read()
            if not ok or f is None:
                self.ok, self.error = False, "read failed"
                self.log("error", "camera read failed -> reconnect", code="CAM_LOST")
                cap.release()
                cap = None
                time.sleep(1.0)
                continue
            with self.lock:
                self.frame, self.t, self.n, self.ok, self.error = f, time.time(), self.n + 1, True, ""
        if cap is not None:
            cap.release()

    def grab_after(self, t0, timeout=3.0):
        """t0 이후에 들어온 프레임 하나. 시험 모드(replay)는 저장된 사진을 차례로 준다."""
        if self.replay:
            if not self.files:
                return None
            f = cv2.imread(self.files[self.ri % len(self.files)])
            self.ri += 1
            return f
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if self.frame is not None and self.t > t0:
                    return self.frame.copy()
            time.sleep(0.01)
        return None

    def preview(self):
        if self.replay:
            return None
        with self.lock:
            return None if self.frame is None else self.frame.copy()

    def info(self):
        return {"source": str(self.src), "ok": self.ok, "error": self.error, "frames": self.n}

    def stop(self):
        """읽기 스레드가 cap.read() 를 끝내고 카메라를 놓을 때까지 기다린다.
        기다리지 않고 끝내면 OpenCV 안에 있던 스레드가 강제로 끊겨 비정상 종료(SIGABRT)한다 (12/18 11:30 crash)."""
        self._stop = True
        th = getattr(self, "_th", None)
        if th is not None and th.is_alive():
            th.join(timeout=3.0)


# ---------------------------------------------------------------- 검사대
# RETEST 이유 -> /cell/event 코드 (docs/CELL_PROTOCOL_v2.md 7-2절)
RETEST_EVENT = {"no_id": ("warn", "NO_ID", "라벨 못 읽음", "retry"),
                "camera": ("error", "CAM_LOST", "카메라 프레임 없음", "retry"),
                "no_board": ("warn", "NO_BOARD", "지그에 기판 없음", "skip"),
                "light_check": ("error", "LIGHT_FAIL", "조명 밝기 범위 밖", "retry"),
                "no_bank": ("error", "NO_BANK", "이 조건의 bank 없음, 판정 불가", "wait_operator"),
                "error": ("error", "INSPECT_ERROR", "검사 중 오류", "retry")}


class Station:
    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.save_dir = paths.resolve_data(self.cfg["save_dir"])   # 상대 경로는 data/ 기준
        os.makedirs(self.save_dir, exist_ok=True)
        self.lock = threading.Lock()
        self.events = []                        # (시각, 등급, 내용) 최근 200개
        self.state, self.step = "starting", ""
        self.results = self._load_results()     # 최근 결과(오래된 것 -> 새 것)
        self.today = self._count_today()
        self.trig = queue.Queue()
        # 원본 PNG(약 140ms)·이상 지도 그림은 결과를 보낸 뒤 뒤에서 쓴다. 한 줄로 차례대로 쓴다
        self._saver = ThreadPoolExecutor(1, thread_name_prefix="save")
        self._busy = False
        self._stop = False
        self._led_warned = False
        self.present = None                     # 지그에 있는 기판 ID (라벨을 읽으면 조명을 켠다)
        self._present_since = 0.0
        self._auto_done = False                 # 이번에 넣은 기판을 자동 검사했는지 (빼면 초기화)
        self._retests = 0                       # 이번에 넣은 기판의 연속 RETEST 수
        self.estop, self.estop_released = False, False
        self.ins = {"state": "IDLE", "product_id": "", "progress": 0, "checks": [], "detail": ""}
        self.light = self.cfg["light"]
        self.has_jig = di.use_jig(self.light)
        self.rois = pi.load_rois()
        self.bank_name = self.cfg.get("bank") or self.light   # 지그 자리(light)와 bank 를 따로 쓸 수 있게
        self.bank_ok = pi.load_bank(self.bank_name, self.rois) is not None
        self.led = Led(self.cfg, self.log)
        self.cam = Camera(self.cfg["camera"], self.log)
        self.link, err = make_link(self.cfg, os.path.join(self.save_dir, "outbox.jsonl"), self.trigger, self.on_estop)
        if err:
            self.log("warn", err)
        if not self.has_jig:
            self.log("warn", f"no jig_{self.light}.json: board outline mode")
        if not self.bank_ok:
            self.log("error", f"no bank_{self.bank_name}: every cycle -> RETEST(no_bank)", code="NO_BANK",
                     action="wait_operator", stage="BOOT")
        self.log("info", f"link {self.link.name}, trigger_mode {self.mode()}, resend "
                         f"{self.link.resend_s():g}s, station {self.cfg['station_id']}")
        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._heartbeat, daemon=True).start()
        threading.Thread(target=self._watch_id, daemon=True).start()
        self.state = "ready"

    def mode(self):
        """검사 시작 방식: id = 라벨을 읽고 auto_start_delay_s 뒤 자동(지금), arm = 로봇암 신호(나중), manual = Space 만."""
        return self.cfg.get("trigger_mode", "id")

    # ---- 기록
    def log(self, level, text, code=None, action="retry", stage="INSPECT", source="ins", product_id=None):
        """화면·로그에 남긴다. code 를 주면 warn·error 는 관제에도 /cell/event 로 보낸다."""
        with self.lock:
            self.events.append((time.strftime("%H:%M:%S"), level, text))
            del self.events[:-200]
        if code and level in ("warn", "error") and hasattr(self, "link"):
            self.link.send_event({"type": "CELL_EVENT", "stamp": round(time.time(), 3), "cell": self.cfg["station_id"],
                                  "source": source, "stage": stage, "product_id": product_id, "level": level,
                                  "code": code, "msg": text, "action": action})

    def _results_csv(self):
        return os.path.join(self.save_dir, "results.csv")

    def _load_results(self, n=500):
        p = self._results_csv()
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8-sig") as fp:
            return list(csv.DictReader(fp))[-n:]

    def _count_today(self):
        d = time.strftime("%Y-%m-%d")
        c = {"PASS": 0, "FAIL": 0, "RETEST": 0}
        for r in self.results:
            if r["time"].startswith(d) and r["result"] in c:
                c[r["result"]] += 1
        return c

    # ---- 관제에 보이는 검사 상태 (/inspection/state)
    def set_ins(self, state, product_id="", progress=0, checks=None, detail=""):
        with self.lock:
            self.ins = {"state": state, "product_id": product_id or "", "progress": progress,
                        "checks": checks or [], "detail": detail}
            st = dict(self.ins)
        self.link.send_state(st)

    # ---- 시작 신호
    def trigger(self, source="manual", payload=None):
        """Space(manual), 자동(auto, 라벨 인식 후), 로봇암(arm). 검사 중이면 무시(중복 방지)."""
        if self.estop:
            if source == "manual" and self.estop_released:
                self.estop = self.estop_released = False
                self._auto_done, self._retests, self._present_since = False, 0, time.time()
                self.set_ins("IDLE", self.present or "")
                self.log("info", "estop cleared by operator -> ready", code="ESTOP", stage="IDLE", source="cell")
                return True
            self.log("warn", f"trigger ignored (emergency stop{'' if self.estop_released else ', not released'}) from {source}")
            return False
        if self._busy or not self.trig.empty():
            self.log("warn", f"trigger ignored (busy) from {source}")
            return False
        self.trig.put((source, payload or {}))
        return True

    def on_estop(self, stop):
        """관제의 /emergency_stop. true: 검사 중단·조명 끔·결과 안 보냄. false: 대기, 작업자가 Space 로 다시 시작."""
        if stop and not self.estop:
            self.estop, self.estop_released = True, False
            self.led.off()
            self.set_ins("ERROR", self.present or "", 0, [], "estop")
            self.log("error", "emergency stop: inspection stopped, no result sent", code="ESTOP", action="stop",
                     stage="IDLE", source="cell", product_id=self.present)
        elif not stop and self.estop and not self.estop_released:
            self.estop_released = True
            self.log("info", "emergency stop released -> press Space to restart")

    def _worker(self):
        while not self._stop:
            try:
                source, payload = self.trig.get(timeout=0.2)
            except queue.Empty:
                continue
            self._busy = True
            try:
                self._cycle(source, payload)
            finally:
                self._busy = False
                self.state, self.step = "ready", ""

    def _heartbeat(self):
        while not self._stop:
            try:
                self.link.pump()
                with self.lock:
                    st = dict(self.ins)
                self.link.send_state(st)
                self.link.send_status(self.status_msg())
            except Exception as e:             # noqa: BLE001
                self.log("error", f"heartbeat: {e}")
            time.sleep(self.cfg["status_period_s"])

    def _watch_id(self):
        """대기 중에 라벨(ArUco)을 계속 읽는다. 기판 ID 가 보이면 조명을 켜고, 사라지면 끈다.
        trigger_mode 가 id 면 라벨이 보인 뒤 auto_start_delay_s 기다렸다가 한 번 자동 검사한다(빼고 다시 넣으면 또 검사).
        아두이노는 명령이 10초 없으면 스스로 끄므로, 켜 두는 동안 led_keepalive_s 마다 다시 보낸다."""
        seen = miss = 0
        last_on = 0.0
        while not self._stop:
            time.sleep(1.0 / self.cfg.get("id_check_hz", 4))
            if not self.cfg.get("light_on_id", True) or self.cam.replay or self._busy:
                continue
            f = self.cam.preview()
            if f is None:
                continue
            try:
                g = cv2.cvtColor(cv2.resize(f, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
                r = di.read_id(g)
            except Exception as e:             # noqa: BLE001
                self.log("error", f"id watch: {e}")
                continue
            if r["id_ok"]:
                seen, miss = seen + 1, 0
            else:
                seen, miss = 0, miss + 1
            if self._busy:
                continue
            if self.present is None and seen >= self.cfg.get("id_on_frames", 2):
                self.present = pi.board_name(r["id"])
                self._present_since, self._auto_done, self._retests = time.time(), False, 0
                if not self.estop:
                    self.led.on()
                    last_on = time.time()
                    self.set_ins("IDLE", self.present)
                self.log("info", f"{self.present} in jig -> light on")
            elif self.present is not None:
                if miss >= self.cfg.get("id_off_frames", 6):
                    self.log("info", f"{self.present} removed -> light off")
                    self.present = None
                    self.led.off()
                    if not self.estop:
                        self.set_ins("IDLE")
                    continue
                if self.estop:
                    continue
                if time.time() - last_on > self.cfg.get("led_keepalive_s", 3.0):
                    self.led.on()
                    last_on = time.time()
                if (self.mode() == "id" and not self._auto_done
                        and time.time() - self._present_since >= self.cfg.get("auto_start_delay_s", 1.0)):
                    self._auto_done = True
                    self.trigger("auto", {"product_id": self.present})

    # ---- 검사 한 번
    def _stopped(self, rec):
        if self.estop:
            rec["reasons"] = "estop"
            return True
        return False

    def _cycle(self, source, payload):
        t0 = time.time()
        stamp = datetime.now()
        msg_id = f"{self.cfg['station_id']}-{stamp:%Y%m%d-%H%M%S}-{int(stamp.microsecond / 1000):03d}"
        rec = {"time": stamp.strftime("%Y-%m-%d %H:%M:%S"), "msg_id": msg_id, "board_id": "unknown",
               "result": "RETEST", "reasons": "", "chip_h_mm": "", "ecc": "", "cycle_ms": "", "trigger": source,
               "led": "", "gray": "", "jig_blue": "", "raw": "", "view": "", "anom": ""}
        res, img, view, anom = None, None, None, None
        pid = self.present or ""
        pend = ck.pending()
        self.state = "busy"
        try:
            self.step = "light on"
            self.set_ins("INSPECTING", pid, 10, pend)
            led_ok = self.led.on()
            rec["led"] = "on" if led_ok else "no_serial"
            if not led_ok and not self._led_warned:
                self.log("warn", f"LED serial not available ({self.led.error}) -> capture anyway", code="LIGHT_FAIL")
            self._led_warned = not led_ok
            if self.present is None:                     # 이미 켜져 있었으면 기다릴 필요 없음
                time.sleep(self.cfg["led_settle_s"])
            if self._stopped(rec):
                return
            self.step = "capture"
            img = self.cam.grab_after(time.time())
            if img is None:
                rec["reasons"] = "camera"
                return
            self.set_ins("INSPECTING", pid, 30, pend)
            self.step = "check board"
            ok, why, gray, blue = self._precheck(img)
            rec["gray"], rec["jig_blue"] = gray, blue
            if not ok:
                rec["reasons"] = why
                return
            if not self.bank_ok:
                rec["reasons"] = "no_bank"
                return
            if self._stopped(rec):
                return
            self.step = "inspect"
            self.set_ins("INSPECTING", pid, 60, pend)
            r = pi.check_raw(img, self.light, self.rois, bank_name=self.bank_name)
            if r is None:
                rec["reasons"] = "no_bank"
                return
            res, view, info = r
            anom = info.get("anom_view")
            rec["board_id"] = info.get("board", "unknown")
            rec["ecc"] = round(info["ecc"], 3) if info.get("ecc") not in ("", None) else ""
            if view is None:
                rec["reasons"] = info.get("reason", "inspect_fail")
                res = None
                return
            if self._stopped(rec):
                res = None
                return
            ng = pi.ng_list(res)
            for x in res:
                if x["item"] == "chip_height" and x["score"] is not None:
                    rec["chip_h_mm"] = round(float(x["score"]), 2)
            rec["result"] = "FAIL" if ng else "PASS"
            rec["reasons"] = " ".join(ng)
        except Exception as e:                 # noqa: BLE001
            rec["result"], rec["reasons"], res = "RETEST", f"error:{type(e).__name__}", None
            self.log("error", f"inspect error: {e}")
            traceback.print_exc()
        finally:
            self.step = "light off"
            if (self.present is None or self.estop) and not self.led.off() and rec["led"] == "on":
                self.log("error", "LED off failed")     # 기판이 아직 지그에 있으면 켜 둔다(꺼내면 ID 감시가 끈다)
            rec["cycle_ms"] = int((time.time() - t0) * 1000)
            self._finish(rec, res, img, view, anom, payload)

    def _precheck(self, img):
        """조명을 켠 사진으로: 지그 안에 기판이 있는지, 밝기가 정상인지."""
        if not self.has_jig:
            return True, "", "", ""
        r = di.jig_board(img, None)
        m = np.zeros(img.shape[:2], np.uint8)
        cv2.fillPoly(m, [r["quad"].astype(np.int32)], 255)
        gray = round(float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[m > 0].mean()), 1)
        blue = round(r["jig_blue"], 3)
        lo, hi = self.cfg["board_gray_range"]
        if not lo <= gray <= hi:
            return False, f"light_check(gray {gray})", gray, blue
        if r["pose_fail"] == "no_board":
            return False, "no_board", gray, blue
        return True, "", gray, blue

    @staticmethod
    def _write_img(path, img, params=None):
        """다 쓴 뒤 이름을 바꾼다: 사진 서버가 반쯤 쓴 파일을 내주지 않게(docs/이미지서버_설계.md 5-3절)."""
        ok, buf = cv2.imencode(os.path.splitext(path)[1], img, params or [])
        if not ok:
            raise IOError(f"encode failed: {path}")
        with open(path + ".tmp", "wb") as fp:
            fp.write(buf.tobytes())
        os.replace(path + ".tmp", path)

    def _save_later(self, path, img):
        def job():
            try:
                self._write_img(path, img)
            except Exception as e:             # noqa: BLE001
                self.log("error", f"save failed: {path}: {e}")
        self._saver.submit(job)

    def image_file(self, rec):
        """결과에 넣을 판정 그림 위치 = 사진 서버 기준 경로 "<날짜>/<파일>" (예: 20261221/153206_PCB-03_PASS_parts.jpg).
        관제는 http://<셀 IP>:8000/ 뒤에 이 값을 붙인다(control_web/app.py inspect_image_url). 사진 서버(photo_server)는
        station_data/ 를 뿌리로 /<날짜>/<파일> 만 내준다. image_base_url 이 있으면 그 앞에 붙여 전체 URL 로 보낸다.
        (12/21 전에는 "station_data/<날짜>/<파일>" 이라 사진 서버 주소와 맞지 않았다)"""
        if not rec["view"]:
            return ""
        rel = os.path.relpath(rec["view"], self.save_dir).replace("\\", "/")
        base = self.cfg.get("image_base_url", "")
        return base.rstrip("/") + "/" + rel if base else rel

    def _finish(self, rec, res, img, view, anom, payload):
        day = os.path.join(self.save_dir, rec["time"][:10].replace("-", ""))
        os.makedirs(day, exist_ok=True)
        base = os.path.join(day, f"{rec['time'][11:].replace(':', '')}_{rec['board_id']}_{rec['result']}")
        try:
            if view is not None:                         # 결과의 image_file 이라 먼저 쓴다 (약 5ms)
                rec["view"] = base + "_parts.jpg"
                # 관제가 Wi-Fi 로 받아 보는 사진이라 200KB 이하로(관제 문서). 1372px 그대로 품질 75 = 약 180KB (기본 95 는 약 430KB)
                self._write_img(rec["view"], view, [cv2.IMWRITE_JPEG_QUALITY, int(self.cfg.get("view_jpeg_quality", 75))])
            if img is not None:
                rec["raw"] = base + "_raw.png"
                self._save_later(rec["raw"], img)
            if anom is not None:
                rec["anom"] = base + "_anom.jpg"
                self._save_later(rec["anom"], anom)
            p = self._results_csv()
            new = not os.path.exists(p)
            with open(p, "a", newline="", encoding="utf-8-sig") as fp:
                w = csv.DictWriter(fp, fieldnames=RESULT_FIELDS)
                if new:
                    w.writeheader()
                w.writerow(rec)
        except Exception as e:                 # noqa: BLE001  저장 실패해도 결과는 보낸다
            self.log("error", f"save failed: {e}")
        with self.lock:
            self.results.append(rec)
            del self.results[:-500]
            if rec["time"][:10] != time.strftime("%Y-%m-%d"):
                self.today = self._count_today()
            self.today[rec["result"]] = self.today.get(rec["result"], 0) + 1
        pid = rec["board_id"] if rec["board_id"] != "unknown" else (self.present or "")
        if rec["reasons"] == "estop":                    # 비상 정지: 결과를 보내지 않는다. 해제 후 처음부터 다시
            self._done(rec, pid, payload, "none")
            self.log("warn", f"{pid or '-'} inspection aborted (emergency stop)")
            return
        if rec["result"] in ("PASS", "FAIL"):
            checks = ck.to_checks(res)
            self._retests = 0
            self.set_ins("DONE", pid, 100, checks)
            drop = self.link.send_result({
                "msg_id": rec["msg_id"], "stamp": time.time(), "product_id": pid, "verdict": rec["result"],
                "checks": checks, "duration_s": round(rec["cycle_ms"] / 1000, 2),
                "station_id": self.cfg["station_id"], "image_file": self.image_file(rec)})
            if drop:
                self.log("warn", f"outbox over {self.link.outbox_max()}: stopped resending {drop} old result(s)",
                         code="OUTBOX_FULL", action="skip", source="cell", stage="IDLE")
            lvl = "info" if rec["result"] == "PASS" else "warn"
            self.log(lvl, f"{pid} {rec['result']} {rec['reasons']} ({rec['cycle_ms']}ms)")
            # 결과를 관제에 먼저 보내고(배출을 기다리지 않게), 배출 장치가 기판을 밀어낸 뒤 로봇암에 알린다
            self._done(rec, pid, payload, self._eject(rec, pid))
            return
        # RETEST: 결과는 보내지 않고 상태·이벤트로 알린다. 기판은 밀어내지 않는다(그 자리에서 다시 검사하거나 작업자가 뺀다)
        self._done(rec, pid, payload, "none")
        why = rec["reasons"].split("(")[0].split(":")[0] or "error"
        self.set_ins("RETEST", pid, 100, [], why)
        level, code, text, action = RETEST_EVENT.get(why, ("warn", "RETEST", why, "retry"))
        self._retests += 1
        self.log(level, f"{pid or '-'} RETEST {rec['reasons']} ({rec['cycle_ms']}ms): {text}", code=code,
                 action=action, product_id=pid or None)
        limit = int(self.cfg.get("retest_limit", 2))
        if self._retests >= limit:
            self.log("error", f"{pid or '-'} RETEST {self._retests} times -> call operator (remove and re-insert)",
                     code="RETEST_LIMIT", action="wait_operator", product_id=pid or None)
        elif rec["trigger"] == "auto" and self.present is not None:
            self._auto_done, self._present_since = False, time.time()   # 같은 기판을 한 번 더 자동 검사

    # ---- 배출과 로봇암 신호
    def _eject(self, rec, pid):
        """PASS/FAIL 뒤 기판 배출. 반환 "none"(배출 장치 없음) / "ok" / "fail".
        eject_mode
          none : 배출 장치 없음(지금). 바로 로봇암에 알린다
          (예정) servo : 지그 뒤 서보가 기판을 밀어낸 뒤 알린다. 아두이노 명령·응답은 장치가 생기면 정한다
        배출이 실패하면 INS_DONE 을 보내지 않는다(로봇암이 걸린 기판을 집으러 오지 않게) -> 작업자 호출."""
        mode = self.cfg.get("eject_mode", "none")
        if mode == "none":
            return "none"
        self.log("error", f"{pid or '-'} eject_mode {mode!r} not implemented -> call operator", code="EJECT_FAIL",
                 action="wait_operator", product_id=pid or None)
        return "fail"

    def _done(self, rec, pid, payload, ejected):
        """로봇암에 '검사 끝, 가져가도 됨'(/inspection/done). 배출 실패면 보내지 않는다."""
        if ejected == "fail":
            return
        self.link.send_done({"type": "INS_DONE", "stamp": round(time.time(), 3), "station": self.cfg["station_id"],
                             "msg_id": rec["msg_id"], "product_id": pid, "result": rec["result"],
                             "reasons": rec["reasons"].split(), "ejected": ejected, "request": payload})

    # ---- 상태
    def status_msg(self):
        """/cell/status (CELL_STATUS). 로봇암·상단 카메라는 아직 없음(none)."""
        cam_ok, led_ok = self.cam.ok, self.led.info()["connected"]
        return {"type": "CELL_STATUS", "stamp": round(time.time(), 3), "cell": self.cfg["station_id"],
                "state": "estop" if self.estop else "run", "waiting": 0,
                "inspecting": (self.present or "(ID 미확인)") if self._busy else None,
                "board_in_jig": self.present, "result_ready": {"PASS": 0, "FAIL": 0},
                "retest": self.today.get("RETEST", 0), "today": dict(self.today),
                "outbox": self.link.info()["pending"],
                "devices": {"arm": "none", "ins_cam": "ok" if cam_ok else "lost", "light": "ok" if led_ok else "lost",
                            "topcam": "none", "bank": "ok" if self.bank_ok else "missing",
                            "jig": "ok" if self.has_jig else "missing"}}

    def snapshot(self):
        with self.lock:
            return {"state": self.state, "step": self.step, "cfg": self.cfg, "light": self.light,
                    "jig": self.has_jig, "bank": self.bank_ok, "present": self.present, "camera": self.cam.info(), "led": self.led.info(),
                    "link": self.link.info(), "today": dict(self.today), "results": list(self.results[-200:]),
                    "events": list(self.events[-50:]), "ins": dict(self.ins), "estop": self.estop}

    def led_test(self, on):
        ok = self.led.on() if on else self.led.off()
        self.log("info" if ok else "warn", f"LED test {'on' if on else 'off'}: {'ok' if ok else self.led.error}")

    def reload_bank(self):
        di.JIG.update(light=None)
        self.has_jig = di.use_jig(self.light)
        self.rois = pi.load_rois()
        self.bank_ok = pi.load_bank(self.bank_name, self.rois) is not None
        self.log("info", f"reload: jig {self.has_jig}, bank {self.bank_ok}")

    def close(self):
        self._stop = True
        try:
            self.led.off()
        except Exception:                      # noqa: BLE001
            pass
        self.cam.stop()
        self._saver.shutdown(wait=True)        # 뒤에서 쓰던 사진을 다 쓰고 끝낸다
        self.link.close()


def main():
    st = Station()
    print("검사대 시작 (화면 없음). Enter = 검사 시작, q Enter = 끝")
    try:
        while True:
            s = sys.stdin.readline().strip().lower()
            if s == "q":
                break
            st.trigger("manual")
            while st._busy or not st.trig.empty():
                time.sleep(0.1)
            r = st.snapshot()["results"][-1]
            print(f"  {r['time']}  {r['board_id']}  {r['result']}  {r['reasons']}  {r['cycle_ms']}ms")
    finally:
        st.close()


if __name__ == "__main__":
    main()
