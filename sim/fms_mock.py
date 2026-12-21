"""관제 쪽 흉내 (셀 PC 에서 혼자 시험하거나, 관제 담당이 참고용으로 볼 것).

/inspection/result 를 받아 msg_id 로 한 번만 '저장'(메모리)하고 /inspection/ack 를 보낸다.
키로 하역·적재 요청과 비상 정지를 보낼 수 있다.

  python sim/fms_mock.py [--no-ack] [--ack-delay 0]

  u = /fms/unload_req {count: 3}     l = /fms/load_req (지금까지 PASS 받은 ID)
  e = /emergency_stop true           r = /emergency_stop false        q = 종료
"""
import argparse
import json
import select
import sys
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String

from pcb_interfaces.msg import InspectionImage, InspectionResult, InspectionState


class FmsMock(Node):
    def __init__(self, a):
        super().__init__("fms_mock")
        self.a = a
        rel = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.db = {}                       # msg_id -> (product_id, verdict)  '저장'
        self.dup = 0
        self.last_state = None
        self.p_ack = self.create_publisher(String, "/inspection/ack", rel)
        self.p_unload = self.create_publisher(String, "/fms/unload_req", rel)
        self.p_load = self.create_publisher(String, "/fms/load_req", rel)
        self.p_estop = self.create_publisher(Bool, "/emergency_stop", latched)
        self.create_subscription(InspectionResult, "/inspection/result", self.on_result, rel)
        self.create_subscription(InspectionImage, "/inspection/image", self.on_image, 10)
        self.create_subscription(InspectionState, "/inspection/state", self.on_state, 10)
        for t in ("/cell/status", "/cell/event", "/cell/unload_done", "/cell/load_done"):
            self.create_subscription(String, t, lambda m, t=t: self.on_json(t, m), rel if t != "/cell/status" else 10)
        self.status_n = 0

    def log(self, s):
        print(time.strftime("%H:%M:%S"), s, flush=True)

    def on_result(self, m):
        new = m.msg_id not in self.db
        if new:
            self.db[m.msg_id] = (m.product_id, m.verdict)
        else:
            self.dup += 1
        ng = [c.key for c in m.checks if c.result == "NG"]
        self.log(f"[result] {m.product_id} {m.verdict} NG={ng} {m.duration_s:.2f}s msg_id={m.msg_id} "
                 f"{'저장' if new else '중복(저장 안 함)'}  DB {len(self.db)}건, 중복 {self.dup}")
        if not self.a.no_ack:
            threading.Timer(self.a.ack_delay, lambda: self.p_ack.publish(String(data=m.msg_id))).start()

    def on_image(self, m):
        self.log(f"[image]  {m.product_id} {len(m.image.data) // 1024}KB {m.image.format} msg_id={m.msg_id}")

    def on_state(self, m):
        key = (m.state, m.product_id, m.progress)
        if key != self.last_state:
            self.last_state = key
            self.log(f"[state]  {m.state:10s} {m.product_id or '-':7s} {m.progress:3d}%  {m.detail}")

    def on_json(self, t, m):
        if t == "/cell/status":
            self.status_n += 1
            if self.status_n % 10:
                return
        self.log(f"[{t}] {m.data}")

    def keys(self):
        while rclpy.ok():
            if not select.select([sys.stdin], [], [], 0.5)[0]:
                continue
            k = sys.stdin.readline().strip().lower()
            mid = f"FMS-{time.strftime('%Y%m%d-%H%M%S')}"
            if k == "u":
                self.p_unload.publish(String(data=json.dumps({"type": "UNLOAD_REQ", "msg_id": mid, "stamp": time.time(),
                                                              "tb": "TB-1", "count": 3})))
                self.log("[보냄] UNLOAD_REQ count 3")
            elif k == "l":
                ids = sorted({p for p, v in self.db.values() if v == "PASS"})[:3]
                self.p_load.publish(String(data=json.dumps({"type": "LOAD_REQ", "msg_id": mid, "stamp": time.time(),
                                                            "ids": ids, "dest": "ship"})))
                self.log(f"[보냄] LOAD_REQ {ids}")
            elif k in ("e", "r"):
                self.p_estop.publish(Bool(data=k == "e"))
                self.log(f"[보냄] emergency_stop {k == 'e'}")
            elif k == "q":
                rclpy.shutdown()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ack", action="store_true", help="ACK 를 안 보냄 (셀 재전송 시험)")
    ap.add_argument("--ack-delay", type=float, default=0.0)
    a = ap.parse_args()
    rclpy.init()
    n = FmsMock(a)
    threading.Thread(target=n.keys, daemon=True).start()
    try:
        rclpy.spin(n)
    except (KeyboardInterrupt, Exception):
        pass


if __name__ == "__main__":
    main()
