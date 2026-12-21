"""검사 셀 시험 노드: 검사대·로봇암 없이 관제와 통신 시험 (CELL_PROTOCOL_v2.md, 관제_전달사항.md).

sim/data/ 의 결과(make_sim_data.py 가 실제 사진·검사 코드로 만든 것)를 실제 검사처럼 순서대로 보낸다.

  보냄  /inspection/state   (pcb_interfaces/InspectionState)  1 Hz + 단계가 바뀔 때
        /inspection/image   (pcb_interfaces/InspectionImage)  기판마다 1장, result 바로 앞
        /inspection/result  (pcb_interfaces/InspectionResult) PASS/FAIL, ACK 없으면 5초마다 재전송
        /cell/status        (std_msgs/String JSON)  1초마다
        /cell/event         (std_msgs/String JSON)  warn·error
        /cell/unload_done, /cell/load_done (JSON)   /fms/unload_req, /fms/load_req 를 받으면 3초 뒤
  받음  /inspection/ack     (std_msgs/String, data = msg_id)
        /emergency_stop     (std_msgs/Bool, reliable + transient_local)
        /fms/unload_req, /fms/load_req (JSON)

  python sim/cell_sim.py [--interval 8] [--once] [--station INS-SIM]
                         [--resend 5 (0=재전송 끔)] [--outbox-max 200] [--cases 0,2]
  예) 결과 1건만:  python sim/cell_sim.py --cases 0 --once --resend 0

터미널 키: Enter = 비상 정지 해제 후 다시 시작 / p = 일시 정지·계속 / q = 종료
"""
import argparse
import glob
import json
import os
import select
import sys
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Bool, String

from pcb_interfaces.msg import CheckItem, InspectionImage, InspectionResult, InspectionState

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")
ACK_TIMEOUT = 5.0
RETEST_LIMIT = 2
STAGES = [(10, "조명"), (30, "촬영"), (60, "정렬")]


def now_s():
    return time.time()


class CellSim(Node):
    def __init__(self, a):
        super().__init__("cell_sim")
        self.a = a
        self.cases = [json.load(open(p, encoding="utf-8")) | {"_jpg": p[:-5] + ".jpg"}
                      for p in sorted(glob.glob(os.path.join(DATA, "*.json")))]
        if not self.cases:
            raise SystemExit("sim/data 가 비어 있음: python sim/make_sim_data.py 먼저")
        rel = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.p_state = self.create_publisher(InspectionState, "/inspection/state", 10)
        self.p_image = self.create_publisher(InspectionImage, "/inspection/image", 10)
        self.p_result = self.create_publisher(InspectionResult, "/inspection/result", rel)
        self.p_status = self.create_publisher(String, "/cell/status", 10)
        self.p_event = self.create_publisher(String, "/cell/event", rel)
        self.p_unload = self.create_publisher(String, "/cell/unload_done", rel)
        self.p_load = self.create_publisher(String, "/cell/load_done", rel)
        self.create_subscription(String, "/inspection/ack", self.on_ack, rel)
        self.create_subscription(Bool, "/emergency_stop", self.on_estop, latched)
        self.create_subscription(String, "/fms/unload_req", self.on_unload, rel)
        self.create_subscription(String, "/fms/load_req", self.on_load, rel)

        self.lock = threading.Lock()
        self.outbox = {}            # msg_id -> [msg, 마지막 보낸 시각, 보낸 횟수]
        self.verdicts = {}          # product_id -> PASS/FAIL (적재 칸)
        self.today = {"PASS": 0, "FAIL": 0, "RETEST": 0}
        self.estop = False
        self.paused = False
        self.state = self.make_state("IDLE", "", 0, [], "")
        self.inspecting = ""
        self.create_timer(1.0, self.tick)
        if a.cases:
            idx = [int(x) for x in a.cases.split(",")]
            self.cases = [self.cases[i] for i in idx]
        self.load_outbox()
        self.log(f"시험 결과 {len(self.cases)}건, {a.interval}초 간격, station {a.station}, "
                 f"재전송 {str(a.resend) + '초' if a.resend > 0 else '끔'}, outbox 최대 {a.outbox_max}, "
                 f"ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID', '0(미설정)')}")

    # ------------------------------------------------------------ 공통
    def log(self, s):
        print(time.strftime("%H:%M:%S"), s, flush=True)

    def stamp(self, msg):
        t = now_s()
        msg.header.stamp.sec = int(t)
        msg.header.stamp.nanosec = int((t % 1) * 1e9)
        return msg

    def make_state(self, state, pid, prog, checks, detail):
        m = InspectionState(product_id=pid, state=state, progress=prog, checks=checks, detail=detail)
        return m

    def set_state(self, state, pid="", prog=0, checks=None, detail=""):
        with self.lock:
            self.state = self.make_state(state, pid, prog, checks or [], detail)
            self.p_state.publish(self.stamp(self.state))

    def send_json(self, pub, d):
        d.setdefault("stamp", round(now_s(), 3))
        pub.publish(String(data=json.dumps(d, ensure_ascii=False)))

    def event(self, level, code, msg, action, pid=None, source="ins", stage="INSPECT"):
        self.send_json(self.p_event, {"type": "CELL_EVENT", "cell": self.a.station, "source": source,
                                      "stage": stage, "product_id": pid, "level": level, "code": code,
                                      "msg": msg, "action": action})
        self.log(f"[event] {level} {code} {msg}")

    # ------------------------------------------------------------ 주기
    def tick(self):
        with self.lock:
            self.p_state.publish(self.stamp(self.state))
            due = [] if self.a.resend <= 0 else \
            [(k, v) for k, v in self.outbox.items() if now_s() - v[1] >= self.a.resend]
        for k, v in due:
            self.p_result.publish(self.stamp(v[0]))
            v[1], v[2] = now_s(), v[2] + 1
            self.log(f"[재전송] {k} ({v[2]}번째, ACK 없음)")
        self.send_json(self.p_status, {
            "type": "CELL_STATUS", "cell": self.a.station,
            "state": "estop" if self.estop else "pause" if self.paused else "run",
            "waiting": 0, "inspecting": self.inspecting or None,
            "result_ready": {v: sum(1 for x in self.verdicts.values() if x == v) for v in ("PASS", "FAIL")},
            "retest": self.today["RETEST"], "outbox": len(self.outbox),
            "devices": {"arm": "sim", "ins_cam": "sim", "light": "sim", "topcam": "sim", "bank": "ok", "jig": "ok"}})

    # ------------------------------------------------------------ 받기
    def on_ack(self, m):
        mid = m.data.strip()
        if mid.startswith("{"):                 # {"msg_id": ...} 로 보내도 받아 줌
            try:
                mid = json.loads(mid).get("msg_id", "")
            except ValueError:
                pass
        with self.lock:
            hit = self.outbox.pop(mid, None)
        self.log(f"[ACK] {mid} {'-> outbox 에서 지움' if hit else '(이미 지웠거나 모르는 msg_id)'}")
        self.save_outbox()

    def on_estop(self, m):
        if m.data and not self.estop:
            self.estop = True
            self.event("error", "ESTOP", "웹 비상 정지 수신: 검사 중단, 결과 발행 안 함", "stop", source="cell", stage="IDLE")
            self.set_state("ERROR", detail="estop")
        elif not m.data and self.estop:
            self.log("[비상 정지 해제 수신] 대기 중. 터미널에서 Enter 를 눌러야 다시 시작")

    def on_unload(self, m):
        try:
            req = json.loads(m.data)
        except ValueError:
            return self.log(f"[unload_req] JSON 아님: {m.data!r}")
        n = int(req.get("count", 0))
        self.log(f"[unload_req] {req}")

        def done():
            ids = [c["product_id"] for c in self.cases if c.get("product_id")][:n]
            self.send_json(self.p_unload, {"type": "UNLOAD_DONE", "msg_id": self.new_id("CELL"), "req": req.get("msg_id"),
                                           "count": n, "ids": ids, "arm_clear": True})
            self.log(f"[unload_done] {n}개 {ids}")
        threading.Timer(3.0, done).start()

    def on_load(self, m):
        try:
            req = json.loads(m.data)
        except ValueError:
            return self.log(f"[load_req] JSON 아님: {m.data!r}")
        self.log(f"[load_req] {req}")

        def done():
            loaded = [{"id": i, "bay": self.verdicts.get(i, "PASS")} for i in req.get("ids", [])]
            for i in req.get("ids", []):
                self.verdicts.pop(i, None)
            self.send_json(self.p_load, {"type": "LOAD_DONE", "msg_id": self.new_id("CELL"), "req": req.get("msg_id"),
                                         "loaded": loaded, "arm_clear": True})
            self.log(f"[load_done] {loaded}")
        threading.Timer(3.0, done).start()

    # ------------------------------------------------------------ outbox
    def new_id(self, prefix=None):
        t = now_s()
        return f"{prefix or self.a.station}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(t))}-{int(t % 1 * 1000):03d}"

    def save_outbox(self):
        with self.lock:
            rows = [{"msg_id": k, "product_id": v[0].product_id, "verdict": v[0].verdict} for k, v in self.outbox.items()]
        with open(OUTBOX, "w", encoding="utf-8") as fp:
            for r in rows:
                fp.write(json.dumps(r, ensure_ascii=False) + "\n")

    def load_outbox(self):
        if os.path.exists(OUTBOX) and os.path.getsize(OUTBOX):
            self.log(f"[참고] 지난 실행에서 ACK 못 받은 결과 {sum(1 for _ in open(OUTBOX))}건이 {OUTBOX} 에 있음 "
                     "(시험 노드라 다시 보내지는 않음)")

    # ------------------------------------------------------------ 검사 흉내
    def wait(self, s):
        end = now_s() + s
        while now_s() < end:
            if self.estop:
                return False
            time.sleep(0.05)
        return True

    def inspect(self, c, retest_count):
        pending = [CheckItem(name=x["name"], key=x["key"], result="PENDING") for x in c.get("checks", [])]
        pid = c.get("product_id", "")
        self.inspecting = pid or "(ID 미확인)"
        for prog, _ in STAGES:
            self.set_state("INSPECTING", pid, prog, pending)
            if not self.wait(c.get("duration_s", 2.6) / 4):
                return None
        if c["kind"] == "retest":
            self.today["RETEST"] += 1
            self.set_state("RETEST", "", 100, [], c["detail"])
            self.event("warn", "NO_ID", "라벨 못 읽어 다시 검사", "retry")
            if retest_count + 1 >= RETEST_LIMIT:
                self.event("error", "RETEST_LIMIT", f"같은 기판 RETEST {RETEST_LIMIT}회", "wait_operator")
            self.log(f"RETEST ({c['detail']}) - result 는 안 보냄")
            return "RETEST"
        checks = [CheckItem(name=x["name"], key=x["key"], result=x["result"],
                            score=float(x["score"]), threshold=float(x["threshold"])) for x in c["checks"]]
        mid = self.new_id()
        jpg = open(c["_jpg"], "rb").read()
        img = InspectionImage(product_id=pid, msg_id=mid,
                              image=CompressedImage(format="jpeg", data=jpg))
        img.image.header = self.stamp(img).header
        self.p_image.publish(img)
        time.sleep(0.3)                         # 토픽이 달라 도착 순서가 보장되지 않음: 사진이 먼저 닿게 잠깐 쉼
        res = InspectionResult(product_id=pid, verdict=c["verdict"], checks=checks, duration_s=float(c["duration_s"]),
                               msg_id=mid, station_id=self.a.station, image_file=c.get("src", ""))
        self.stamp(res)
        with self.lock:
            self.outbox[mid] = [res, now_s(), 1]
            drop = list(self.outbox)[:-self.a.outbox_max] if len(self.outbox) > self.a.outbox_max else []
            for k in drop:                      # 오래된 것부터 버림 (실제 셀은 CSV·사진이 남아 다시 보낼 수 있음)
                self.outbox.pop(k)
        if drop:
            self.event("warn", "OUTBOX_FULL", f"ACK 없는 결과 {self.a.outbox_max}건 초과, 오래된 {len(drop)}건 재전송 중단",
                       "check_fms", pid=pid)
        self.p_result.publish(res)
        self.save_outbox()
        self.set_state("DONE", pid, 100, checks)
        self.today[c["verdict"]] += 1
        self.verdicts[pid] = c["verdict"]
        ng = [x.key for x in checks if x.result == "NG"]
        self.log(f"{pid} {c['verdict']} NG={ng} msg_id={mid} (사진 {len(jpg) // 1024}KB)")
        return c["verdict"]

    def run(self):
        i, retest = 0, 0
        time.sleep(1.0)                         # 구독자 연결 대기
        while rclpy.ok():
            if self.estop or self.paused:
                time.sleep(0.2)
                continue
            c = self.cases[i]
            r = self.inspect(c, retest)
            if r is None:                       # 비상 정지로 중단: 같은 건을 처음부터 다시
                self.log("검사 중단 (비상 정지). 해제 후 같은 기판부터 다시")
                continue
            retest = retest + 1 if r == "RETEST" else 0
            self.inspecting = ""
            i += 1
            if i >= len(self.cases):
                if self.a.once:
                    self.log("시험 결과 모두 보냄. ACK 대기 중(Ctrl-C 로 종료)")
                    while rclpy.ok():
                        time.sleep(1)
                    return
                i = 0
            if not self.wait(self.a.interval):
                continue
            self.set_state("IDLE")

    def keys(self):
        while rclpy.ok():
            if not select.select([sys.stdin], [], [], 0.5)[0]:
                continue
            k = sys.stdin.readline().strip().lower()
            if k == "q":
                rclpy.shutdown()
            elif k == "p":
                self.paused = not self.paused
                self.log("일시 정지" if self.paused else "계속")
            elif k == "" and self.estop:
                self.estop = False
                self.set_state("IDLE")
                self.event("info", "ESTOP", "비상 정지 해제 후 작업자가 다시 시작", "retry", source="cell", stage="IDLE")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=8.0, help="기판 사이 대기(초)")
    ap.add_argument("--once", action="store_true", help="한 바퀴만 보내고 ACK 대기")
    ap.add_argument("--station", default="INS-SIM", help="station_id (시험 데이터는 INS-SIM)")
    ap.add_argument("--resend", type=float, default=ACK_TIMEOUT, help="ACK 없을 때 재전송 간격(초), 0=끔")
    ap.add_argument("--outbox-max", type=int, default=200, help="ACK 기다리는 결과 최대 건수")
    ap.add_argument("--cases", default="", help="보낼 시험 결과 번호(쉼표), 예: 0,2,4 (sim/data/000.json=0)")
    a = ap.parse_args()
    rclpy.init()
    node = CellSim(a)
    def spin():
        try:
            rclpy.spin(node)
        except Exception:                       # 종료(Ctrl-C·SIGTERM) 때 나는 예외는 무시
            pass
    threading.Thread(target=spin, daemon=True).start()
    if sys.stdin.isatty():
        threading.Thread(target=node.keys, daemon=True).start()
    try:
        node.run()
    except KeyboardInterrupt:
        pass
    except Exception:
        if rclpy.ok():                          # 종료 중 publish 실패만 무시
            raise
    finally:
        node.save_outbox()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
