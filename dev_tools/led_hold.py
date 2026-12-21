"""조명을 켠 채로 유지 (live 촬영·지그 저장용). Ctrl-C 로 끄고 종료.

  python led_hold.py          station_config.json 의 led_on (기본 b1)
  python led_hold.py b40      밝기 지정

아두이노는 명령이 10초 없으면 스스로 끄므로 3초마다 다시 보낸다.
station_ui.py / station_core.py 와 동시에 쓰면 포트가 겹치니 그때는 끄고 쓴다.
"""
import json
import sys
import time

import serial

import os  # noqa: E402
CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "inspection", "config", "station_config.json")
cfg = json.load(open(CFG, encoding="utf-8"))
cmd = sys.argv[1] if len(sys.argv) > 1 else cfg.get("led_on", "b1")
end = cfg.get("line_end", "\n")
s = serial.Serial(cfg["serial_port"], cfg.get("serial_baud", 115200), timeout=0.5)
time.sleep(2.0)                      # 포트를 열면 UNO 가 리셋됨
s.reset_input_buffer()
print(f"조명 {cmd} 유지 중 ({cfg['serial_port']}). Ctrl-C 로 끄기")
try:
    while True:
        s.write((cmd + end).encode())
        time.sleep(0.2)
        r = s.read_all().decode(errors="replace").strip()
        if r:
            print(time.strftime("%H:%M:%S"), r)
        time.sleep(2.8)
except KeyboardInterrupt:
    pass
finally:
    s.write((cfg.get("led_off", "0") + end).encode())
    time.sleep(0.2)
    print("조명 끔:", s.read_all().decode(errors="replace").strip())
    s.close()
