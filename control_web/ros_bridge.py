"""
관제 서버 ↔ 검사 셀 PC rosbridge (roslibpy)

하는 일 (ACK·DB 저장, 2026-12-18 결정: 관제가 DB에 저장하고 ACK를 보냄)
  1. 셀 PC rosbridge(.env의 INSPECT_ROS_HOST)에 붙어 /inspection/result를 받음
  2. msg_id 기준으로 DB에 한 번만 저장 (db.save_inspection)
  3. 저장에 성공하면 /inspection/ack로 msg_id를 보냄 → 셀은 그 결과를 더 이상 다시 보내지 않음
     (이미 저장돼 있던 결과가 다시 와도 ACK는 다시 보냄. 앞의 ACK를 셀이 못 받았을 수 있어서)
  저장에 실패하면 ACK를 보내지 않음 → 셀이 5초 뒤 다시 보내서 그때 다시 저장을 시도

- 화면(브라우저)은 지금처럼 셀 rosbridge에 직접 붙어 실시간 값을 받고, ACK는 보내지 않습니다.
- 연결이 끊기면 roslibpy가 다시 연결하고 구독도 다시 겁니다 (최대 10초 간격).
- 로봇을 움직이는 명령은 여기서 보내지 않습니다.
"""
import logging
import threading

import roslibpy
from roslibpy.comm.comm_autobahn import AutobahnRosBridgeClientFactory

import db

log = logging.getLogger("ros_bridge")

RESULT_TOPIC = ("/inspection/result", "pcb_interfaces/msg/InspectionResult")
ACK_TOPIC = ("/inspection/ack", "std_msgs/msg/String")

# 화면에 보여 줄 연결 상태 (app.py가 읽음)
status = {"connected": False, "saved": 0, "acked": 0, "last_error": ""}
_started = False
_lock = threading.Lock()


def start(host, port):
    """셀 PC rosbridge 연결을 백그라운드에서 시작합니다 (여러 번 불러도 한 번만)."""
    global _started
    with _lock:
        if _started or not host:
            return
        _started = True

    AutobahnRosBridgeClientFactory.set_max_delay(10)   # 끊겼을 때 다시 연결하는 간격 최대 10초
    ros = roslibpy.Ros(host=host, port=port)
    ack = roslibpy.Topic(ros, *ACK_TOPIC)
    ack.advertise()

    def on_result(msg):
        msg_id = msg.get("msg_id", "")
        try:
            db.save_inspection(msg)
        except Exception as e:   # DB가 꺼졌거나 값이 이상함 → ACK를 보내지 않아서 셀이 다시 보내게 둠
            status["last_error"] = f"{msg_id}: {e}"
            log.warning("[검사 결과] 저장 실패, ACK 보내지 않음 (%s): %s", msg_id, e)
            return
        ack.publish(roslibpy.Message({"data": msg_id}))
        status["saved"] += 1
        status["acked"] += 1
        status["last_error"] = ""
        log.info("[검사 결과] 저장 + ACK: %s %s %s", msg_id, msg.get("product_id"), msg.get("verdict"))

    def on_ready(*_):
        status["connected"] = True
        log.info("[검사 셀] rosbridge 연결됨: ws://%s:%s", host, port)

    def on_close(*_):
        if status["connected"]:
            log.warning("[검사 셀] rosbridge 연결 끊김, 다시 연결 중")
        status["connected"] = False

    ros.on("ready", on_ready)   # 처음 연결과 다시 연결할 때마다
    ros.on("close", on_close)
    # 결과는 하나도 놓치면 안 되므로 queue_length·throttle을 두지 않음
    roslibpy.Topic(ros, *RESULT_TOPIC).subscribe(on_result)

    try:
        ros.run(timeout=5)
    except Exception as e:   # 처음 연결이 안 돼도 뒤에서 계속 다시 시도함
        log.warning("[검사 셀] rosbridge에 아직 연결 못 함 (계속 다시 시도): %s", e)
