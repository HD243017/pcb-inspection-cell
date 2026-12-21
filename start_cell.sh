#!/usr/bin/env bash
# 셀 PC 한 번에 켜기: rosbridge(9090, 관제 연결) + 검사대.
#   bash start_cell.sh              검사대 화면(inspection/main.py)
#   bash start_cell.sh --headless   화면 없이(inspection/station_core.py, Enter=검사, q=끝)
#   bash start_cell.sh --no-bridge  rosbridge 없이 검사대만 (이미 켜져 있거나 관제 연결이 필요 없을 때)
# 끄면(화면에서 Q, 또는 Ctrl-C) 이 스크립트가 켠 rosbridge 도 같이 끈다.
# 나중에 사진 서버(photo_server/)가 생기면 여기서 같이 켠다.
# (set -u 는 쓰지 않음: ROS setup.bash 가 정의 안 된 변수를 씀)
source "$(cd "$(dirname "$0")" && pwd)/env.sh"
LOGDIR=data/logs; mkdir -p "$LOGDIR"
HEADLESS=0; BRIDGE=1
for a in "$@"; do
  case "$a" in --headless) HEADLESS=1 ;; --no-bridge) BRIDGE=0 ;; *) echo "모르는 옵션: $a"; exit 2 ;; esac
done

BR_PID=""
if [ "$BRIDGE" = 1 ]; then
  if ss -ltn 2>/dev/null | grep -q ':9090 '; then
    echo "[start] 9090 이 이미 열려 있음 -> rosbridge 를 새로 켜지 않음"
  else
    ros2 launch rosbridge_server rosbridge_websocket_launch.xml > "$LOGDIR/rosbridge_$(date +%Y%m%d_%H%M%S).log" 2>&1 &
    BR_PID=$!
    for _ in $(seq 1 20); do ss -ltn | grep -q ':9090 ' && break; sleep 0.5; done
    ss -ltn | grep -q ':9090 ' && echo "[start] rosbridge ws://$(hostname -I | awk '{print $1}'):9090 (로그 $LOGDIR)" \
                              || echo "[start] rosbridge 가 9090 을 열지 못함 -> $LOGDIR 확인"
  fi
fi
cleanup() { [ -n "$BR_PID" ] && kill -INT "$BR_PID" 2>/dev/null && wait "$BR_PID" 2>/dev/null; }
trap cleanup EXIT

echo "[start] ROS_DOMAIN_ID=$ROS_DOMAIN_ID, 설정 inspection/config/station_config.json"
if [ "$HEADLESS" = 1 ]; then
  python inspection/station_core.py
else
  python inspection/main.py
fi
