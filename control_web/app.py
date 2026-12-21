"""
PCB 검사·이송 관제 대시보드 (Flask)

실행:
    pip install flask
    python app.py
    → 브라우저에서 http://localhost:5000

폴더 구조:
    app.py                   ← 서버 + 데이터
    templates/base.html      ← 공통 틀 (사이드바 메뉴, 상단 바, 비상 정지)
    templates/dashboard.html ← 대시보드 탭 (요약)
    templates/turtlebot.html, inspect.html, arm.html ← 장비별 탭
    templates/_*.html        ← 여러 탭이 같이 쓰는 조각 (지도, 게이지, 이력 표)
    static/css/style.css     ← 디자인 (CSS)
    static/js/dashboard.js   ← 동작 (JavaScript, 모든 탭 공통)

지금은 get_dashboard_data()가 예시 데이터를 돌려줍니다.
이 함수 안을 ROS2 토픽 / DB 값으로 바꾸면 화면이 실제 데이터로 바뀝니다.
"""
import hmac
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from flask import Flask, render_template, jsonify, request


def load_env(path=Path(__file__).with_name(".env")):
    """.env 파일의 '이름=값' 줄을 환경 변수로 읽습니다 (외부 라이브러리 없이).
    이미 설정된 환경 변수가 있으면 그 값을 그대로 씁니다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (s.strip() for s in line.split("=", 1))
        os.environ.setdefault(key, value.strip('"').strip("'"))


load_env()
import db           # noqa: E402  (.env를 읽은 뒤에 불러야 DB 접속 정보가 들어감)
import ros_bridge   # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("app")
app = Flask(__name__)

# ---------- 비상 정지 ----------
# 정지는 누구나 바로, 해제는 비밀번호를 아는 사람만 (ISO 13850: 정지 상태 유지, 해제는 사람이 직접 확인 후)
ESTOP_PASSWORD = os.environ.get("ESTOP_PASSWORD", "")   # .env에서 읽음. 코드에 직접 쓰지 않음
ESTOP_MAX_FAILS = 5          # 비밀번호를 이 횟수만큼 틀리면
ESTOP_LOCK_SECONDS = 60      # 이 시간 동안 해제 시도를 막음

# 비상 정지 상태 (서버에 보관해서 새로고침해도 유지됨. 서버를 껐다 켜면 초기화되므로 나중에 ROS 쪽 상태와 맞출 것)
estop_state = {"active": False, "since": None}
release_fails = {"count": 0, "locked_until": 0.0}

# ---------- 경고 ----------
# 경고는 조건이 풀릴 때까지 계속 보임 (사용자가 닫지 않음 → 화면이 실제 상태와 항상 같음)
# level: high(위험, 빨강 글자·테두리) / warn(주의, 주황). 비상 정지는 따로 표시하므로 경고에 넣지 않음
BATTERY_HIGH = 20          # 이 % 미만이면 위험
BATTERY_WARN = 30          # 이 % 미만이면 주의
LATENCY_WARN_MS = 300      # 통신 지연이 이 값 이상이면 주의
# TODO(연동 시 추가): 하역 대기 3분 넘음(주의), 로봇암 분류 실패(주의) — 실제 데이터가 생기면 build_alerts()에 조건 추가

# 경고가 처음 생긴 시각 (경고 key → time.time()). 조건이 풀리면 지움
alert_since = {}


def build_alerts(d):
    """현재 데이터에서 경고 목록을 만듭니다. 위험(high)이 먼저, 같은 단계는 먼저 생긴 순서."""
    r = d["robot"]
    found = []   # (key, level, 제목, 설명, 관련 장비 key)
    if not d["ros_connected"]:
        found.append(("ros", "high", "로봇 통신 끊김", "rosbridge 연결을 확인하세요. 화면의 로봇 값이 멈춰 있어요.", "robot"))
    if r["battery"] < BATTERY_HIGH:
        found.append(("battery", "high", f"배터리 부족 {r['battery']}%", "이번 운반이 끝나면 충전 위치로 보내세요.", "robot"))
    elif r["battery"] < BATTERY_WARN:
        found.append(("battery", "warn", f"배터리 낮음 {r['battery']}%", "곧 충전이 필요해요.", "robot"))
    if r["latency_ms"] >= LATENCY_WARN_MS:
        found.append(("latency", "warn", f"통신 지연 {r['latency_ms']} ms", "Wi-Fi 신호와 로봇 위치를 확인하세요.", "robot"))
    if d.get("db_error"):
        found.append(("db", "warn", "DB 연결 안 됨", "검사 결과를 저장하지 못하고 있어요. MySQL과 .env의 DB 설정을 확인하세요.", "inspect"))
    elif ros_bridge.status["last_error"]:
        found.append(("db_save", "warn", "검사 결과 저장 실패", ros_bridge.status["last_error"], "inspect"))

    now = time.time()
    keys = {f[0] for f in found}
    for k in list(alert_since):          # 풀린 경고는 시작 시각도 지움
        if k not in keys:
            del alert_since[k]
    alerts = []
    for key, level, title, detail, target in found:
        started = alert_since.setdefault(key, now)
        alerts.append({
            "key": key, "level": level, "title": title, "detail": detail, "target": target,
            "since": datetime.fromtimestamp(started).strftime("%H:%M"),
            "minutes": int((now - started) // 60),
        })
    alerts.sort(key=lambda a: (a["level"] != "high", alert_since[a["key"]]))
    return alerts


def apply_alerts_to_equipment(d):
    """경고가 있는 장비 카드의 상태 뱃지를 경고로 바꿉니다 (장비마다 가장 심각한 경고 1개)."""
    for e in d["equipment"]:
        a = next((a for a in d["alerts"] if a["target"] == e["key"]), None)
        if a:
            e["detail"] = a["title"]
            e["state"] = "위험" if a["level"] == "high" else "주의"
            e["color"] = "danger" if a["level"] == "high" else "orange"
            e["alert"] = a["level"]


# ---------- 터틀봇 연결 (rosbridge, web_video_server) ----------
# 로봇 IP는 .env의 ROS_HOST에서 읽음. 비워 두면 연결하지 않고 예시 데이터로 동작
ROS_HOST = os.environ.get("ROS_HOST", "")
ROSBRIDGE_PORT = 9090        # rosbridge_websocket 기본 포트 (지도 위 로봇 위치·경로)
VIDEO_PORT = 8080            # web_video_server 기본 포트 (카메라)
CAMERA_TOPIC = "/image_raw"  # 카메라 토픽. web_video_server에는 /compressed를 뺀 기본 이름을 넣음

# 브라우저가 직접 붙을 rosbridge 주소 (base.html → dashboard.js로 전달)
ROSBRIDGE_URL = f"ws://{ROS_HOST}:{ROSBRIDGE_PORT}" if ROS_HOST else ""

# ---------- 검사대 연결 (미니PC의 rosbridge) ----------
# 검사대 미니PC IP는 .env의 INSPECT_ROS_HOST에서 읽음.
# 비워 두면 검사대에는 연결하지 않고 예시 데이터로 동작
# (검사대 메시지 패키지 pcb_interfaces는 셀 PC에만 있어서, 터틀봇 쪽 rosbridge로는 받을 수 없음)
INSPECT_ROS_HOST = os.environ.get("INSPECT_ROS_HOST", "")
INSPECT_ROSBRIDGE_URL = f"ws://{INSPECT_ROS_HOST}:{ROSBRIDGE_PORT}" if INSPECT_ROS_HOST else ""
# 검사 사진은 토픽으로 받지 않고, 셀 PC의 이미지 서버(HTTP)에서 필요한 사진만 받아 봄
# /inspection/result의 image_file(이미지 서버 기준 경로)을 이 주소 뒤에 붙여서 씀
INSPECT_IMAGE_PORT = os.environ.get("INSPECT_IMAGE_PORT", "8000")
INSPECT_IMAGE_BASE = f"http://{INSPECT_ROS_HOST}:{INSPECT_IMAGE_PORT}" if INSPECT_ROS_HOST else ""

# 카메라 스트림 주소 (web_video_server). 비어 있으면 '카메라 스트림 자리'가 표시됩니다.
# 검사대는 실시간 스트림이 아니라 촬영한 사진을 쓰므로 여기에 없습니다 (inspect_photos 참고).
CAMERAS = {
    "turtlebot": f"http://{ROS_HOST}:{VIDEO_PORT}/stream?topic={CAMERA_TOPIC}&quality=50" if ROS_HOST else "",
}


# ---------- DB 값으로 바꾸기 (검사) ----------
# .env의 DB_USER가 있으면 양품률·오늘 검사 수·검사 이력·최근 판정·마지막 판정을 DB 값으로 바꿈
# (없으면 아래 get_dashboard_data()의 예시 값 그대로)
HISTORY_LIMIT = 50     # 검사 이력 표 줄 수
STRIP_LIMIT = 20       # 최근 판정 칸 수
# 검사 항목 화면 순서 (셀 담당 회신 2026-12-17). 모르는 항목은 맨 뒤
CHECK_ORDER = ["atmega328p", "chip_lifted", "crystal_16mhz", "cap_left", "cap_right", "usb_chip_16u2",
               "regulator", "fuse", "opamp", "reset_button", "icsp_16u2", "icsp_main"]
_db_error_logged = {"msg": ""}


def inspect_image_url(file):
    """image_file(이미지 서버 기준 경로) → 사진 주소. dashboard.js의 inspectImageUrl()과 같은 규칙"""
    if not file:
        return ""
    if file.startswith(("http://", "https://")):
        return file
    if not INSPECT_IMAGE_BASE:
        return ""
    return f"{INSPECT_IMAGE_BASE}/{quote(file.lstrip('/'))}"


def apply_db_values(data):
    """DB에 저장된 검사 결과로 검사 관련 값을 바꿉니다. 키 구조는 예시 데이터와 같음"""
    if not db.enabled():
        return
    try:
        by_hour, yesterday = db.inspection_summary()
        rows = db.recent_inspections(HISTORY_LIMIT)
        last_checks = db.inspection_checks(rows[0]["msg_id"]) if rows else []
    except Exception as e:   # DB가 꺼져 있어도 화면은 예시 값으로 계속 보이게
        data["db_error"] = str(e)
        if _db_error_logged["msg"] != str(e):
            log.warning("[DB] 읽기 실패: %s", e)
            _db_error_logged["msg"] = str(e)
        return
    _db_error_logged["msg"] = ""

    # ② ③ 오늘 검사 수·양품률
    total_pass = sum(p for p, _ in by_hour.values())
    total_fail = sum(f for _, f in by_hour.values())
    total = total_pass + total_fail
    diff = total - yesterday
    data["summary"].update({
        "total": total, "pass": total_pass, "fail": total_fail,
        "total_diff": diff, "total_diff_pct": round(diff / yesterday * 100) if yesterday else 0,
        "pass_rate": round(total_pass / total * 100, 1) if total else 0,
        "fail_rate": round(total_fail / total * 100, 1) if total else 0,
    })

    # ② 시간대별 (9시부터 지금 시각까지, 스파크라인은 2칸 이상 필요)
    now_h = datetime.now().hour
    first = min([9, *by_hour])
    last = max([now_h, *by_hour, first + 1])
    data["bars"] = [{"hour": f"{h:02d}", "pass": by_hour.get(h, (0, 0))[0], "fail": by_hour.get(h, (0, 0))[1]}
                    for h in range(first, last + 1)]

    # ⑨ 검사 이력 (최신순). 공정 흐름이 정해지기 전이라 목적지는 '-', 상태는 '검사 완료'
    items = [{
        "time": r["inspected_at"].strftime("%H:%M:%S"),
        "ts": r["inspected_at"].timestamp(),
        "msg_id": r["msg_id"], "id": r["pcb_id"], "verdict": r["verdict"],
        "dest": "-", "status": "검사 완료", "src": inspect_image_url(r["image_file"]),
    } for r in rows]
    data["history"] = items

    # 검사대 탭: 최근 판정 (왼쪽이 오래된 것), 검사 사진 (최신순)
    data["recent_verdicts"] = [{"id": h["id"], "verdict": h["verdict"], "ts": h["ts"]}
                               for h in reversed(items[:STRIP_LIMIT])]
    data["inspect_photos"] = [{k: h[k] for k in ("id", "time", "verdict", "src")} for h in items[:5]] \
        or [{"id": "-", "time": "-", "verdict": "대기", "src": ""}]

    # 검사대 탭: 현재 판정 카드는 실시간 값(/inspection/state)이 오기 전까지 마지막 판정을 보여 줌
    checks = sorted(
        ({"name": c["name"], "key": c["check_key"], "result": c["result"]} for c in last_checks),
        key=lambda c: CHECK_ORDER.index(c["key"]) if c["key"] in CHECK_ORDER else len(CHECK_ORDER),
    )
    if items:
        h = items[0]
        data["inspect_now"] = {
            "id": h["id"], "state": "IDLE", "detail": "", "progress": 100, "elapsed_s": 0, "checks": checks,
            "last": {"id": h["id"], "time": h["time"], "verdict": h["verdict"], "ts": h["ts"],
                     "src": h["src"], "checks": checks},
        }
    else:
        data["inspect_now"] = {"id": "-", "state": "IDLE", "detail": "", "progress": 0, "elapsed_s": 0, "checks": []}


def get_dashboard_data():
    pass_by_hour = [3, 5, 6, 4, 2, 7, 6, 5, 4]
    fail_by_hour = [0, 1, 0, 1, 0, 1, 1, 0, 1]
    hours = ["09", "10", "11", "12", "13", "14", "15", "16", "17"]

    total_pass = sum(pass_by_hour)
    total_fail = sum(fail_by_hour)
    total = total_pass + total_fail

    data = {
        "now": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ros_connected": True,

        # 비상 정지 상태: active(정지 중 여부), since(정지한 시각)
        "estop": dict(estop_state),

        # ① 공정 단계: done(완료) / active(진행 중) / wait(대기)
        "steps": [
            {"num": "01", "label": "검사", "state": "done"},
            {"num": "02", "label": "로봇암 분류", "state": "done"},
            {"num": "03", "label": "터틀봇 운반", "state": "active"},
            {"num": "04", "label": "작업자 하역", "state": "wait"},
        ],
        "current_message": "터틀봇이 PASS 기판 4장(운반 #12)을 정상품 하역 위치로 운반하고 있어요.",

        "summary": {
            "total": total,
            "total_diff": 5,
            "total_diff_pct": 12,
            "pass": total_pass,
            "fail": total_fail,
            "pass_rate": round(total_pass / total * 100, 1) if total else 0,
            "fail_rate": round(total_fail / total * 100, 1) if total else 0,
            "avg_cycle": "1분 48초",
        },

        # ④ 장비 상태. color: blue(작업 중) / gray(대기) / orange(주의)
        "equipment": [
            {"key": "inspect", "name": "검사대", "detail": "PCB-49 판정 중", "state": "작동 중", "color": "blue"},
            {"key": "arm", "name": "로봇암 스테이션", "detail": "다음 제품 대기", "state": "대기", "color": "gray"},
            {"key": "robot", "name": "터틀봇", "detail": "정상품 하역 위치로 이동", "state": "운반 중", "color": "blue"},
            # 하역 대기: 하역 위치에 도착해 작업자를 기다리는 운반 (터틀봇 1대라 0 또는 1회)
            {"key": "worker", "name": "하역 대기", "detail": "대기 중인 운반 없음", "state": "0건", "color": "gray"},
        ],

        # ⑤ 지도 위 스테이션 위치 (맵 이미지 기준 %, 왼쪽 위가 0,0)
        # 맵: maps/map1218_clean (2026-12-18 터틀봇 담당 새 맵). 예전 맵 기준 위치는 새 맵과 맞지 않아서 비워 둠
        # TODO: 터틀봇 담당에게 스테이션 목표 좌표(x, y, m)를 받으면 채움
        #   한 줄 모양: {"label": "검사대", "x": %, "y": %, "fail": False}  (fail=True면 주황 점, 불량품 하역)
        "stations": [],
        # 이동 경로 (x,y % 좌표를 공백으로 구분)
        "route": "43.7,14.5 65,14.5 87.4,16.4",

        # ⑤ ⑧ 터틀봇
        "robot": {
            "x_pct": 65, "y_pct": 14.5,
            "pose": {"x": -0.18, "y": 1.90, "theta": 0},
            "state": "운반 중",
            "battery": 78,
            "task": "운반 #12 · PASS 4장",
            "destination": "정상품 하역",
            "speed": 0.18,
            "remain_m": 1.2,
            "angular_dps": 12,   # 각속도 (°/s, 회전 빠르기)
            "latency_ms": 320,   # 예시: 300 ms 이상이라 '통신 지연' 경고(주의)가 보임
        },

        # ② 시간대별 PASS / FAIL (오늘 검사 수 스파크라인에 사용)
        "bars": [{"hour": h, "pass": p, "fail": f} for h, p, f in zip(hours, pass_by_hour, fail_by_hour)],

        # ⑨ 작업 이력 (최신순)
        "history": [
            # 상태는 그 기판이 실린 운반(transport_history)의 상태와 같음
            {"time": "16:42", "id": "PCB-48", "verdict": "PASS", "dest": "정상품 하역", "status": "운반 중"},
            {"time": "16:38", "id": "PCB-47", "verdict": "FAIL", "dest": "불량품 하역", "status": "완료"},
            {"time": "16:33", "id": "PCB-46", "verdict": "PASS", "dest": "정상품 하역", "status": "운반 중"},
            {"time": "16:27", "id": "PCB-45", "verdict": "PASS", "dest": "정상품 하역", "status": "운반 중"},
            {"time": "16:20", "id": "PCB-44", "verdict": "PASS", "dest": "정상품 하역", "status": "운반 중"},
            {"time": "16:14", "id": "PCB-43", "verdict": "FAIL", "dest": "불량품 하역", "status": "완료"},
        ],

        # ---------- 아래는 장비별 탭(검사대 / 로봇암 / 터틀봇) 데이터 ----------

        # 검사대 탭: 최근 판정 (최대 STRIP_LIMIT개, 왼쪽이 오래된 것, 마지막이 최신)
        "recent_verdicts": [
            {"id": f"PCB-{n:02d}", "verdict": "FAIL" if n in (31, 37, 43, 47) else "PASS"}
            for n in range(29, 49)
        ],

        # 검사대 탭: 검사대에서 촬영한 사진 (최신순, 첫 번째가 큰 화면에 표시됨)
        # src가 비어 있으면 '검사 사진 자리'가 표시됩니다. verdict: PASS / FAIL / 판정 중
        "inspect_photos": [
            {"id": "PCB-49", "time": "16:46:52", "verdict": "판정 중", "src": ""},
            {"id": "PCB-48", "time": "16:41:18", "verdict": "PASS", "src": ""},
            {"id": "PCB-47", "time": "16:36:40", "verdict": "FAIL", "src": ""},
            {"id": "PCB-46", "time": "16:31:55", "verdict": "PASS", "src": ""},
            {"id": "PCB-45", "time": "16:25:37", "verdict": "PASS", "src": ""},
        ],

        # 검사대 탭: 지금 판정 중인 제품 (/inspection/state와 같은 모양)
        # state: IDLE / INSPECTING / DONE / RETEST(판정 못 함, 재검사) / ERROR, detail: RETEST·ERROR 이유
        # progress: 10(조명) → 30(촬영) → 60(정렬) → 100(판정) 4단계
        # checks: 실제 검사 항목 12개 (셀 담당 회신 2026-12-17). result: PENDING / OK / NG
        #         부품 판정은 한꺼번에 끝나서 항목별 '검사 중'은 없음
        "inspect_now": {
            "id": "PCB-49",
            "state": "INSPECTING",
            "detail": "",
            "progress": 60,
            "elapsed_s": 2,
            "checks": [
                {"name": "메인 칩", "key": "atmega328p", "result": "PENDING"},
                {"name": "칩 들뜸", "key": "chip_lifted", "result": "PENDING"},
                {"name": "크리스탈", "key": "crystal_16mhz", "result": "PENDING"},
                {"name": "콘덴서(왼쪽)", "key": "cap_left", "result": "PENDING"},
                {"name": "콘덴서(오른쪽)", "key": "cap_right", "result": "PENDING"},
                {"name": "USB 칩", "key": "usb_chip_16u2", "result": "PENDING"},
                {"name": "레귤레이터", "key": "regulator", "result": "PENDING"},
                {"name": "퓨즈", "key": "fuse", "result": "PENDING"},
                {"name": "OP앰프", "key": "opamp", "result": "PENDING"},
                {"name": "리셋 버튼", "key": "reset_button", "result": "PENDING"},
                {"name": "ICSP(USB칩)", "key": "icsp_16u2", "result": "PENDING"},
                {"name": "ICSP(메인)", "key": "icsp_main", "result": "PENDING"},
            ],
        },

        # 로봇암 탭. steps의 state: done / active / wait
        "arm": {
            "state": "대기",
            "message": "다음 제품을 기다리고 있어요.",
            "last": "PCB-48 → 터틀봇 적재 완료 (16:41)",
            "task": "-",
            "avg_sort_s": 12,
            "gripper": "열림",
            "sorted_pass": 42,
            "sorted_fail": 5,
            "steps": [
                {"label": "대기", "state": "active"},
                {"label": "제품 집기", "state": "wait"},
                {"label": "판정 확인", "state": "wait"},
                {"label": "터틀봇 적재", "state": "wait"},
            ],
            "history": [
                {"time": "16:41", "id": "PCB-48", "verdict": "PASS", "slot": "정상품 트레이", "duration_s": 11, "status": "적재 완료"},
                {"time": "16:37", "id": "PCB-47", "verdict": "FAIL", "slot": "불량품 트레이", "duration_s": 13, "status": "적재 완료"},
                {"time": "16:32", "id": "PCB-46", "verdict": "PASS", "slot": "정상품 트레이", "duration_s": 12, "status": "적재 완료"},
                {"time": "16:26", "id": "PCB-45", "verdict": "PASS", "slot": "정상품 트레이", "duration_s": 12, "status": "적재 완료"},
                {"time": "16:19", "id": "PCB-44", "verdict": "PASS", "slot": "정상품 트레이", "duration_s": 11, "status": "적재 완료"},
            ],
        },

        # 터틀봇 탭: 운반 이력 (운반 1회 = 1줄, 한 번에 PASS 또는 FAIL 한 종류만 실음. 최신순)
        #   boards: 실린 기판과 로봇암 적재 시각 (행을 누르면 펼쳐 보임)
        #   drive: 주행 시간(출발→도착), wait: 하역 대기 시간(도착→하역 완료)
        #   status: 적재 중 / 운반 중 / 하역 대기 / 완료
        "transport_history": [
            {"trip_id": 12, "time": "16:42", "verdict": "PASS", "dest": "정상품 하역",
             "boards": [{"id": "PCB-44", "loaded": "16:21"}, {"id": "PCB-45", "loaded": "16:28"},
                        {"id": "PCB-46", "loaded": "16:34"}, {"id": "PCB-48", "loaded": "16:41"}],
             "drive": "진행 중", "wait": "-", "status": "운반 중"},
            {"trip_id": 11, "time": "16:38", "verdict": "FAIL", "dest": "불량품 하역",
             "boards": [{"id": "PCB-43", "loaded": "16:15"}, {"id": "PCB-47", "loaded": "16:37"}],
             "drive": "28초", "wait": "40초", "status": "완료"},
            {"trip_id": 10, "time": "16:12", "verdict": "PASS", "dest": "정상품 하역",
             "boards": [{"id": "PCB-38", "loaded": "15:52"}, {"id": "PCB-39", "loaded": "15:57"},
                        {"id": "PCB-40", "loaded": "16:01"}, {"id": "PCB-41", "loaded": "16:06"},
                        {"id": "PCB-42", "loaded": "16:11"}],
             "drive": "24초", "wait": "45초", "status": "완료"},
            {"trip_id": 9, "time": "15:45", "verdict": "FAIL", "dest": "불량품 하역",
             "boards": [{"id": "PCB-31", "loaded": "15:08"}, {"id": "PCB-37", "loaded": "15:44"}],
             "drive": "29초", "wait": "1분 3초", "status": "완료"},
            {"trip_id": 8, "time": "15:38", "verdict": "PASS", "dest": "정상품 하역",
             "boards": [{"id": "PCB-32", "loaded": "15:12"}, {"id": "PCB-33", "loaded": "15:17"},
                        {"id": "PCB-34", "loaded": "15:23"}, {"id": "PCB-35", "loaded": "15:29"},
                        {"id": "PCB-36", "loaded": "15:35"}],
             "drive": "23초", "wait": "38초", "status": "완료"},
        ],
    }

    # 검사 관련 값: DB를 쓰면 DB 값으로 바꿈
    apply_db_values(data)

    # 경고: 위 데이터에서 조건을 검사해 만들고, 관련 장비 카드에도 표시
    data["alerts"] = build_alerts(data)
    apply_alerts_to_equipment(data)
    return data


def render_page(template, active):
    """탭 페이지 공통 렌더링. active는 사이드바 메뉴에서 강조할 탭 이름."""
    return render_template(template, d=get_dashboard_data(), cameras=CAMERAS,
                           rosbridge_url=ROSBRIDGE_URL, inspect_rosbridge_url=INSPECT_ROSBRIDGE_URL,
                           inspect_image_base=INSPECT_IMAGE_BASE, strip_max=STRIP_LIMIT,
                           active=active)


@app.route("/")
def dashboard():
    """대시보드(요약) 탭"""
    return render_page("dashboard.html", "dashboard")


@app.route("/turtlebot")
def turtlebot():
    return render_page("turtlebot.html", "turtlebot")


@app.route("/inspect")
def inspect():
    return render_page("inspect.html", "inspect")


@app.route("/arm")
def arm():
    return render_page("arm.html", "arm")


@app.route("/manual")
def manual():
    """사용자 매뉴얼 (사이드바 맨 아래 링크)"""
    return render_page("manual.html", "manual")


@app.route("/api/dashboard")
def dashboard_api():
    """dashboard.js가 2초마다 불러가서 화면 숫자를 갱신합니다."""
    return jsonify(get_dashboard_data())


@app.route("/api/command/<cmd>", methods=["POST"])
def command(cmd):
    """버튼 명령 (estop / pause_robot / go_home).
    비상 정지는 확인 없이 바로 처리하고, 비상 정지 중에는 다른 명령을 받지 않습니다.
    TODO: 여기서 ROS2 서비스나 토픽으로 실제 명령을 보내세요."""
    if cmd == "estop":
        if not estop_state["active"]:
            estop_state.update(active=True, since=datetime.now().strftime("%H:%M:%S"))
        print(f"[비상 정지] {estop_state['since']}")
        return jsonify({"ok": True, "cmd": cmd, "estop": estop_state})

    if estop_state["active"]:
        return jsonify({"ok": False, "error": "비상 정지 중에는 다른 명령을 보낼 수 없어요."}), 423

    print(f"[명령 수신] {cmd}")
    return jsonify({"ok": True, "cmd": cmd})


@app.route("/api/estop/release", methods=["POST"])
def estop_release():
    """비상 정지 해제. 비밀번호가 맞을 때만 해제합니다.
    해제해도 장비가 바로 움직이지 않고, 다음 작업부터 다시 시작하는 '대기' 상태가 됩니다."""
    if not estop_state["active"]:
        return jsonify({"ok": True, "estop": estop_state})

    wait = int(release_fails["locked_until"] - time.time())
    if wait > 0:
        return jsonify({"ok": False, "error": f"비밀번호를 여러 번 틀렸어요. {wait}초 뒤에 다시 시도하세요."}), 429

    if not ESTOP_PASSWORD:
        return jsonify({"ok": False, "error": "서버에 해제 비밀번호(ESTOP_PASSWORD)가 설정되지 않았어요. .env 파일을 확인하세요."}), 503

    password = (request.get_json(silent=True) or {}).get("password", "")
    if hmac.compare_digest(password.encode(), ESTOP_PASSWORD.encode()):   # 글자 비교 시간으로 비밀번호를 추측하지 못하게
        estop_state.update(active=False, since=None)
        release_fails.update(count=0, locked_until=0.0)
        print("[비상 정지 해제]")
        return jsonify({"ok": True, "estop": estop_state})

    release_fails["count"] += 1
    left = ESTOP_MAX_FAILS - release_fails["count"]
    if left <= 0:
        release_fails.update(count=0, locked_until=time.time() + ESTOP_LOCK_SECONDS)
        return jsonify({"ok": False, "error": f"비밀번호를 {ESTOP_MAX_FAILS}번 틀렸어요. {ESTOP_LOCK_SECONDS}초 동안 해제할 수 없어요."}), 429
    return jsonify({"ok": False, "error": f"비밀번호가 틀렸어요. (남은 시도 {left}번)"}), 401


def start_inspect_bridge():
    """셀 PC rosbridge에 서버가 직접 붙어 검사 결과를 DB에 저장하고 ACK를 보냄 (ros_bridge.py).
    셀 주소(INSPECT_ROS_HOST)와 DB(DB_USER)가 둘 다 설정됐을 때만. DB 없이 ACK를 보내면 결과가 사라지므로"""
    if not INSPECT_ROS_HOST:
        return
    if not db.enabled():
        log.info("[검사 셀] .env에 DB_USER가 없어서 결과를 저장하지 않고 ACK도 보내지 않아요 (화면 표시만)")
        return
    ros_bridge.start(INSPECT_ROS_HOST, ROSBRIDGE_PORT)


if __name__ == "__main__":
    # debug 모드는 코드가 바뀌면 다시 켜 주는 감시 프로세스와 실제 서버 프로세스 2개로 돎
    # → 실제 서버 쪽에서만 셀에 연결 (두 번 연결해 ACK가 두 번 나가지 않게)
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        start_inspect_bridge()
    app.run(host="0.0.0.0", port=5000, debug=True)
