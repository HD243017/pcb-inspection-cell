"""검사대 -> 관제 통신 (docs/CELL_PROTOCOL_v2.md).

관제 PC(Windows, ROS2 없음)는 셀 PC 의 rosbridge(9090)에 웹소켓으로 붙어 아래 토픽을 받는다.
rosbridge 가 ROS2 메시지를 JSON 으로 바꿔 주므로 관제 쪽에서는 JSON 으로 보인다.

  셀이 보냄
    /inspection/state   pcb_interfaces/InspectionState   1 Hz + 단계가 바뀔 때 (IDLE/INSPECTING/DONE/RETEST/ERROR)
    /inspection/result  pcb_interfaces/InspectionResult  PASS/FAIL 판정 1건. ACK 가 올 때까지 다시 보냄
    /cell/status        std_msgs/String (JSON CELL_STATUS) 1초마다
    /cell/event         std_msgs/String (JSON CELL_EVENT)  warn·error
    /inspection/done    std_msgs/String (JSON)            셀 안(로봇암용): 검사 끝, PASS/FAIL/RETEST
  셀이 받음
    /inspection/ack     std_msgs/String  data = msg_id (또는 {"msg_id": ...})  관제가 DB 에 저장했음
    /emergency_stop     std_msgs/Bool    reliable + transient_local
    /inspection/trigger std_msgs/String  셀 안(로봇암): 놓고 빠졌음 = 검사 시작

결과 전달 보장 (5절)
  - 결과는 먼저 outbox.jsonl 에 쓰고 보낸다. ACK 를 받으면 지운다.
  - ack_timeout_s 마다 다시 보낸다(0 이면 다시 보내지 않음). 받는 쪽은 msg_id 로 한 번만 저장한다.
  - outbox 는 outbox_max 건까지. 넘치면 오래된 것부터 재전송을 멈춘다(셀 results.csv·사진에는 남는다).
  - 프로그램을 다시 켜도 outbox 에 남은 것은 이어서 보낸다.

종류
  OfflineLink : 아무 데도 안 보냄(결과는 outbox 에 쌓임). ROS2 가 없거나 시험할 때.
  Ros2Link    : rclpy + pcb_interfaces (cell_link/ros2_ws 빌드 후 source 필요). 실패하면 OfflineLink 로 계속.
"""
import json
import os
import threading
import time
from collections import OrderedDict

T_STATE, T_RESULT, T_ACK = "/inspection/state", "/inspection/result", "/inspection/ack"
T_STATUS, T_EVENT, T_ESTOP = "/cell/status", "/cell/event", "/emergency_stop"
T_DONE, T_TRIGGER = "/inspection/done", "/inspection/trigger"


def parse_ack(data):
    """ACK 문자열 -> msg_id. 그냥 msg_id 이거나 {"msg_id": ...} JSON 둘 다 받는다."""
    s = (data or "").strip()
    if s.startswith("{"):
        try:
            return str(json.loads(s).get("msg_id", "")).strip()
        except ValueError:
            return ""
    return s


class BaseLink:
    name = "base"

    def __init__(self, cfg, outbox_path, on_trigger=None, on_estop=None):
        self.cfg = cfg
        self.on_trigger = on_trigger or (lambda src, payload: None)
        self.on_estop = on_estop or (lambda stop: None)
        self.outbox_path = outbox_path
        self.lock = threading.Lock()
        self.pending = OrderedDict()           # msg_id -> {"msg": 결과 dict, "last": 보낸 시각, "tries": n, "round": n} (오래된 것부터)
        self.inflight = None                   # 지금 ACK 를 기다리는 msg_id (한 번에 한 건, 관제 제안 12/21)
        self.sent_ok = 0
        self.dropped = 0
        self.last_error = ""
        self._last_state = None
        self._load_outbox()

    # ---- 터미널 기록 (임시 확인용, 설정 "print_link": false 로 끔)
    def tlog(self, text):
        if self.cfg.get("print_link", True):
            print(time.strftime("%H:%M:%S"), "[link]", text, flush=True)

    def _print_result(self, msg):
        ng = [c["key"] for c in msg.get("checks", []) if c.get("result") == "NG"]
        self.tlog(f"결과 보냄  {msg['product_id']}  {msg['verdict']}  msg_id={msg['msg_id']}  "
                  f"{msg.get('duration_s', 0):.1f}s  image={msg.get('image_file') or '-'}")
        if self.cfg.get("print_link", True):
            for c in msg.get("checks", []):
                mark = "  <-- NG" if c.get("result") == "NG" else ""
                print(f"           {c['key']:<16} {c['result']:<7} {float(c['score']):.2f} / {float(c['threshold']):.2f}{mark}",
                      flush=True)
        if ng:
            self.tlog(f"NG 항목: {', '.join(ng)}")

    # ---- 설정
    def resend_s(self):
        return float(self.cfg.get("ack_timeout_s", 5.0))

    def outbox_max(self):
        return int(self.cfg.get("outbox_max", 2000))

    def max_tries(self):
        """같은 결과를 이만큼 보내도 ACK 가 없으면 맨 뒤로 미룬다(지우지 않음). 한 건 때문에 뒤가 막히지 않게"""
        return int(self.cfg.get("resend_rounds", 3))

    # ---- 저장 후 전송 (store-and-forward)
    def _load_outbox(self):
        if not os.path.exists(self.outbox_path):
            return
        with open(self.outbox_path, encoding="utf-8") as fp:
            for line in fp:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if isinstance(m, dict) and m.get("msg_id") and m.get("verdict") in ("PASS", "FAIL"):
                    self.pending[m["msg_id"]] = {"msg": m, "last": 0.0, "tries": 0, "round": 0}

    def _save_outbox(self):
        tmp = self.outbox_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            for p in self.pending.values():
                fp.write(json.dumps(p["msg"], ensure_ascii=False) + "\n")
        os.replace(tmp, self.outbox_path)

    def send_result(self, msg):
        """PASS/FAIL 결과 1건. 반환: 한도를 넘어 재전송을 멈춘 옛 결과 수."""
        with self.lock:
            self.pending[msg["msg_id"]] = {"msg": msg, "last": 0.0, "tries": 0, "round": 0}
            drop = 0
            while len(self.pending) > self.outbox_max():
                k, _ = self.pending.popitem(last=False)
                if k == self.inflight:
                    self.inflight = None
                drop += 1
            self.dropped += drop
            self._save_outbox()
        self._print_result(msg)
        if drop:
            self.tlog(f"outbox 가득 참: 오래된 결과 {drop}건 재전송 멈춤")
        if not self.connected():
            self.tlog(f"연결 없음 -> outbox 에 보관 (ACK 대기 {len(self.pending)}건)")
        elif not self.has_reader():
            self.tlog(f"받는 쪽(관제) 없음 -> outbox 에 보관, 붙으면 한 건씩 보냄 (ACK 대기 {len(self.pending)}건)")
        self.pump()
        return drop

    def ack(self, msg_id):
        """ACK = 관제가 DB 에 저장했음. 지금 보내는 건이 아니어도(늦게 온 ACK) outbox 에 있으면 지운다.
        지금 보내던 건이면 기다리지 않고 바로 다음 건을 보낸다."""
        with self.lock:
            hit = self.pending.pop(msg_id, None) is not None
            if hit:
                self.sent_ok += 1
                self._save_outbox()
            if msg_id == self.inflight:
                self.inflight = None
            left = len(self.pending)
        self.tlog(f"ACK 받음  {msg_id}  (DB 저장 확인, ACK 대기 {left}건)" if hit
                  else f"ACK 받음  {msg_id}  (이미 처리했거나 모르는 msg_id, 무시)")
        if hit:
            self.pump()
        return hit

    def pump(self):
        """outbox 를 한 건씩 보낸다 (관제 제안 12/21, control_web/docs/검사대_결과전송_제안_20261221.md).
        ① 오래된 것부터 한 건 ② ACK 가 오면 바로 다음 건 ③ resend_s 안에 ACK 가 없으면 같은 건을 다시
        ④ max_tries 번 보내도 없으면 맨 뒤로 미루고 다음 건(지우지 않음) ⑤ 늦게 온 ACK 도 받는다(ack()).
        resend_s 가 0 이면(시험용) 다시 보내지 않고 새 결과를 한 번씩만 보낸다. heartbeat 가 1초마다 부른다."""
        if not self.connected() or not self.has_reader():
            return
        now, rs = time.time(), self.resend_s()
        with self.lock:
            if rs <= 0:
                due = [p for p in self.pending.values() if p["tries"] == 0]
            else:
                due = []
                if self.inflight is not None and self.inflight not in self.pending:
                    self.inflight = None               # 한도를 넘어 빠진 건
                p = self.pending.get(self.inflight) if self.inflight else None
                if p is not None and now - p["last"] >= rs:
                    if p["round"] >= self.max_tries():
                        self.pending.move_to_end(self.inflight)
                        p["round"] = 0
                        self.tlog(f"ACK 없음 {self.max_tries()}번 -> 맨 뒤로 미룸  {self.inflight}  (지우지 않음)")
                        self.inflight, p = None, None
                    else:
                        due = [p]
                if self.inflight is None and self.pending:
                    self.inflight = next(iter(self.pending))
                    p = self.pending[self.inflight]
                    due = [p]
        for p in due:
            if self._publish_result(p["msg"]):
                p["last"], p["tries"], p["round"] = now, p["tries"] + 1, p.get("round", 0) + 1
                if p["tries"] > 1:
                    self.tlog(f"재전송 {p['tries'] - 1}회  {p['msg']['msg_id']}  (ACK 없음, {rs:.0f}초마다)")
            else:
                p["last"] = now                    # 실패해도 resend_s 뒤에 다시
                self.tlog(f"보내기 실패  {p['msg']['msg_id']}  {self.last_error}")

    # ---- 다시 보내지 않는 것 (다음 것이 덮는다)
    def send_state(self, st):
        key = (st.get("state"), st.get("product_id"), st.get("progress"), st.get("detail"))
        if key != self._last_state:                 # 1초마다 같은 상태는 찍지 않는다
            self._last_state = key
            self.tlog(f"상태  {st.get('state')}  {st.get('product_id') or '-'}  {st.get('progress', 0)}%"
                      + (f"  detail={st['detail']}" if st.get("detail") else ""))
        if self.connected():
            self._publish_state(st)

    def send_status(self, d):
        if self.connected():
            self._publish_json(T_STATUS, d)

    def send_event(self, d):
        self.tlog(f"이벤트  {d.get('level', '')}  {d.get('code', '')}  {d.get('msg', '')}")
        if self.connected():
            self._publish_json(T_EVENT, d)

    def send_done(self, d):
        if self.connected():
            self._publish_json(T_DONE, d)

    # ---- 종류별 구현
    def connected(self):
        return False

    def has_reader(self):
        return True

    def _publish_result(self, msg):
        return False

    def _publish_state(self, st):
        return False

    def _publish_json(self, topic, d):
        return False

    def close(self):
        pass

    def info(self):
        with self.lock:
            return {"link": self.name, "connected": self.connected(), "pending": len(self.pending), "inflight": self.inflight,
                    "acked": self.sent_ok, "dropped": self.dropped, "error": self.last_error,
                    "resend_s": self.resend_s()}


class OfflineLink(BaseLink):
    name = "offline"


class Ros2Link(BaseLink):
    """ROS2 Humble + pcb_interfaces. 만들 때 실패하면 make_link 가 OfflineLink 로 바꾼다(검사대는 멈추지 않는다)."""
    name = "ros2"

    def __init__(self, cfg, outbox_path, on_trigger=None, on_estop=None):
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        from std_msgs.msg import Bool, String
        try:
            from pcb_interfaces.msg import CheckItem, InspectionResult, InspectionState
        except ImportError as e:
            raise RuntimeError("pcb_interfaces 없음: cell_link/ros2_ws 를 빌드하고 install/setup.bash 를 source 할 것") from e
        super().__init__(cfg, outbox_path, on_trigger, on_estop)
        self._String, self._CheckItem = String, CheckItem
        self._Result, self._State = InspectionResult, InspectionState
        if not rclpy.ok():
            rclpy.init()
        self._rclpy = rclpy
        self.node = Node("inspection_station_" + cfg["station_id"].replace("-", "_").lower())
        rel = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.p_state = self.node.create_publisher(InspectionState, T_STATE, 10)
        self.p_result = self.node.create_publisher(InspectionResult, T_RESULT, rel)
        self.p_json = {t: self.node.create_publisher(String, t, rel) for t in (T_STATUS, T_EVENT, T_DONE)}
        self.node.create_subscription(String, T_ACK, self._on_ack, rel)
        self.node.create_subscription(Bool, T_ESTOP, self._on_estop_msg, latched)
        self.node.create_subscription(String, T_TRIGGER, self._on_trigger, rel)
        self._running = True
        self._t = threading.Thread(target=self._spin, daemon=True)
        self._t.start()

    def _spin(self):
        while self._running and self._rclpy.ok():
            try:
                self._rclpy.spin_once(self.node, timeout_sec=0.1)
            except Exception as e:                  # noqa: BLE001  통신 오류로 검사대가 멈추면 안 된다
                self.last_error = str(e)
                time.sleep(0.5)

    def _on_ack(self, m):
        mid = parse_ack(m.data)
        if not mid:
            self.last_error = f"bad ack: {m.data[:60]!r}"
        elif not self.ack(mid):
            pass                                    # 이미 지웠거나(재전송에 대한 두 번째 ACK) 모르는 msg_id

    def _on_estop_msg(self, m):
        self.tlog(f"비상 정지 받음  {bool(m.data)}")
        self.on_estop(bool(m.data))

    def _on_trigger(self, m):
        try:
            p = json.loads(m.data) if m.data else {}
        except ValueError:
            p = {}
        self.on_trigger(p.get("source", "arm"), p)

    def connected(self):
        return self._running and self._rclpy.ok()

    def has_reader(self):
        """결과 토픽을 받는 쪽(관제 서버가 붙은 rosbridge 등)이 있는가. 없으면 보내 봐야 허공이라 시도 횟수를 쓰지 않는다
        (12/21 시험: 관제가 꺼진 동안 첫 건이 3번 '보내져' 맨 뒤로 밀렸다)"""
        try:
            return self.p_result.get_subscription_count() > 0
        except Exception:                      # noqa: BLE001
            return True

    # ---- dict -> 메시지
    def _stamp(self, msg, t):
        msg.header.stamp.sec = int(t)
        msg.header.stamp.nanosec = int((t % 1) * 1e9)

    def _checks(self, items):
        return [self._CheckItem(name=c["name"], result=c["result"], key=c["key"],
                                score=float(c["score"]), threshold=float(c["threshold"])) for c in items]

    def _publish_result(self, d):
        try:
            m = self._Result(product_id=d["product_id"], verdict=d["verdict"], checks=self._checks(d["checks"]),
                             duration_s=float(d["duration_s"]), msg_id=d["msg_id"], station_id=d["station_id"],
                             image_file=d.get("image_file", ""))
            self._stamp(m, d["stamp"])
            self.p_result.publish(m)
            return True
        except Exception as e:                      # noqa: BLE001
            self.last_error = f"result: {e}"
            return False

    def _publish_state(self, st):
        try:
            m = self._State(product_id=st.get("product_id", ""), state=st["state"], progress=int(st.get("progress", 0)),
                            checks=self._checks(st.get("checks", [])), detail=st.get("detail", ""))
            self._stamp(m, time.time())
            self.p_state.publish(m)
            return True
        except Exception as e:                      # noqa: BLE001
            self.last_error = f"state: {e}"
            return False

    def _publish_json(self, topic, d):
        try:
            self.p_json[topic].publish(self._String(data=json.dumps(d, ensure_ascii=False)))
            return True
        except Exception as e:                      # noqa: BLE001
            self.last_error = f"{topic}: {e}"
            return False

    def close(self):
        """수신 스레드를 먼저 멈추고 노드를 지운다(도는 중에 shutdown 하면 프로세스가 비정상 종료한다)."""
        self._running = False
        self._t.join(timeout=2.0)
        try:
            self.node.destroy_node()
            if self._rclpy.ok():
                self._rclpy.shutdown()
        except Exception:                           # noqa: BLE001
            pass


def make_link(cfg, outbox_path, on_trigger=None, on_estop=None):
    """설정의 link 값대로 만든다. 실패하면 OfflineLink 로 계속(검사대는 멈추지 않는다). 반환 (link, 경고 문구)."""
    if cfg.get("link") == "ros2":
        try:
            return Ros2Link(cfg, outbox_path, on_trigger, on_estop), ""
        except Exception as e:                      # noqa: BLE001
            link = OfflineLink(cfg, outbox_path, on_trigger, on_estop)
            link.last_error = f"ros2 unavailable: {e}"
            return link, link.last_error
    return OfflineLink(cfg, outbox_path, on_trigger, on_estop), ""
