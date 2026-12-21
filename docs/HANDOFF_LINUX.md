# 검사대 리눅스 이전 인수인계서

> **2026-12-17 폴더 정리 후:** 이 문서의 파일 위치와 명령(`python station_ui.py`, `station_config.json`, `ros2_ws/` 등)은 정리 **전** 기준이다. 지금 위치는 루트의 `README.md`, 실행은 `bash start_cell.sh`, 운용 프로그램은 `docs/STATION.md` 를 본다. 이 문서는 이전 기록으로 남긴다.

작성 2026-12-15. 윈도우 노트북(`C:\pcb_testing`)에서 만든 검사대를 **리눅스 미니PC(검사대 전용 PC)** 로 옮겨 이어서 작업하기 위한 문서다.
지금까지의 자세한 기록은 `CLAUDE.md`(6-1, 6-2절), 운용 프로그램 사용법은 `STATION.md`.

## 1. 지금 상태 한눈에

| 항목 | 상태 |
| --- | --- |
| 검사 알고리즘 | 동작. 지그+케이스+LED(`jigcase`) 기준 bank 8보드 84장. 처음 보는 보드(PCB-06) 시험: 칩 뽑음·크리스탈·cap_left·ICSP 가림 100%, 레귤레이터 4/5, 정상 오검출 2/10(ICSP 핀 시차). **검사대 시스템이 붙은 뒤 다시 측정하기로 하고 멈춤** |
| 검사대 운용 프로그램 | `station_core.py` + `station_ui.py`. 윈도우에서 저장 사진으로만 시험함 |
| 조명 | 아두이노 + DFR0457 MOSFET + 12V LED바, 시리얼 115200. 검사 밝기 `b1`, LED 앞 A4 임시 확산 |
| 라벨 보이면 조명 켜기 | 구현함. **어두운 상태에서 실제로 라벨이 읽히는지는 확인 안 함** |
| ROS2 통신 | 코드(`station_link.py`의 `Ros2Link`)만 있음. **한 번도 실행 안 해 봄** |
| 로봇암 연동 | 없음. 지금은 Space 키가 로봇암 신호 대신 |
| 관제PC 전달 | 메시지 형식(아래 6절)만 정함. 관제 담당과 확정 안 됨 |

## 2. 옮길 파일

윈도우에서 묶는다:

```
python pack_for_linux.py           필수만 (약 180MB)
python pack_for_linux.py --shots   jigcase 원본 사진 포함 (약 +0.9GB)
```

`pcb_station_linux_<날짜>.zip` 하나가 생긴다. USB로 옮겨 리눅스 홈에서 `unzip` 하면 `~/pcb_testing/` 이 된다. 한글 파일 이름이 깨지면 `unzip` 대신 `python3 -m zipfile -e pcb_station_linux_<날짜>.zip ~/` 로 푼다.

| 구분 | 파일 | 왜 필요한가 |
| --- | --- | --- |
| 코드 (필수) | `uno_cam_probe.py`, `desk_inspect.py`, `parts_inspect.py`, `station_core.py`, `station_ui.py`, `station_link.py` | 카메라 열기 → 라벨·기판 찾기 → 부품 검사 → 운용·화면·통신 |
| 설정 (필수) | `station_config.json` (zip 안에서 포트를 `/dev/ttyACM0` 로 바꿔 넣음), `rois.json`, `roi_ref.png`, `jig_jigcase.json`, `camera_calib.yaml` | ROI 위치·기준 사진·지그 자리 |
| 기준 묶음 (필수) | `bank_jigcase/` (171MB) | 정상 84장 + 임계값. 이게 없으면 모든 검사가 RETEST(no_bank) |
| 기록 | `desk_results.csv` | bank 를 다시 만들거나 eval 할 때 사진 목록 |
| 아두이노 | `arduino/station_light/station_light.ino` | 지금 쓰는 조명 스케치 + 10초 자동 끄기 |
| 문서 | `HANDOFF_LINUX.md`, `CLAUDE.md`, `STATION.md`, `requirements.txt`, 기획정리 v4, 성능 비교 | |
| 도구 | `wb_compare.py`, `compare_conditions.py`, `roi_experiment.py`, `explain_figs.py`, `anom_pixthr_test.py` | 분석·실험용 (작음) |
| 지그 도면 | `캐리어_지그/` | |
| 참고만 | `cam_settings_windows.json` | 윈도우 카메라 값. **리눅스에서는 단위가 달라 그대로 쓰지 않는다** (4-1) |
| 선택 (`--shots`) | jigcase 원본 사진 9개 폴더 | 리눅스에서 `bank --light jigcase` 나 `eval` 을 다시 돌릴 때만 |

**옮기지 않는 것:** `venv/`(리눅스에서 새로 만듦), 다른 bank(`bank_off*`, `bank_case_white`, `bank_jig56` — 옛 조건), 옛 `shots/`(3.7GB, 책상·케이스 시험), 백업(`*_before_*`), `station_data/`(윈도우 시험 결과), `figs/`, `reports/`, `eval_fail/`. 필요하면 나중에 따로 복사한다.

## 3. 리눅스 설치 (Ubuntu 22.04 + ROS2 Humble 기준)

ROS2 Humble 은 Ubuntu 22.04 용이고 파이썬 3.10 을 쓴다. 지금 코드(파이썬 3.10)와 그대로 맞는다.

```bash
# 1) 기본 패키지: 화면 크기(tk), 한글·고정폭 글꼴, 카메라 도구
sudo apt update
sudo apt install -y python3-venv python3-pip python3-tk fonts-nanum fonts-dejavu-core v4l-utils unzip

# 2) ROS2 Humble (아직 안 깔았으면). 공식 문서 docs.ros.org 의 Humble "Ubuntu (deb packages)" 순서대로
#    검사대 PC 는 화면 도구가 필요 없으니 ros-humble-ros-base 면 충분
sudo apt install -y ros-humble-ros-base
echo "source /opt/ros/humble/setup.bash" >> ~/.bashrc

# 3) 시리얼·카메라 권한 (한 번 하고 로그아웃 -> 로그인)
sudo usermod -aG dialout,video $USER

# 4) 파이썬 환경. --system-site-packages: venv 안에서 ROS2 의 rclpy 를 불러오기 위해
cd ~/pcb_testing
source /opt/ros/humble/setup.bash
python3 -m venv --system-site-packages venv
source venv/bin/activate
pip install -r requirements.txt

# 5) 확인
python -c "import cv2, numpy, serial, PIL; print(cv2.__version__)"
python -c "import rclpy; from std_msgs.msg import String; print('rclpy ok')"
```

주의: venv 의 numpy 2.2 가 ROS2(numpy 1.21 기준) 보다 앞에 온다. 우리는 `std_msgs/String` 만 써서 문제없을 것으로 보지만, 5)의 `rclpy ok` 가 안 나오면 이 충돌을 먼저 의심한다.

매번 작업 시작할 때:

```bash
cd ~/pcb_testing && source /opt/ros/humble/setup.bash && source venv/bin/activate
```

## 4. 처음 켜기 순서

### 4-1. 카메라 (설정을 다시 맞춰야 함)

윈도우(DSHOW)와 리눅스(V4L2)는 카메라 값의 단위가 다르다. 예: 노출 `-4`(윈도우, 2의 거듭제곱 초)는 리눅스에서는 100µs 단위 정수다. 그래서 `cam_settings.json` 은 옮기지 않았다.

```bash
v4l2-ctl --list-devices                       # 카메라가 /dev/video0 인지
v4l2-ctl -d /dev/video0 --list-formats-ext    # MJPG 2560x1440 이 있는지
v4l2-ctl -d /dev/video0 --list-ctrls          # focus_absolute, exposure_time_absolute, white_balance_temperature 범위
python desk_inspect.py live --light station1 --defect none
```

live 에서 맞춘다: 초점 `[` `]`, 노출 `-` `=`, 색온도 `,` `.`(목표 약 5600K). LED 는 다른 창에서 켜 둔다(4-2). 맞으면 `w` 로 `cam_settings.json` 저장.
목표 숫자(윈도우 jigcase 때): 기판 밝기(bright board) 약 60, 반사(glare) 1% 이하, 선명도(sharp) 700 이상.

### 4-2. 조명 (아두이노)

```bash
ls /dev/ttyACM* /dev/ttyUSB*                  # 보통 /dev/ttyACM0
```

포트 이름이 다르면 `station_config.json` 의 `serial_port` 를 고친다. 아두이노 IDE 의 시리얼 모니터가 열려 있으면 포트를 못 연다(윈도우에서 겪은 PermissionError 와 같음).

### 4-3. 조건 이름을 새로 쓰고 지그 자리·bank 다시 만들기 (권장)

카메라가 다른 PC·다른 드라이버로 바뀌었고 카메라 고정부도 다시 달 것이므로, 옛 `jigcase` 와 섞지 않게 **새 조건 이름(예: `station1`)** 을 쓴다.

1. `python desk_inspect.py live --light station1 --defect none` 에서 정상 보드를 넣고 `j`(지그 자리 저장), `space` 로 2~3장
2. `python parts_inspect.py roiedit --light station1` → 박스 확인 후 `s` (기준 사진 `roi_ref.png` 를 새 사진으로)
3. 8보드 × 5장 이상 정상 촬영(`--defect none`, 한 장마다 뺐다 다시 넣기) → `python parts_inspect.py bank --light station1`
4. 처음 보는 보드로 `--defect none_test`, 불량 시험(`cover_<ROI>`, `chip_lift`) → `python parts_inspect.py eval --light station1`
5. `station_config.json` 의 `"light"` 를 `"station1"` 로

bank 를 다시 만들기 전에도 `"light": "jigcase"` 로 프로그램은 돌아간다(옛 bank 사용). 다만 카메라 값이 달라 점수가 낮게 나올 수 있다.

### 4-4. 검사대 프로그램

```bash
python station_ui.py          # 전체화면, 키보드만
python station_ui.py --keys   # 키가 안 먹으면: 누른 키의 코드를 터미널에 찍는다
python station_core.py        # 화면 없이 (Enter = 검사)
```

리눅스의 OpenCV 창(Qt)은 방향키 코드가 윈도우와 다르다. Qt·GTK 코드를 미리 넣어 두었지만, 안 먹는 키가 있으면 `--keys` 로 코드를 보고 `station_ui.py` 위쪽 `K_LEFT` 등에 추가한다.
확인 순서: System 화면에서 `L`/`K`(조명) → 라벨 있는 기판을 넣어 Main 의 `Board in jig` 에 ID 가 뜨는지(조명 꺼진 상태에서 읽히는지가 미확인 항목) → `Space` 로 검사.

## 5. 시스템 연결 구조

```
                 ROS2 (같은 공유기·같은 ROS_DOMAIN_ID)
  [로봇암 PC] <----------------------------------> [검사대 PC (리눅스 미니PC)] <------> [중앙관제 PC (UI 담당)]
   /inspection/trigger  ->                          |  USB: 웹캠 (V4L2)                <- /inspection/ack
                        <-  /inspection/done        |  USB: 아두이노 (시리얼, 조명)       -> /inspection/result, status, event
```

- **아두이노는 ROS2 에 넣지 않고 검사대 PC 의 시리얼 장치로 둔다.** 조명은 검사대만 쓰고, 촬영 타이밍과 묶여 있어서 검사대 프로그램이 직접 켜고 끄는 게 가장 단순하고 안전하다(아두이노 10초 자동 끄기도 있음).
- **MQTT 대신 ROS2 를 쓰는 이유:** 터틀봇·관제가 이미 ROS2 Humble 이라 같은 방식으로 바로 붙고, 브로커 PC 가 따로 필요 없다. 메시지는 모두 `std_msgs/String` 에 JSON 을 담아서 관제 쪽에서 메시지 패키지를 빌드할 필요가 없다.
- 모든 PC 가 같은 `ROS_DOMAIN_ID` 를 써야 서로 보인다. 팀에서 번호 하나 정해서 `~/.bashrc` 에 `export ROS_DOMAIN_ID=<번호>`.
- 통신을 켜려면 `station_config.json` 의 `"link": "ros2"`. ROS2 를 못 불러오면 자동으로 offline 으로 계속 돈다(결과는 `station_data/outbox.jsonl` 에 쌓였다가 연결되면 보냄).

## 6. 관제PC(UI 담당)에게 넘길 내용

| 방향 | 토픽 | 내용 |
| --- | --- | --- |
| 검사대 → 관제 | `/inspection/result` | `INS_RESULT` 검사 1건. **관제는 받으면 `/inspection/ack` 로 `{"msg_id": ...}` 를 보낸다.** ACK 가 없으면 5초마다 다시 보낸다(같은 msg_id 는 한 번만 저장할 것) |
| 검사대 → 관제 | `/inspection/status` | 1초마다: state(ready/busy), camera, led, bank, jig, 오늘 PASS/FAIL/RETEST 수, 지그 안 기판 ID, 못 보낸 결과 수 |
| 검사대 → 관제 | `/inspection/event` | 경고·오류 문장 (카메라 끊김, 조명 연결 안 됨 등) |
| 검사대 → 로봇암 | `/inspection/done` | 검사 끝, 꺼내도 됨. `result` 포함 (PASS/FAIL 분류 적재에 사용) |
| 로봇암 → 검사대 | `/inspection/trigger` | `{"source": "arm"}` 기판 놓고 팔 빠졌음 = 검사 시작 |

`INS_RESULT` 예:

```json
{"type": "INS_RESULT", "msg_id": "INS-01-20261209-143244-048", "station": "INS-01",
 "time": "2026-12-09 14:32:44", "board_id": "PCB-06", "result": "FAIL", "reasons": ["icsp_main"],
 "scores": {"icsp_main": [0.70, 0.77], "atmega328p": [0.97, 0.87]}, "chip_height_mm": 5.39, "cycle_ms": 2581,
 "image": {"raw": "station_data/20261209/143244_PCB-06_FAIL_raw.png", "view": "station_data/20261209/143244_PCB-06_FAIL_parts.jpg",
           "anom": "...", "view_url": "http://<검사대IP>:8080/20261209/143244_PCB-06_FAIL_parts.jpg"}, "trigger": "arm"}
```

- `result`: PASS / FAIL / RETEST. RETEST 는 판정을 못 한 경우(라벨 못 읽음 `no_id`, 기판 없음 `no_board`, 조명 이상 `light_check`, 카메라 `camera`, 오류 `error:...`) → 다시 넣어 검사.
- `reasons`: FAIL 이면 불량 부품 이름 목록(`rois.json` 의 이름, 칩 들뜸은 `chip_lifted`), RETEST 면 이유.
- `scores`: 부품별 [점수, 임계값]. 점수 < 임계값이면 불량.
- **사진:** 검사대 PC 에 저장된다. 관제가 보려면 검사대에서 사진 폴더를 웹으로 열어 두고, 설정 `image_base_url` 에 주소를 넣으면 메시지에 `*_url` 이 붙는다.
  (2026-12-17 변경) `http.server` 를 그대로 쓰면 폴더 목록과 `results.csv` 까지 보여서 쓰지 않는다. 전용 사진 서버(포트 8000)를 팀원이 만든다: `이미지서버_설계.md`.
  `station_config.json`: `"image_base_url": "http://192.168.0.7:8000/"`
- DB 는 관제PC 만 쓴다(검사대는 자기 `station_data/results.csv` 에만 기록).

관제·로봇암 없이 ROS2 시험 (다른 터미널, 같은 PC 에서도 됨):

```bash
ros2 topic echo /inspection/result
ros2 topic pub --once /inspection/trigger std_msgs/msg/String "{data: '{\"source\": \"arm\"}'}"
ros2 topic pub --once /inspection/ack std_msgs/msg/String "{data: '{\"msg_id\": \"<받은 msg_id>\"}'}"
```

## 7. 남은 일·알려진 문제

1. **ROS2 연결 첫 실행** (`"link": "ros2"`) → 위 시험 명령으로 result·ack·trigger·done 확인. 코드가 실행된 적이 없어 고칠 곳이 나올 수 있다.
2. **관제 담당과 6절 확정**: 토픽 이름, 필드, ACK 방식, `ROS_DOMAIN_ID`.
3. **로봇암 담당과**: trigger 를 "놓고 팔이 완전히 빠진 뒤" 보내기, done 을 받은 뒤 꺼내기.
4. 카메라 고정부: 헐거워서 밀리면 지그 자리와 어긋나 모든 부품이 NG 로 나온다(12/9 에 8mm 밀려 전부 FAIL). 단단히 고정한 뒤 `j` 와 bank.
5. ICSP 핀 정상 오검출: 기판 면 기준으로 펼 때 높이 솟은 핀 윗부분이 옆으로 늘어나 보임(시차). 화면 가장자리일수록 큼. 카메라를 기판 중앙 위에 고정하면 줄어든다.
6. 조명이 너무 밝아 `b1`(255 중 1) 에 걸려 있다. 확산판을 제대로 달면 중간 밝기로 세밀하게 맞출 수 있다. 밝기 확인 범위 `board_gray_range`(35~110) 도 새 조명에서 다시 본다.
7. 라벨을 조명 꺼진 상태에서 읽을 수 있는지 미확인. 안 되면 아주 약한 대기 조명을 두거나 이 기능을 끈다(`"light_on_id": false`).
8. 칩을 살짝만 든 경우(정상 범위 안)는 못 잡는다. 역삽(칩 방향)은 검사 항목에서 빠져 있다(저각 조명 필요).
9. 지금 리눅스로 옮기며 고친 것: CSV 의 윈도우 경로(`shots\...`)를 리눅스에서 열 수 있게 함(`parts_inspect.fix_path`), 리눅스 Qt 방향키 코드 추가, `--keys`, 결과 메시지에 사진 URL.

## 8. Claude 와 이어서 작업할 때

- 리눅스에서 Claude Code 를 `~/pcb_testing` 에서 열면 `CLAUDE.md` 를 읽고 이어간다. 이 문서도 읽게 하면 된다.
- 사용자 선호(윈도우 PC 의 Claude 메모리에 있던 것, 리눅스로는 옮겨지지 않음):
  - **답변은 한국어로.**
  - 촬영·bank 같은 실행은 사용자가 직접 하고 출력만 보낸다. Claude 는 같은 명령을 다시 돌리지 말고 출력을 분석한다.
  - 임계값을 결과에 맞춰 내리는 식의 "임의 조작"은 하지 않는다. 원인을 먼저 찾는다.
