#!/usr/bin/env bash
# rosbridge 만 켜기 (ws://<셀IP>:9090). 보통은 루트의 start_cell.sh 가 같이 켠다.
source "$(cd "$(dirname "$0")/.." && pwd)/env.sh"
exec ros2 launch rosbridge_server rosbridge_websocket_launch.xml
