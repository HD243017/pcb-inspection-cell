# PCB 검사 셀 (셀 PC)

Arduino UNO 기판을 웹캠 1대로 검사해 PASS/FAIL을 판정하고, 결과를 관제 PC로 보내는 **셀 PC** 프로그램이다.
셀 PC는 Ubuntu 22.04 + ROS2 Humble이고, 관제 PC는 Windows에서 rosbridge 웹소켓으로 붙는다.

> **팀원·AI가 작업을 시작하기 전에 [TEAM_AI.md](TEAM_AI.md)를 먼저 읽는다.** 파트별 담당, 파트 사이의 약속(규격), 요청 게시판, 브랜치·PR 규칙이 있다.

## 폴더: 어디서 도는 무엇인가

```
pcb_testing/
├─ inspection/          ★ 검사대 — 셀 PC, 카메라·조명(아두이노)          담당: 검사대·UI
│   ├─ main.py              실행 시작점(화면). 키보드만으로 조작
│   ├─ station_core.py      검사 순서: 라벨 인식 → 조명 → 촬영 → 판정 → 저장 → 전송
│   ├─ checks.py            판정 → 관제로 보낼 검사 항목 12개
│   ├─ vision/              판정 알고리즘 (desk_inspect, parts_inspect, uno_cam_probe=카메라 열기·실측)
│   ├─ config/              station_config.json, rois.json, roi_ref.png, jig_<조건>.json, 카메라 보정
│   ├─ banks/               정상 보드 기준 묶음 bank_<조건>/ (git 제외)
│   └─ firmware/station_light/   아두이노 조명 스케치
├─ cell_link/           ★ 관제 통신 — 셀 PC → 관제 PC (ROS2 + rosbridge 9090)
│   ├─ station_link.py      결과·상태 발행, ACK 받기, outbox 재전송, 비상 정지 받기
│   └─ ros2_ws/src/pcb_interfaces/   메시지 정의 .msg 4개
├─ photo_server/        ★ 사진 서버 — 셀 PC → 관제 브라우저 (포트 8000, /<날짜>/<파일>)   담당: 사진 서버 팀원
├─ control_web/         ★ 관제 — 관제 PC(Windows) Flask·웹·DB (결과 DB 저장 후 ACK)   담당: 관제 팀원
├─ sim/                 관제 연결 시험 — 검사대 없이 결과 흉내 (cell_sim, fms_mock, ws_client_check)
├─ data/                실행하면 쌓이는 것: 결과·사진·기록 (git 제외, data/README.md)
├─ dev_tools/           개발 때 쓴 실험·측정·분석 스크립트 (운용에는 안 씀)
├─ hardware/            캐리어·지그 3D 도면
├─ docs/                설계·통신 명세·인수인계 (docs/관제/ = 관제와 주고받은 문서)
├─ archive/             옛 zip, 옛 설치 스크립트, 윈도우 카메라 설정 (git 제외)
├─ paths.py             폴더 위치를 한 곳에서 정함 (어느 폴더에서 실행해도 같게)
├─ env.sh               source 하면 ROS2 + pcb_interfaces + venv + 도메인 44
├─ start_cell.sh        한 번에 켜기: rosbridge + 검사대
├─ setup_pc.sh          새 셀 PC 설치
└─ TEAM_AI.md           팀원·AI 작업 게시판 (담당, 규격, 요청)
```

로봇암과 상단 카메라는 나중에 최상위에 `arm/`, `topcam/`으로 더한다. 개인 작업 기록(`CLAUDE.md`)과 주간업무보고는 저장소에 올리지 않는다.

## 처음 설치 (새 PC)

```bash
cd ~/Desktop/pcb_testing && bash setup_pc.sh
```

설치가 끝나면 로그아웃했다가 다시 로그인한다(시리얼·카메라 권한).

## 실행

```bash
cd ~/Desktop/pcb_testing && bash start_cell.sh
```

- rosbridge(`ws://<셀IP>:9090`)를 켜고 검사대 화면을 띄운다. 기판을 지그에 넣으면 라벨을 읽고 1초 뒤 자동으로 검사한다.
- 화면 없이 실행하려면 `--headless`, rosbridge 없이 실행하려면 `--no-bridge`를 붙인다.
- 화면 키와 설정은 [docs/STATION.md](docs/STATION.md)를 본다.
- 켜는 순서, 전송 확인, 관제와 함께 시험하는 순서, 문제 해결: [docs/실행방법.md](docs/실행방법.md)
- 관제(웹 UI)에 부탁할 일: [docs/관제/셀_요청_20261218.md](docs/관제/셀_요청_20261218.md)

## 관제와 주고받는 것 (요약)

| 방향 | 토픽 | 형식 |
| --- | --- | --- |
| 셀 → 관제 | `/inspection/state` | `pcb_interfaces/InspectionState` (1 Hz + 단계마다) |
| 셀 → 관제 | `/inspection/result` | `pcb_interfaces/InspectionResult` (PASS/FAIL, ACK가 올 때까지 재전송) |
| 셀 → 관제 | `/cell/status`, `/cell/event` | `std_msgs/String` JSON |
| 관제 → 셀 | `/inspection/ack` | `std_msgs/String` (`data` = `msg_id`, DB 저장 후) |
| 관제 → 셀 | `/emergency_stop` | `std_msgs/Bool` (reliable, transient_local) |

- 관제 PC는 ROS2 없이 rosbridge가 바꿔 준 JSON으로 받는다.
- 결과는 관제가 **DB에 저장한 뒤 ACK를 보내야** 끝난다. 그 전에는 셀이 같은 `msg_id`로 다시 보내고, 관제는 `msg_id`로 한 번만 저장한다.
- 사진은 지금 보내지 않는다. 결과에 사진 위치(`image_file`)만 담고, 사진 서버가 생기면 이 값이 URL로 바뀐다.
- 자세한 내용: [docs/CELL_PROTOCOL_v2.md](docs/CELL_PROTOCOL_v2.md)

## 검사대 없이 관제 연결 시험

```bash
cd ~/Desktop/pcb_testing && bash sim/start_rosbridge.sh
```

```bash
cd ~/Desktop/pcb_testing && source env.sh && python sim/cell_sim.py --cases 0 --once
```

- `sim/data/`는 실제 사진 18건을 검사 코드로 판정한 결과다. 가짜 불량이 섞여 있고 `station_id`는 `INS-SIM`이다.
- 이 PC에서 관제를 흉내 내려면 `python sim/fms_mock.py`를 쓴다.

## 개발 도구 (vision)

```bash
cd ~/Desktop/pcb_testing && source env.sh && python inspection/vision/desk_inspect.py live 0 --light station1
```

- 촬영 원본은 `data/shots/`, 기록은 `data/desk_results.csv`에 남는다.
- bank: `python inspection/vision/parts_inspect.py bank --light <조건>`
- 평가: `python inspection/vision/parts_inspect.py eval --light <조건>`. 결과는 `data/eval/`에 남는다.
