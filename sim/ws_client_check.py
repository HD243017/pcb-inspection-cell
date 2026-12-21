"""rosbridge(웹소켓)로 셀 토픽을 받아 보는 확인 스크립트 = 관제 Flask 서버가 할 일의 최소 예시.

  python sim/ws_client_check.py [--url ws://192.168.0.7:9090] [--ack-delay 0] [--no-ack] [--seconds 60]

- /inspection/state·image·result, /cell/status·event 를 구독해 한 줄씩 출력
- result 는 msg_id 로 한 번만 "저장"(재전송은 '중복'으로 표시)하고, 이미 있던 msg_id 라도 ACK 는 다시 보냄
- ACK: /inspection/ack (std_msgs/String, data = msg_id) 를 rosbridge 로 발행
- rosbridge 에서 uint8[] (image.data) 는 base64 문자열로 온다
"""
import argparse
import base64
import json
import time

from tornado import gen, ioloop, websocket

SUBS = [("/inspection/state", "pcb_interfaces/msg/InspectionState"),
        ("/inspection/image", "pcb_interfaces/msg/InspectionImage"),
        ("/inspection/result", "pcb_interfaces/msg/InspectionResult"),
        ("/cell/status", "std_msgs/msg/String"),
        ("/cell/event", "std_msgs/msg/String")]


def log(s):
    print(time.strftime("%H:%M:%S"), s, flush=True)


@gen.coroutine
def main(a):
    ws = yield websocket.websocket_connect(a.url)
    log(f"연결됨 {a.url}")
    for t, ty in SUBS:
        ws.write_message(json.dumps({"op": "subscribe", "topic": t, "type": ty}))
    ws.write_message(json.dumps({"op": "advertise", "topic": "/inspection/ack", "type": "std_msgs/msg/String"}))
    db, last_state = {}, None
    end = time.time() + a.seconds

    def ack(mid):
        ws.write_message(json.dumps({"op": "publish", "topic": "/inspection/ack", "msg": {"data": mid}}))
        log(f"  -> ACK {mid}")

    while time.time() < end:
        try:
            raw = yield gen.with_timeout(time.time() + 1, ws.read_message())
        except gen.TimeoutError:
            continue
        if raw is None:
            log("연결 끊김")
            break
        m = json.loads(raw)
        t, msg = m.get("topic"), m.get("msg", {})
        if t == "/inspection/state":
            key = (msg["state"], msg["product_id"], msg["progress"])
            if key != last_state:
                last_state = key
                log(f"[state]  {msg['state']:<10} {msg['product_id'] or '-':<7} {msg['progress']:3d}%  {msg['detail']}")
        elif t == "/inspection/image":
            jpg = base64.b64decode(msg["image"]["data"])
            is_jpg = jpg[:2] == b"\xff\xd8"
            log(f"[image]  {msg['product_id']} format={msg['image']['format']} {len(jpg) // 1024}KB "
                f"JPEG={is_jpg} msg_id={msg['msg_id']}")
        elif t == "/inspection/result":
            mid = msg["msg_id"]
            new = mid not in db
            db.setdefault(mid, msg)
            ng = [c["key"] for c in msg["checks"] if c["result"] == "NG"]
            log(f"[result] {msg['product_id']} {msg['verdict']} NG={ng} msg_id={mid} "
                f"{'저장' if new else '중복(재전송, 저장 안 함)'}  DB {len(db)}건")
            if not a.no_ack:
                ioloop.IOLoop.current().call_later(a.ack_delay, ack, mid)
        elif t in ("/cell/status", "/cell/event"):
            d = json.loads(msg["data"])
            if t == "/cell/event" or a.show_status:
                log(f"[{t}] {d}")
        else:
            log(f"[기타] {raw[:200]}")
    ws.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://127.0.0.1:9090")
    ap.add_argument("--ack-delay", type=float, default=0.0, help="ACK 를 늦게 보내 재전송 확인")
    ap.add_argument("--no-ack", action="store_true")
    ap.add_argument("--show-status", action="store_true", help="/cell/status 도 출력")
    ap.add_argument("--seconds", type=float, default=60)
    ioloop.IOLoop.current().run_sync(lambda: main(ap.parse_args()))
