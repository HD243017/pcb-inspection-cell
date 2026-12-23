# 검사대 운용 프로그램 (station)

- 처음 작성 2026-12-09.
- **2026-12-17 개정:** 폴더 정리, 관제 통신 v2(`pcb_interfaces`), 라벨을 읽고 1초 뒤 자동 검사.
- 검사 알고리즘(`inspection/vision/parts_inspect.py`)을 실제 운용 흐름으로 묶은 프로그램이다.
- 통신 형식은 [CELL_PROTOCOL_v2.md](CELL_PROTOCOL_v2.md)를 따른다.

## 파일

| 파일 | 역할 |
| --- | --- |
| `inspection/main.py` | 화면(BIOS 스타일, 키보드만). 본체를 불러서 그리기만 한다 (옛 `station_ui.py`) |
| `inspection/station_core.py` | 본체. 카메라, 조명(시리얼), 자동 시작, 검사, 저장, 상태. 화면 없이도 돈다 |
| `inspection/checks.py` | 판정 결과 → 관제로 보낼 검사 항목 12개 |
| `cell_link/station_link.py` | 통신. `ros2`(rosbridge로 관제와 연결) / `offline` |
| `cell_link/ros2_ws/src/pcb_interfaces/` | 메시지 정의 `.msg` 4개 |
| `inspection/config/station_config.json` | 설정 (아래 표) |
| `data/station_data/` | 결과. 날짜 폴더에 사진, `results.csv`, 아직 ACK를 못 받은 결과 `outbox.jsonl` |

## 실행

```bash
cd ~/Desktop/pcb_testing && bash start_cell.sh
```

- `start_cell.sh`는 rosbridge(9090)를 켜고 검사대 화면을 띄운다. 화면을 끄면 rosbridge도 같이 꺼진다.
- `--headless`: 화면 없이 실행한다. Enter로 검사하고, `q` Enter로 끝낸다.
- `--no-bridge`: rosbridge 없이 검사대만 켠다.
- 카메라 없이 시험하려면 설정의 `"camera"`를 `"replay:shots/20261215_122750/*_raw.png"`로 바꾼다. 경로는 `data/` 기준이다. 이 모드에서는 라벨 감시와 자동 시작이 꺼지므로 Space로 시작한다.

## 설정 (`inspection/config/station_config.json`)

| 키 | 지금 값 | 뜻 |
| --- | --- | --- |
| `station_id` | `INS-01` | `msg_id` 앞부분, 관제 DB `station_id` |
| `light` | `station1` | 조건 이름. 지그 자리 `inspection/config/jig_<light>.json` |
| `bank` | `jigcase` | 정상 기준 묶음 `inspection/banks/bank_<bank>`. 비우면 `light`와 같은 이름을 쓴다 |
| `trigger_mode` | `id` | `id`: 라벨을 읽고 자동 검사 / `arm`: 로봇암 신호(나중) / `manual`: Space만 |
| `auto_start_delay_s` | 1.0 | 라벨이 보인 뒤 검사까지 기다리는 시간(손을 뺄 시간) |
| `retest_limit` | 2 | 같은 기판이 연속 이만큼 RETEST면 자동 재검사를 멈추고 `RETEST_LIMIT`로 작업자를 부른다 |
| `link` | `ros2` | `ros2` / `offline`. ROS2를 못 쓰면 자동으로 `offline`이 되고, 결과는 outbox에 쌓인다 |
| `ack_timeout_s` | 5.0 | ACK가 없으면 다시 보내는 간격(초). **0이면 다시 보내지 않는다**(관제 DB가 없을 때 시험용) |
| `outbox_max` | 2000 | ACK를 기다리는 결과 최대 수(12/21 관제 요청으로 200 -> 2000, 파일 약 4MB). 넘치면 오래된 것부터 재전송을 멈추고 `OUTBOX_FULL` |
| `view_jpeg_quality` | (없음 = 75) | 판정 그림 `_parts.jpg`(관제가 보는 사진) JPEG 품질. 75 = 약 180KB (관제 요청 200KB 이하, 기본 95 는 약 430KB) |
| `resend_rounds` | 3 | 결과는 **한 건씩** 보낸다(관제 제안 12/21): 오래된 것부터, ACK 가 오면 바로 다음 건, `ack_timeout_s` 안에 ACK 가 없으면 같은 건 다시, 이 횟수만큼 보내도 없으면 맨 뒤로 미룸(지우지 않음). 늦게 온 ACK 도 받는다 |
| `image_base_url` | `http://192.168.0.7:8000` | 12/22부터 전체 URL 로 보냄(관제 DB 에 이 주소가 저장되므로 셀 PC IP 가 바뀌면 지난 사진이 안 열린다 → IP 고정). 비워 두면 `image_file`은 사진 서버 기준 경로 `<날짜>/<파일>`(관제가 `http://<셀 IP>:8000/`을 붙임, 12/21 관제와 맞춤). 값을 넣으면 그 뒤에 붙인 전체 URL |
| `light_on_id` | `true` | 라벨을 읽으면 조명 켜기 (자동 시작도 이것을 쓴다) |
| `id_check_hz`, `id_on_frames`, `id_off_frames` | 4, 2, 6 | 라벨 감시: 초당 4번 읽고, 2번 연속이면 "있음", 6번 연속(약 1.5초) 없으면 "뺌" |
| `led_on`, `led_off`, `led_keepalive_s` | `b1`, `0`, 3.0 | 아두이노 명령. 아두이노는 10초 동안 명령이 없으면 스스로 끄므로 3초마다 다시 보낸다 |
| `serial_port` | `/dev/serial/by-id/usb-Arduino*` | 아두이노 포트. `*` 가 있으면 찾아서 쓴다. by-id 이름은 USB 를 다시 꽂아도 그대로다(`/dev/ttyACM0` 은 바뀔 수 있음) |
| `eject_mode` | `none` | 판정 뒤 기판 배출. `none`: 배출 장치 없음, 바로 `/inspection/done`. 서보 배출 장치가 생기면 `servo` 를 만든다(아직 없음, 쓰면 `EJECT_FAIL`) |
| `board_gray_range` | 35~110 | 지그 안 평균 밝기 범위. 밖이면 RETEST(`light_check`) |
| `print_link` | (없음 = `true`) | 보내는 상태·결과(12개 항목 점수)·이벤트·ACK·재전송을 터미널에 `[link]` 로 찍는다(임시 확인용). `false` 면 끔 |

> **임시 설정 (2026-12-17):** `light`는 `station1`(12/15 리눅스에서 저장한 지그 자리)이고, `bank`는 `jigcase`(12/8 윈도우 시절)다.
> - 12/15 사진으로 시험하면 PCB-06의 12개 항목이 모두 OK였다(ECC 0.90).
> - 그러나 12/17에 검사대를 다시 가져오면서 기판이 지그 자리보다 약 6mm(123px) 아래로 옮겨졌다. 지금 실물로 검사하면 모든 항목이 NG(ECC 0.3)로 나온다.
> - 새 지그가 오면 카메라 설정(`w`), 지그 자리(`j`), bank를 다시 만들고 `light`와 `bank`를 같은 새 조건 이름으로 바꾼다.

## 키 (화면)

| 키 | 동작 |
| --- | --- |
| Space | 검사 시작(수동). **비상 정지가 해제된 뒤에는 첫 Space가 "다시 시작"** 이고, 검사는 하지 않는다 |
| ← → 또는 1~4 | 화면: Main / Results / Files / System |
| ↑ ↓ PgUp PgDn Home End | 목록에서 고르기 |
| Tab | 그림 종류: 판정 → 이상지도 → 원본 |
| Enter | 그림 크게 보기(← → 이전·다음, Esc 돌아가기). Files에서는 폴더 들어가기 |
| Backspace | Files: 상위 폴더 |
| O | Files: 지금 폴더를 파일 탐색기로 열기 |
| L / K | 조명 켜기 / 끄기 |
| F | 전체화면 ↔ 창 |
| R | System: bank·지그·ROI 다시 읽기 |
| P | Main 오른쪽에 카메라 미리보기 + 지그 모양 켜기/끄기 |
| C | **카메라 맞추기:** 전체 화면 미리보기 위에 저장된 지그 자리(노란 사각형, 빨간 모서리 = USB 쪽)와 기준 기판(반투명)을 겹쳐 보여 준다. 아래 줄에 지그 안 파란 비율. Tab 겹친 기판 켜기/끄기, C·Esc 돌아가기 |
| Q → Y | 끝내기 |

## 검사 흐름 (`trigger_mode: id`)

1. **라벨 감시:** 대기 중에 초당 4번 라벨(ArUco)을 읽는다. 2번 연속 읽히면 기판이 들어온 것으로 보고 조명을 켠다.
2. **자동 시작:** 라벨이 보이고 1초(`auto_start_delay_s`)가 지나면 **한 번** 검사한다.
   - 같은 기판은 빼고(약 1.5초 동안 라벨이 안 보임) 다시 넣기 전까지 다시 검사하지 않는다.
   - 기판이 그대로 있다는 가정이다. 1초 안에 라벨 위치가 크게 바뀌는지는 보지 않는다.
3. **검사 한 번:** `/inspection/state`의 `progress`가 단계마다 바뀐다.

   | progress | 단계 |
   | --- | --- |
   | 10 | 조명 켬. 이미 켜져 있으면 바로 다음 단계 |
   | 30 | 촬영. 조명을 켠 뒤 들어온 새 프레임만 쓴다 |
   | 60 | 기판 확인. 지그 안 파란 비율과 밝기를 보고 정렬한다 |
   | 100 | 판정. 부품 12개 |

4. **결과**
   - **PASS / FAIL:** 판정 그림(`_parts.jpg`)을 먼저 저장하고(결과의 `image_file`), 원본 `_raw.png`·이상 지도 `_anom.jpg` 는 뒤에서 차례로 쓴다(원본 PNG 약 140ms 를 기다리지 않게). 모두 다 쓴 뒤 이름을 바꾸는 방식이다. 그다음 `results.csv`에 기록하고, `/inspection/state`를 `DONE`으로, `/inspection/result`를 1건 보낸다. ACK가 올 때까지 다시 보낸다.
   - **RETEST:** 결과는 보내지 않는다. `/inspection/state`를 `RETEST`로 바꾸고 `detail`에 이유를 넣는다. `/cell/event`도 보낸다.
     - 자동 시작이었으면 같은 기판을 1초 뒤 한 번 더 검사한다.
     - `retest_limit`(2)번 연속이면 `RETEST_LIMIT`(error)로 작업자를 부른다.
5. **조명 끄기:** 기판이 지그에 있으면 켜 두고, 기판을 빼면 라벨 감시가 끈다. 수동 검사(라벨을 안 읽은 상태)면 검사 직후에 끈다.
6. **배출 → 로봇암:** PASS/FAIL 은 결과를 관제에 보낸 **다음** 배출(`eject_mode`)을 하고, 배출이 끝나면 `/inspection/done`(JSON, `ejected`: `none`/`ok`)을 보낸다. 배출이 실패하면 `/inspection/done` 을 보내지 않고 `EJECT_FAIL`(error, wait_operator)로 작업자를 부른다(로봇암이 걸린 기판을 집으러 오지 않게). RETEST·비상 정지는 배출 없이 `/inspection/done`(`ejected: none`)만 보낸다. 지금은 받는 노드가 없다.
7. **조명 확인:** 아두이노 명령마다 응답 `LIGHT n` 을 읽어 값이 맞는지 확인한다(응답 약 4ms). 응답이 없거나 다르면 조명 상태를 모르는 것으로 보고 `LIGHT_FAIL` 경고 후 그대로 찍는다. 포트를 열면 아두이노가 리셋되므로 고정 2초 대신 `READY`(약 1.5초)를 기다린다.

### RETEST 이유와 이벤트 코드

| `detail` | 뜻 | `/cell/event` |
| --- | --- | --- |
| `no_id` | 라벨을 못 읽음 | `NO_ID` (warn) |
| `no_board` | 지그에 기판 없음 (파란 비율 < 0.20) | `NO_BOARD` (warn) |
| `light_check` | 밝기가 범위 밖 | `LIGHT_FAIL` (error) |
| `camera` | 카메라 프레임 없음 | `CAM_LOST` (error) |
| `no_bank` | bank 없음, 판정할 수 없음 | `NO_BANK` (error) |
| `error` | 검사 중 예외 | `INSPECT_ERROR` (error) |
| `replace_board` 등 | 기판 외곽이 맞지 않음(지그 없는 모드) | `RETEST` (warn) |

### 비상 정지 (`/emergency_stop`, Bool)

| 순서 | 셀 동작 |
| --- | --- |
| `true` 받음 | 진행 중인 검사를 다음 단계 경계에서 멈춘다. 조명을 끈다. **결과를 보내지 않는다.** 상태 `ERROR`(`detail` `estop`), 이벤트 `ESTOP`(error). 셀 CSV에는 RETEST(`estop`)로 남는다 |
| 정지 중 | 시작 신호(자동, Space, 로봇암)를 모두 무시한다 |
| `false` 받음 | 바로 움직이지 않는다. "Space로 다시 시작"을 안내한다 |
| 작업자가 Space | 정지를 풀고 `IDLE`이 된다. 기판이 지그에 있으면 1초 뒤 **처음부터 다시** 자동 검사한다 |

## 안전 원칙 (다른 장치가 없어도 진행)

| 없는 것 | 동작 |
| --- | --- |
| 시리얼(LED) | 경고(`LIGHT_FAIL`) 한 번 남기고 촬영한다. 밝기 확인이 실제 조명 상태를 판단한다. 5초마다 다시 연결한다 |
| 관제·rosbridge | 결과는 `outbox.jsonl`에 쌓인다. 연결되면 보내고, 프로그램을 다시 켜도 이어서 보낸다 |
| ROS2·`pcb_interfaces` | `offline`으로 계속 돈다(화면 Link 칸에 이유가 표시된다) |
| 카메라 | 2초마다 다시 연결한다. 그동안 검사는 RETEST(`camera`) |
| bank | 모든 검사가 RETEST(`no_bank`) |
| 검사 중 예외 | RETEST(`error:...`)로 기록하고 계속 동작한다 |

## 시험 기록 (2026-12-17, 이 PC 안, 다른 ROS 도메인)

| 시험 | 결과 |
| --- | --- |
| 저장 사진(replay)으로 수동 검사 3건 | PASS 3건. state 10→30→60→100, result 3건, ACK 3건, outbox 0 |
| 비상 정지 | 정지 중 Space 무시. 해제 후 첫 Space는 다시 시작만 하고, 다음 Space로 검사 |
| bank 없음 | RETEST(`no_bank`), 결과 안 보냄, `NO_BANK` 이벤트 |
| ACK 없음 (2초) | 같은 `msg_id`로 2~3초마다 재전송. 받는 쪽은 1건만 저장 |
| 껐다 켜기 | outbox의 1건을 이어서 보내고 ACK를 받아 비움 |
| ROS2 없이 실행 | `offline`으로 계속 |
| 실제 카메라 + 아두이노 | PCB-06 라벨 인식 → 조명 켬 → 1초 뒤 자동 검사(약 2초). 지그 자리가 어긋나 판정은 모두 NG(위 임시 설정 참고) |
