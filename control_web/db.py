"""
MySQL 연결, 검사 결과 저장·조회 (pymysql)

- 접속 정보는 .env의 DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME에서 읽습니다 (코드에 넣지 않음).
- DB_USER가 비어 있으면 DB를 쓰지 않습니다 → 화면은 예시 데이터, 셀에 ACK도 보내지 않음.
- 테이블은 db/schema.sql로 만듭니다.
- 호출할 때마다 새로 연결하고 바로 닫습니다 (요청이 적어서 이 방식이 가장 단순하고 스레드 걱정이 없음).
"""
import os
from datetime import datetime

import pymysql
from pymysql.cursors import DictCursor


def enabled():
    """DB를 쓰도록 설정했는지 (.env의 DB_USER가 있으면 사용)"""
    return bool(os.environ.get("DB_USER"))


def connect():
    return pymysql.connect(
        host=os.environ.get("DB_HOST") or "localhost",
        port=int(os.environ.get("DB_PORT") or 3306),
        user=os.environ.get("DB_USER", ""),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME") or "pcb_fms",
        charset="utf8mb4",
        connect_timeout=3,
        cursorclass=DictCursor,
    )


def stamp_to_datetime(stamp):
    """ROS header.stamp({sec, nanosec}) → datetime (관제 PC 시간대). 없으면 지금"""
    if not stamp or not stamp.get("sec"):
        return datetime.now()
    return datetime.fromtimestamp(stamp["sec"] + stamp.get("nanosec", 0) / 1e9)


# ---------- 저장 ----------

def save_inspection(msg):
    """/inspection/result 1건을 저장합니다. 저장했거나 이미 있던 결과면 True (→ ACK를 보내도 됨).

    - 기본 키가 msg_id라서 재전송된 결과는 INSERT IGNORE로 한 번만 들어감
    - products에 기판이 없으면 새로 만들고, products.verdict는 그 기판의 가장 최근 검사 판정으로 맞춤
    - 판정이 PASS/FAIL이 아니거나 msg_id가 없으면 저장하지 않고 ValueError
    """
    msg_id = msg.get("msg_id")
    pcb_id = msg.get("product_id")
    verdict = msg.get("verdict")
    if not msg_id or not pcb_id or verdict not in ("PASS", "FAIL"):
        raise ValueError(f"저장할 수 없는 결과: msg_id={msg_id!r} product_id={pcb_id!r} verdict={verdict!r}")

    inspected_at = stamp_to_datetime((msg.get("header") or {}).get("stamp"))
    checks = [c for c in (msg.get("checks") or []) if c.get("result") in ("OK", "NG") and c.get("key")]

    conn = connect()
    try:
        with conn.cursor() as cur:
            # 기판 (검사가 끝났으니 셀이 터틀봇에 다시 싣기를 기다리는 상태)
            # TODO(공정 흐름 확정 후): 상태 값은 CELL_PROTOCOL_v2.md 받은 뒤 다시 정함
            cur.execute(
                "INSERT IGNORE INTO products (pcb_id, verdict, status, created_at) VALUES (%s, %s, '적재 대기', %s)",
                (pcb_id, verdict, inspected_at),
            )
            cur.execute(
                "INSERT IGNORE INTO inspections "
                "(msg_id, pcb_id, station_id, verdict, duration_s, inspected_at, received_at, image_file) "
                "VALUES (%s, %s, %s, %s, %s, %s, NOW(3), %s)",
                (msg_id, pcb_id, msg.get("station_id") or "", verdict,
                 msg.get("duration_s"), inspected_at, msg.get("image_file") or None),
            )
            if checks:
                cur.executemany(
                    "INSERT IGNORE INTO inspection_checks (msg_id, check_key, name, result, score, threshold) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    [(msg_id, c["key"], c.get("name") or c["key"], c["result"], c.get("score"), c.get("threshold"))
                     for c in checks],
                )
            # 기판의 현재 판정 = 가장 최근 검사의 판정 (늦게 도착한 옛 결과가 덮어쓰지 않게)
            cur.execute(
                "UPDATE products SET verdict = (SELECT verdict FROM inspections WHERE pcb_id = %s "
                "ORDER BY inspected_at DESC LIMIT 1) WHERE pcb_id = %s",
                (pcb_id, pcb_id),
            )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------- 조회 (화면용) ----------

def inspection_summary():
    """오늘 검사 수·PASS·FAIL, 시간대별 개수, 어제 같은 시각까지의 검사 수"""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT HOUR(inspected_at) AS h, "
                "SUM(verdict = 'PASS') AS p, SUM(verdict = 'FAIL') AS f "
                "FROM inspections WHERE inspected_at >= CURDATE() GROUP BY h ORDER BY h"
            )
            by_hour = {r["h"]: (int(r["p"]), int(r["f"])) for r in cur.fetchall()}
            cur.execute(
                "SELECT COUNT(*) AS n FROM inspections "
                "WHERE inspected_at >= CURDATE() - INTERVAL 1 DAY AND inspected_at < NOW() - INTERVAL 1 DAY"
            )
            yesterday = cur.fetchone()["n"]
        return by_hour, yesterday
    finally:
        conn.close()


def recent_inspections(limit=50):
    """최근 검사 (최신순). 각 줄: msg_id, pcb_id, verdict, inspected_at, image_file"""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT msg_id, pcb_id, verdict, inspected_at, image_file FROM inspections "
                "ORDER BY inspected_at DESC LIMIT %s",
                (limit,),
            )
            return cur.fetchall()
    finally:
        conn.close()


def inspection_checks(msg_id):
    """검사 1건의 항목별 결과"""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT check_key, name, result FROM inspection_checks WHERE msg_id = %s", (msg_id,))
            return cur.fetchall()
    finally:
        conn.close()
