# 검사 셀 ↔ 관제 통신 명세 (통합본)

- **작성**: 2026-12-17, 검사 셀 담당
- **합친 문서**: `CELL_PROTOCOL.md`(셀 담당, 12/15)와 `검사대_웹_토픽.md`(웹 관제 담당, 12/17 수정)
- **원칙**: 두 문서가 겹치는 부분은 **웹 관제 문서에 맞췄다.** 웹 문서에 없는 셀 운영 메시지(하역·적재·셀 상태·이벤트)는 셀 문서 내용을 남겼다. 바꾼 이유는 각 절의 "바뀐 점"과 [9절](#9-두-문서에서-뺀-것과-이유)에 적었다.
- **상태**: 제안. [10절](#10-정할-것)을 정하면 확정한다.

---

## 1. 구성

```
                       ┌──────────── 셀 PC (Ubuntu 22.04, ROS2 Humble) ────────────┐
                       │  검사 노드 ── USB: 검사 카메라, 아두이노(조명, 시리얼)      │
                       │  상단 카메라 노드 ── USB: 상단 카메라                      │
                       │  로봇암 노드 ── USB: 로봇암                                │
                       │  셀 관리 노드 (셀 안 메시지를 묶어 관제로 보냄)             │
                       │  rosbridge (9090) ─────────────웹소켓────────────────────┼──► 관제 PC (웹 화면·DB)
                       └───────────────────────────────────────────────────────────┘          │
                                                                                     ROS2 (도메인 44)
                                                                                              ▼
                                                                                          터틀봇
```

- **셀 PC** = 로봇암, 검사대(카메라·조명), 상단 카메라가 USB로 직접 붙은 PC다. 셀 안의 자리·좌표·순서·재시도는 셀이 알아서 처리한다.
- **관제 PC**는 자기가 판단할 것(터틀봇 출발·호출, 무엇을 실어 보낼지, 인터락)과 DB에 남길 것만 받는다.
- **웹은 셀 PC의 rosbridge(9090)에 바로 연결**한다(웹 문서 0절). 터틀봇 PC가 꺼져도 셀 화면은 동작한다.
  - 그래서 메시지 패키지(`pcb_interfaces`)는 **셀 PC에만 있으면 된다.** 관제 PC에는 아무것도 설치하지 않는다.
- `ROS_DOMAIN_ID=44`(터틀봇과 같음). 셀 안 노드끼리는 같은 PC라 번호와 상관없이 통하지만, 팀 전체를 같은 번호로 맞춘다.
- 셀 안의 통신과 셀 → 관제 통신을 섞지 않는다. 관제·웹 담당은 [2절](#2-토픽-목록)의 "관제와 주고받음" 토픽만 맞추면 된다.
- 어느 쪽이 꺼져 있어도 셀은 멈추지 않는다. 관제로 못 보낸 결과는 셀에 쌓아 두었다가 연결되면 보낸다([5절](#5-결과-전달-보장-ack)).

> **바뀐 점**: 셀 문서는 관제 PC와 DDS로 직접 통신하는 것을 전제했다. 웹 문서대로 셀 PC에 rosbridge를 띄우면 관제 PC에 메시지 패키지를 설치할 필요가 없어서, 웹 문서가 먼저 제안한 **커스텀 메시지**를 검사 토픽에 쓴다(3절).

---

## 2. 토픽 목록

### 관제와 주고받음

| 방향 | 토픽 | 형식 | 언제 | QoS | 받는 쪽 |
| --- | --- | --- | --- | --- | --- |
| 셀 → 관제 | `/inspection/state` | `pcb_interfaces/InspectionState` | 1 Hz + 상태가 바뀔 때 | 기본 | 웹: 현재 판정, 검사대 카드 |
| 셀 → 관제 | `/inspection/image` | `pcb_interfaces/InspectionImage` | 기판 1장마다 한 번 | 기본 | 웹: 검사 사진 |
| 셀 → 관제 | `/inspection/result` | `pcb_interfaces/InspectionResult` | 판정이 끝나면 한 번 (ACK 없으면 재전송) | **reliable** | 웹·DB: 이력, 양품률 |
| 관제 → 셀 | `/inspection/ack` | `std_msgs/String` (`msg_id`) | `result` 를 DB에 저장했을 때 | reliable | 셀 |
| 셀 → 관제 | `/cell/status` | `std_msgs/String` (JSON `CELL_STATUS`) | 1~2초마다 | 기본 | 관제: 셀 장치 상태 |
| 셀 → 관제 | `/cell/event` | `std_msgs/String` (JSON `CELL_EVENT`) | warn·error 가 생길 때 | reliable | 관제: 경고 목록 |
| 셀 → 관제 | `/cell/unload_done` | `std_msgs/String` (JSON) | 하역이 끝났을 때 | reliable | 관제(FMS) |
| 셀 → 관제 | `/cell/load_done` | `std_msgs/String` (JSON) | 적재가 끝났을 때 | reliable | 관제(FMS) |
| 관제 → 셀 | `/fms/unload_req` | `std_msgs/String` (JSON) | 터틀봇이 셀에 도착했을 때 | reliable | 셀 |
| 관제 → 셀 | `/fms/load_req` | `std_msgs/String` (JSON) | 실어 보낼 것이 있을 때 | reliable | 셀 |
| 관제 → 전체 | `/emergency_stop` | `std_msgs/Bool` | 비상 정지·해제 | reliable, `transient_local` | 셀(구독만) |

- 검사 토픽은 모두 `/inspection/`으로 시작한다(웹 문서 1절). 셀 운영 토픽은 `/cell/`, 관제 명령은 `/fms/`로 시작해서 터틀봇 토픽과 겹치지 않는다.
- 하역·적재 4개 토픽은 웹 문서에 없던 것이다. **관제(FMS) 로직을 맡은 사람과 따로 확인이 필요하다.** 관제가 웹만 있으면 이 토픽들도 같은 rosbridge로 주고받으면 된다.

### 셀 안에서만 (관제로 안 나감)

| 메시지 | 토픽 | 방향 | 내용 |
| --- | --- | --- | --- |
| `INS_READY` | `/inspection/trigger` | 로봇암 → 검사대 | 기판을 지그에 놓고 팔이 빠졌음 = 검사 시작 |
| `INS_DONE` | `/inspection/done` | 검사대 → 로봇암 | 검사 끝, 꺼내도 됨. 결과(PASS/FAIL/**RETEST**) 포함. PASS/FAIL 은 배출 장치가 기판을 밀어낸 **뒤**에 보낸다(`ejected`: `none` 장치 없음 / `ok`) |
| `PLACED` | (정할 것) | 로봇암 → 상단 카메라 | 테이블에 내려놓았음 → ID·위치·방향 읽기 |
| `SLOT_STATE` | (정할 것) | 상단 카메라 → 로봇암·작업자 화면 | 자리별 ID, 위치·방향, 상태(대기/검사 중/PASS/FAIL/RETEST) |
| 다음 기판 좌표 | (정할 것) | 상단 카메라 → 로봇암 | 집을 위치 |
| 조명 | 시리얼 | 검사대 → 아두이노 | `b1` 켜기, `0` 끄기 |

> **바뀐 점**: 웹 문서에는 "로봇암이 `/inspection/result`를 받아 분류한다"고 되어 있다. 로봇암은 이제 같은 셀 PC에 붙으므로 **셀 안 토픽 `/inspection/done`으로 받는다.** 이유: ① RETEST는 `/inspection/result`로 나가지 않는다(4-3절). 로봇암은 RETEST를 알아야 기판을 따로 둔다. ② `/inspection/result`는 ACK가 없으면 재전송하므로, 로봇암이 구독하면 같은 기판을 두 번 분류할 수 있다.

---

## 3. 메시지 형식 (`pcb_interfaces`, 셀 PC에만 설치)

웹 문서 2절의 정의를 그대로 쓰고, 필요한 필드만 **뒤에 덧붙였다**(`# 추가`). 웹은 모르는 필드를 쓰지 않으면 그만이라 웹 코드에는 영향이 없다.

```
# CheckItem.msg  (검사 항목 하나)
string name              # 화면에 보일 이름 (4-2절 표). 예: "메인 칩"
string result            # PENDING / OK / NG
string key               # 추가: 내부 이름 (rois.json). 예: "atmega328p"
float32 score            # 추가: 점수. 점수 < 기준이면 NG
float32 threshold        # 추가: 기준값
```

```
# InspectionState.msg  (1 Hz + 상태가 바뀔 때)
std_msgs/Header header
string product_id        # 지그 안 기판 ID. 모르면 ""
string state             # IDLE / INSPECTING / DONE / RETEST / ERROR   (RETEST 는 추가 요청, 4-3절)
uint8  progress          # 0~100
CheckItem[] checks
string detail            # 추가: RETEST·ERROR 이유 한 줄. 예: "no_id", "camera"
```

```
# InspectionImage.msg  (기판 1장마다 한 번)
std_msgs/Header header
string product_id
sensor_msgs/CompressedImage image    # JPEG, 가로 640px
string msg_id            # 추가: 같은 검사의 InspectionResult.msg_id (사진과 결과 짝 맞추기)
```

```
# InspectionResult.msg  (판정이 끝나면 한 번)
std_msgs/Header header
string product_id
string verdict           # PASS / FAIL
CheckItem[] checks
float32 duration_s       # 검사에 걸린 시간 (초)
string msg_id            # 추가: 검사 1건의 고유 번호. ACK·중복 저장 방지에 사용 (5절)
string station_id        # 추가: "INS-01". 셀이 늘어날 때 구분
string image_file        # 추가: 셀 PC 에 저장된 원본 판정 사진 경로 (추적용)
```

실제 출력 예 (`ros2 topic echo /inspection/result --once` 를 줄인 모양):

```yaml
header: {stamp: {sec: 1797485564, nanosec: 48000000}, frame_id: ''}
product_id: PCB-06
verdict: FAIL
checks:
- {name: 메인 칩, result: OK, key: atmega328p, score: 0.97, threshold: 0.87}
- {name: ICSP(메인), result: NG, key: icsp_main, score: 0.70, threshold: 0.77}
- ...
duration_s: 2.58
msg_id: INS-01-20261217-143244-048
station_id: INS-01
image_file: 20261217/143244_PCB-06_FAIL_parts.jpg      # 사진 서버 기준 경로. 관제가 http://<셀 IP>:8000/ 을 앞에 붙인다(12/21)
```

셀 운영 메시지(`/cell/*`, `/fms/*`)는 셀 문서대로 `std_msgs/String` 에 JSON 을 담는다([7절](#7-셀-운영-메시지-json)). 아직 내용이 바뀌는 중이라, 다시 빌드할 필요가 없는 JSON 이 낫다.

---

## 4. 값 규칙

### 4-1. 기본

- 상태·판정 값은 **영어 대문자**. 한국어로 바꾸는 것은 웹이 한다(웹 문서와 같음).
- 시각은 `header.stamp`(유닉스 시간). 셀 PC 시계는 NTP 로 맞춰져 있다(`System clock synchronized: yes`).

### 4-2. 검사 항목 (12개)

웹 화면 예시의 4개(납땜 상태, 부품 누락, 부품 정렬, 이물질)는 **지금 검사하지 않는 항목이 섞여 있어** 실제 항목으로 바꾼다. 모두 "부품 누락·가림" 검사이고, 마지막 하나만 칩 들뜸이다.

| `key` | `name` (화면) | 무엇을 보나 |
| --- | --- | --- |
| `atmega328p` | 메인 칩 | ATmega328P 있음 (DIP 소켓) |
| `chip_lifted` | 칩 들뜸 | 메인 칩이 소켓에서 들떴는지 (`score`=높이 mm, `threshold`=한계, **score > threshold 면 NG**) |
| `crystal_16mhz` | 크리스탈 | 16MHz 크리스탈 |
| `cap_left` | 콘덴서(왼쪽) | 47µF 전해 콘덴서 |
| `cap_right` | 콘덴서(오른쪽) | 47µF 전해 콘덴서 |
| `usb_chip_16u2` | USB 칩 | ATmega16U2 |
| `regulator` | 레귤레이터 | 5V 레귤레이터 |
| `fuse` | 퓨즈 | 폴리퓨즈 |
| `opamp` | OP앰프 | LMV358 |
| `reset_button` | 리셋 버튼 | |
| `icsp_16u2` | ICSP(USB칩) | 6핀 헤더 |
| `icsp_main` | ICSP(메인) | 6핀 헤더. 내부의 `icsp_main`(밝기)과 `icsp_main_pins`(핀 끝) 중 하나라도 NG 면 NG, 점수는 낮은 쪽 |

- `checks[].result` 는 `PENDING` → `OK`/`NG` 로 바뀐다. **`RUNNING` 은 쓰지 않는다.** 부품 판정은 약 1초 안에 모든 항목이 한꺼번에 끝나서 항목별 "검사 중"이 의미가 없다.
- `progress`: 10 조명 켬 → 30 촬영 → 60 기판 정렬 → 100 판정. 한 장 검사가 약 2.6초라 1 Hz 로는 중간 값이 안 보일 수 있어서, **단계가 바뀔 때마다 추가로 발행**한다.

### 4-3. 판정과 RETEST

| 판정 | 뜻 | `/inspection/result` | `/inspection/state` |
| --- | --- | --- | --- |
| `PASS` | 모든 항목 OK | 보냄 | `DONE` |
| `FAIL` | NG 항목 있음 | 보냄 | `DONE` |
| `RETEST` | **판정을 못 함**(라벨 못 읽음 `no_id`, 기판 없음 `no_board`, 조명 이상 `light_check`, 카메라 `camera`, 오류 `error:...`). 불량이 아님 | **안 보냄** | `RETEST` + `detail` |

- 웹 문서는 판정 값을 PASS/FAIL 둘로 정했다. RETEST 를 `result` 로 보내면 웹의 양품률·검사 수가 틀어지므로 **`result` 에는 PASS/FAIL 만 보낸다.** "판정 1건에 한 번만"(웹 문서 3절)과도 맞는다. RETEST 는 다시 검사해서 PASS/FAIL 이 나올 때 한 번만 보낸다.
- RETEST 는 `/inspection/state` 의 `RETEST` 상태와 `/cell/event`(`NO_ID` 등, warn)로 알린다. 셀 자체 기록(`station_data/results.csv`)에는 모두 남는다.
- **웹에 요청**: `state` 값에 `RETEST`(웹 표시 "재검사") 하나를 추가해 주세요. 어렵다면 `ERROR` + `detail` 로 보낸다.
- 같은 기판이 연속 N번(예: 2번) RETEST 면 더 돌리지 않고 `CELL_EVENT`(`RETEST_LIMIT`, `wait_operator`)로 작업자를 부른다.

### 4-4. 기판 ID

- 웹 문서는 "검사대가 `PCB-0001` 형식으로 ID를 만든다"고 했지만, **ID 는 만들지 않고 기판에 붙은 라벨(ArUco)을 읽는다.** 형식은 `PCB-00` ~ `PCB-49`(두 자리). 라벨이 기판에 붙어 있어서 검사 → 분류 → 운반이 이 ID 하나로 묶인다(웹 문서의 목적과 같음).
- 같은 기판을 재작업 후 다시 검사하면 **같은 `product_id` 가 또 온다(정상).** 검사 1건을 구분하는 고유 번호는 `msg_id`(`INS-01-YYYYMMDD-HHMMSS-mmm`)다. 셀을 다시 켜도 겹치지 않는다. **DB 는 `msg_id` 를 기본 키로** 하고, `product_id` 로 기판별 이력을 묶어 주세요.

### 4-5. 사진 (2026-12-17 변경)

- **사진은 토픽으로 보내지 않는다.** 셀 PC 에 저장하고, 결과의 `image_file` 에 위치만 담는다. 실무 방식(사진은 검사기 쪽, DB 에는 경로)이고, 관제가 꺼져 있던 동안의 사진도 나중에 볼 수 있다. 이유와 설계는 [이미지서버_설계.md](이미지서버_설계.md).
- `image_file` 값
  - 지금(사진 서버 전): `station_data/20261217/143244_PCB-06_FAIL_parts.jpg` (셀 PC `data/` 기준 경로, 추적용)
  - 사진 서버가 붙으면: `http://192.168.0.7:8000/20261217/143244_PCB-06_FAIL_parts.jpg` → 관제는 `<img src>` 에 그대로 쓰고, 404 면 "사진 없음(보관 기간 지남)"
- 판정 그림(`_parts.jpg`)은 기판을 정면으로 편 사진 위에 항목별 박스(OK/NG 색)가 그려진 것이다. 원본(`_raw.png`)과 이상 지도(`_anom.jpg`)는 이름의 접미사만 바꾸면 된다.
- `/inspection/image` 토픽과 `InspectionImage.msg` 는 시험 노드(`sim/cell_sim.py`)에만 남아 있다. 검사대는 보내지 않는다. 관제 화면이 URL 방식으로 바뀌면 메시지 정의에서도 뺀다.

---

## 5. 결과 전달 보장 (ACK)

웹 문서 3절은 "끊긴 동안의 결과는 웹이 못 받으므로 나중에 DB 저장으로 보완"이라고 했다. 셀 쪽에 그 보완 장치를 둔다.

1. 셀은 `InspectionResult` 를 보내고 `outbox.jsonl` 에 남긴다.
2. DB 에 저장하는 쪽(웹 백엔드 또는 관제)은 저장한 뒤 `/inspection/ack` 로 `msg_id` 를 보낸다 (`std_msgs/String`, `data` = `"INS-01-20261217-143244-048"`).
3. 셀은 ACK 를 받으면 outbox 에서 지운다. **5초 안에 ACK 가 없으면 같은 `msg_id` 로 다시 보낸다.** 연결이 끊겨 있으면 쌓아 두었다가 연결되면 순서대로 보낸다.
   - **한 건씩 보낸다 (12/21, 관제 제안 `control_web/docs/검사대_결과전송_제안_20261221.md`):** 오래된 것부터 한 건 → ACK 가 오면 바로 다음 건 → 5초 안에 ACK 가 없으면 같은 건 다시 → 3번(`resend_rounds`) 보내도 없으면 맨 뒤로 미루고 다음 건(지우지 않음). 지금 보내는 건이 아닌 늦은 ACK 도 받아서 지운다.
4. 받는 쪽은 **같은 `msg_id` 는 한 번만 저장·집계**한다. 이것으로 "같은 기판을 두 번 보내면 두 번 세어진다"(웹 문서 3절)는 문제가 없어진다.

- ACK 를 누가 보낼지(웹 / 관제 백엔드)는 [10절](#10-정할-것)에서 정한다. 웹은 rosbridge 로 발행할 수 있다.
- 셀 문서의 `/fms/ack` 는 웹 문서 규칙(`/inspection/` 시작)에 맞춰 `/inspection/ack` 로 바꿨다. 지금 검사대 코드와도 같은 이름이다.

---

## 6. 비상 정지 (`/emergency_stop`)

웹 문서 4절을 그대로 따른다.

| 값 | 셀 동작 |
| --- | --- |
| `true` (정지) | 로봇암 정지, 진행 중인 검사 중단, 조명 끄기, **결과를 발행하지 않음**. `CELL_EVENT`(`ESTOP`, error) |
| `false` (해제) | 바로 다시 시작하지 않고 대기. 작업자가 셀에서 다시 시작해야 움직인다 |

- 멈췄던 기판은 결과를 보내지 않았으므로, 다시 시작하면 **처음부터 다시 검사**한다. 결과는 한 번만 나간다.
- 웹 비상 정지는 보조 수단이다. 현장 물리 비상 정지가 항상 우선이다.

---

## 7. 셀 운영 메시지 (JSON)

웹 문서에 없는 부분이다. 셀 문서 내용을 유지하고, 필드 이름만 웹 문서 규칙에 맞췄다(`board_id` → `product_id`, 시각에 `stamp` 추가).

### 7-1. 메시지

| 메시지 | 토픽 | 언제 | 내용 |
| --- | --- | --- | --- |
| `UNLOAD_REQ` | `/fms/unload_req` | 터틀봇이 셀에 도착(정밀 주차 완료) | 터틀봇 이름, 실은 개수 |
| `UNLOAD_DONE` | `/cell/unload_done` | 하역이 끝났을 때 (더 내릴 것이 없음) | 내린 개수, 읽은 ID 목록, `arm_clear` |
| `LOAD_REQ` | `/fms/load_req` | 하역 보고를 받고, 실어 보낼 것이 있을 때 | 실을 ID 목록, 목적지 `dest`: `"ship"`(출하, PASS) / `"rework"`(재작업, FAIL) |
| `LOAD_DONE` | `/cell/load_done` | 적재가 끝났을 때 | 실은 ID 와 칸(PASS/FAIL), `arm_clear` |
| `CELL_STATUS` | `/cell/status` | 1~2초마다 | 셀 상태, 대기·검사 중·결과 있음 개수, 장치 연결 |
| `CELL_EVENT` | `/cell/event` | warn·error 가 생겼을 때 | 언제, 어디서, 어떤 과정에서, 무슨 일, 어떻게 했는지 |

관제는 이 밖에 터틀봇과 `TB_GO`, `TB_ARRIVED`, `TB_UNLOADED` 를 주고받는다(셀과 무관).

```json
{"type": "UNLOAD_REQ", "msg_id": "FMS-...", "stamp": 1797485564.0, "tb": "TB-1", "count": 3}
{"type": "UNLOAD_DONE", "msg_id": "CELL-01-...", "stamp": 1797485601.2, "count": 3, "ids": ["PCB-01", "PCB-04", null], "arm_clear": true}
{"type": "LOAD_REQ", "msg_id": "FMS-...", "stamp": 1797485602.0, "ids": ["PCB-02", "PCB-05"], "dest": "ship"}
{"type": "LOAD_DONE", "msg_id": "CELL-01-...", "stamp": 1797485650.7, "loaded": [{"id": "PCB-02", "bay": "PASS"}, {"id": "PCB-05", "bay": "PASS"}], "arm_clear": true}
{"type": "CELL_STATUS", "stamp": 1797485651.0, "cell": "CELL-01", "state": "run", "waiting": 2, "inspecting": "PCB-04",
 "board_in_jig": "PCB-04", "result_ready": {"PASS": 3, "FAIL": 1}, "retest": 1, "today": {"PASS": 12, "FAIL": 2, "RETEST": 1}, "outbox": 0,
 "devices": {"arm": "ok", "ins_cam": "ok", "light": "ok", "topcam": "ok", "bank": "ok", "jig": "ok"}}
```

- `CELL_STATUS` 는 셀 문서의 `CELL_STATUS` 와 검사대 코드의 `/inspection/status`(카메라·조명·bank·지그·못 보낸 결과 수)를 **하나로 합친 것**이다. 검사 진행 상황은 `/inspection/state` 가 맡는다.
- 2026-12-17 검사대 구현: `board_in_jig`(지그에 있는 기판 ID, 없으면 `null`)와 `today`(오늘 PASS/FAIL/RETEST 수)를 더했다. 로봇암·상단 카메라가 붙기 전에는 `waiting` 0, `result_ready` 0, `devices.arm`·`devices.topcam` 은 `"none"`. `devices` 값은 `ok` / `lost` / `missing` / `none`.

### 7-2. 이벤트 (`CELL_EVENT`)

셀 안에서는 모든 이벤트를 로그 파일에 남기고, 관제에는 **warn·error 만** 보낸다. 검사대 코드의 `/inspection/event` 는 이것으로 합친다.

```json
{"type": "CELL_EVENT", "stamp": 1797485710.0, "cell": "CELL-01",
 "source": "arm", "stage": "LOAD", "product_id": "PCB-03",
 "level": "error", "code": "GRIP_FAIL", "msg": "적재 중 캐리어 집기 3회 실패", "action": "wait_operator"}
```

| 필드 | 뜻 | 값 |
| --- | --- | --- |
| `stamp` | 언제 | 유닉스 시간(초) |
| `source` | 어디서 | `arm` / `ins` / `topcam` / `cell` |
| `stage` | 어떤 과정에서 | `UNLOAD` / `TO_INS` / `INSPECT` / `FROM_INS` / `LOAD` / `IDLE` / `BOOT` |
| `product_id` | 어떤 기판 | 모르면 `null` |
| `level` | 심각도 | `info` / `warn` / `error` |
| `code` | 무슨 일 | 아래 표 |
| `msg` | 사람이 읽을 한 줄 | |
| `action` | 셀이 어떻게 했나 | `retry` / `skip` / `stop` / `wait_operator` |

| code | source | 뜻 |
| --- | --- | --- |
| `GRIP_FAIL` | arm | 집기 실패 |
| `PLACE_FAIL` | arm | 놓기 실패(지그·자리에 안 들어감) |
| `COUNT_MISMATCH` | cell | 하역 개수가 `UNLOAD_REQ` 와 다름 |
| `NO_ID` | topcam / ins | 라벨 못 읽음 |
| `DUP_ID` | topcam | 같은 ID 가 두 자리에 있음 |
| `RETEST_LIMIT` | ins | 같은 기판 RETEST 반복 |
| `CAM_LOST` | ins / topcam | 카메라 끊김 |
| `LIGHT_FAIL` | ins | 조명(아두이노) 연결 안 됨 또는 밝기 범위 밖 |
| `LINK_LOST` | cell | 관제 연결 끊김(다시 연결되면 `info` 로 알림) |
| `ESTOP` | cell | 비상정지 (해제 후 작업자가 다시 시작하면 `info` 로 한 번 더) |
| `NO_BOARD` | ins | 지그에 기판 없음 (RETEST `no_board`) |
| `NO_BANK` | ins | 이 조건의 정상 기준(bank)이 없어 판정 불가 |
| `INSPECT_ERROR` | ins | 검사 중 프로그램 오류 (RETEST `error:...`) |
| `RETEST` | ins | 그 밖의 RETEST (기판 외곽 불일치 등) |
| `EJECT_FAIL` | ins | 배출 장치(서보)가 기판을 밀어내지 못함. `/inspection/done` 을 보내지 않고 작업자를 부른다 (배출 장치는 아직 없음) |
| `OUTBOX_FULL` | cell | ACK 없는 결과가 한도(기본 2000건, 12/21 200에서 늘림)를 넘어 오래된 것부터 재전송 중단(셀 CSV·사진에는 남음) |

---

## 8. 전체 흐름

```mermaid
sequenceDiagram
    participant TB as 터틀봇
    participant FMS as 관제 PC (웹·DB)
    participant CELL as 셀 PC
    FMS->>TB: TB_GO (셀로, 3개 실음 - 관제가 기록)
    TB->>FMS: TB_ARRIVED (정밀 주차 완료)
    FMS->>CELL: /fms/unload_req {count: 3}
    Note over CELL: 하던 로봇암 동작만 마치고 하역 우선<br/>내려놓을 때마다 상단 카메라가 ID·위치·방향 등록
    CELL->>FMS: /cell/unload_done {count, ids, arm_clear}
    alt 실어 보낼 것이 기준 이상
        FMS->>CELL: /fms/load_req {ids, dest}
        CELL->>FMS: /cell/load_done {loaded, arm_clear}
    end
    FMS->>TB: TB_GO (출하 / 재작업 / 대기)
    loop 셀 안 기판마다
        Note over CELL: 지그에 넣기 → INS_READY → 검사 → INS_DONE → 꺼내기
        CELL->>FMS: /inspection/state (INSPECTING, progress)
        CELL->>FMS: /inspection/image
        CELL->>FMS: /inspection/result (PASS/FAIL)
        FMS->>CELL: /inspection/ack {msg_id}
    end
```

### 단계별

1. **출발**: 관제가 터틀봇을 셀로 보내고 실은 개수(예: 3)를 기록한다.
2. **도착**: 터틀봇이 `TB_ARRIVED` → 관제가 셀에 `UNLOAD_REQ {count: 3}`.
3. **하역** (셀 안):
   - 검사 중이면 **지금 하던 로봇암 동작(지그에 넣기/빼기)만 끝내고 하역을 먼저** 한다. 검사대 촬영·판정은 팔과 상관없이 계속해도 된다.
   - 로봇암이 캐리어를 테이블에 내려놓고 `PLACED` → 상단 카메라가 ID·위치·방향을 등록한다. 결과는 아직 없음(대기).
   - 라벨을 못 읽으면 "ID 미확인"으로 자리만 등록하고 계속한다(검사대에서 다시 읽음).
4. **하역 끝**: 끝난 기준은 "읽은 ID 수"가 아니라 **더 내릴 것이 없음**이다(내려놓은 횟수가 `count` 에 도달, 또는 하역 확인 카메라에서 적재함이 비었음, 또는 집기 실패로 포기). 셀이 `UNLOAD_DONE {count, ids, arm_clear: true}`. 개수가 `UNLOAD_REQ` 와 다르면 `CELL_EVENT`(`COUNT_MISMATCH`)도 보낸다.
5. **적재 여부는 관제가 정한다**: 관제는 받은 `InspectionResult` 로 PASS·FAIL 개수를 이미 안다.
   - 기준 이상(예: PASS n개 이상 또는 FAIL m개 이상)이면 `LOAD_REQ {ids, dest}` → 셀이 적재 → `LOAD_DONE {loaded, arm_clear: true}`.
   - 아니면 바로 터틀봇 출발.
   - 방금 내린 기판은 아직 검사 전이라 실을 대상이 아니다. RETEST 기판도 `LOAD_REQ` 목록에 넣지 않는다.
6. **출발(인터락)**: 관제는 **마지막 DONE(하역 또는 적재)을 받았고 `arm_clear` 가 true 일 때만** `TB_GO`.
7. **검사**: 셀이 테이블의 기판을 하나씩 지그에 넣어 검사한다. 결과마다 `InspectionResult` → DB 기록 → `ACK`. 셀도 자기 기록을 남긴다.

### 우선순위

1. 비상정지·오류 대응
2. **하역** (터틀봇을 오래 세워 두지 않기 위해)
3. 적재 (관제 `LOAD_REQ`)
4. 검사 (기판 넣기·빼기)

로봇암 동작 하나(집기~놓기)는 중간에 끊지 않는다.

### 재부팅 복구

관제가 꺼져 있어도 셀이 다시 켜질 수 있어야 한다.

1. 자리·ID·위치: **상단 카메라로 테이블을 다시 훑어** 복구한다(실물이 가장 정확).
2. PASS/FAIL: **셀 자체 기록**(`station_data/results.csv`)에서 찾는다.
3. 셀 기록에 없을 때만 관제 DB 에 묻는다. 그래도 없으면 "검사 전"으로 두고 다시 검사한다.
4. 관제로 못 보낸 결과는 `outbox.jsonl` 에 남아 있다가 연결되면 다시 보낸다(5절).

---

## 9. 두 문서에서 뺀 것과 이유

### 웹 관제 문서에서

| 뺀 것·바꾼 것 | 이유 |
| --- | --- |
| 검사 항목 예시 4개 (납땜 상태, 부품 정렬, 이물질) | 지금 검사하지 않는다. 실제 12개 항목으로 바꿈(4-2절). 납땜은 조명 없이 어렵고, 얇은 이물질·상처는 12/8 시험에서 못 잡는 것으로 확인됨 |
| `checks[].result` 의 `RUNNING`, 촘촘한 `progress` | 부품 판정이 약 1초 안에 한꺼번에 끝나서 항목별 진행 상황이 없다. `PENDING` → `OK`/`NG`, progress 는 4단계 |
| "기판 ID 는 검사대가 `PCB-0001` 형식으로 만든다, 재시작해도 안 겹치게" | ID 는 만들지 않고 기판 라벨을 읽는다(`PCB-00`~`49`). 같은 기판을 다시 검사하면 같은 ID 가 오는 것이 맞다. 검사 1건의 고유 번호는 `msg_id`(4-4절) |
| 로봇암이 `/inspection/result` 로 분류 | 로봇암은 셀 PC 에 붙으므로 셀 안 `/inspection/done` 사용. RETEST 를 알아야 하고, 재전송 중복을 피해야 해서(2절) |
| `ROS_DOMAIN_ID=44` 의 이유("로봇암이 result 를 받아야 해서") | 로봇암이 같은 PC 라 이 이유는 없어졌다. 그래도 팀 전체를 44 로 맞추는 것은 그대로 둔다 |
| "끊긴 동안의 결과는 나중에 DB 저장으로 보완" | 방법이 정해져 있지 않았다. ACK + outbox 재전송으로 대신함(5절) |
| 미니PC Wi-Fi 연결 | 셀 PC 는 지금 **유선**(`enp5s0`)이다. 유선을 유지하는 것을 권장(사진·상태가 터틀봇 Wi-Fi 를 나눠 쓰지 않음) |

### 셀 문서·검사대 코드에서

| 뺀 것·바꾼 것 | 이유 |
| --- | --- |
| 사진 HTTP 서버(`http.server`, `image_base_url`, `view_url`) | 사진을 토픽으로 보내므로 필요 없음 |
| `INS_RESULT` 를 `std_msgs/String` JSON 으로 | 검사 토픽은 웹 문서의 커스텀 메시지로. rosbridge 가 셀 PC 에 있어 패키지를 셀 PC 에만 설치하면 되므로 부담이 없다 |
| `INS_RESULT` 필드 `board_id`, `result`, `reasons`, `scores`, `cycle_ms`, `time`, `trigger`, `chip_height_mm`, `image{}` | `product_id`, `verdict`, `checks[]`(NG 항목·점수·기준 포함), `duration_s`, `header.stamp`, `image_file` 로 바꿈. `reasons` 는 `checks` 의 NG 와 같은 정보라 뺌. `trigger` 는 셀 안 정보라 뺌. 칩 높이는 `checks` 의 `chip_lifted` 로 |
| `INS_RESULT` 의 `RETEST` | `result` 토픽에는 PASS/FAIL 만. RETEST 는 state·event 로(4-3절) |
| `/inspection/status`, `/inspection/event` 따로 발행 | `/inspection/state`(검사 진행) + `/cell/status`, `/cell/event`(셀 전체) 로 합침 |
| `/fms/ack` | `/inspection/ack` 로(웹 문서 이름 규칙, 기존 코드와 같음) |
| JSON 의 `time` 문자열 | `stamp`(유닉스 시간)로(웹 문서 규칙) |

---

## 10. 정할 것

| 항목 | 누구와 | 제안 |
| --- | --- | --- |
| `state` 에 `RETEST` 값 추가 | 웹 | 추가. 어려우면 `ERROR` + `detail` |
| ACK 를 보내는 쪽 | 웹 / 관제 백엔드 | DB 에 저장하는 쪽 |
| DB 기본 키 | 웹 | `msg_id` (같은 기판 재검사 허용) |
| 하역·적재 메시지(`/fms/*`, `/cell/*`)를 받을 쪽과 연결 방식 | 관제(FMS) | 같은 rosbridge 로 |
| 적재 기준 개수(PASS n, FAIL m), 적재함 칸 수 | 관제(FMS) | |
| RETEST 반복 한계 N | 셀 | 2 |
| 셀 안 메시지를 묶을 노드 | 셀 | 셀 관리 노드 하나 |
| 셀 안 토픽 이름(`PLACED`, `SLOT_STATE`, 좌표) | 셀 (로봇암·상단 카메라) | `/cell/internal/...` |
| 비상 정지 해제 후 재시작 방법 | 셀·웹 | 셀에서 작업자가 직접 |

---

## 11. 웹 문서 6절 회신

| 항목 | 회신 |
| --- | --- |
| 셀 PC IP | `192.168.0.7` (유선). **지금은 DHCP** → 공유기 DHCP 예약으로 고정 예정 |
| rosbridge | 아직 설치 안 함. 설치 후 9090 확인. 방화벽(ufw)이 켜져 있어 `sudo ufw allow from 192.168.0.0/24 to any port 9090 proto tcp` 로 같은 네트워크만 연다 |
| `ROS_DOMAIN_ID` | 44 로 설정 예정 (지금은 미설정 = 0) |
| ROS2 배포판 | Humble (Ubuntu 22.04) |
| 토픽 이름 | 2절 표. 웹 문서 1절 4개 이름은 그대로 |
| 메시지 방식 | 검사 토픽은 커스텀(`pcb_interfaces`, 3절, 웹 문서 정의 + 필드 추가). 셀 운영 토픽은 JSON 문자열 |
| 실제 출력 결과 | 코드 반영 후 `ros2 topic echo` 결과를 보냄 |
| 판정 값 | `PASS` / `FAIL` (대문자). RETEST 는 result 로 안 보냄 |
| 기판 ID | 라벨 판독, `PCB-00`~`PCB-49`. 재검사 시 같은 ID. 검사 고유 번호는 `msg_id` |
| 검사 항목 | 12개 (4-2절) |
| 사진 | 토픽, 판정 그림 1장/기판, JPEG 640px, 예상 50~100KB (실측 후 회신) |
| 카메라 토픽·`/tf` | 카메라는 ROS 드라이버가 아니라 OpenCV 로 직접 읽어서 `/image_raw` 와 `/tf` 를 **발행하지 않는다** |
| 노드 이름 | `ins_station`, `cell_manager` 등 `ins_`·`cell_` 로 시작 |
| `/emergency_stop` | 구독. 정지 시 결과 미발행, 해제 후 대기, 재시작하면 멈춘 기판을 처음부터 다시 검사(6절) |
| 시계 동기화 | NTP 켜져 있고 동기화됨 (`timedatectl`) |

---

## 12. 셀 PC 에서 할 일 (확정 후)

1. `ros-humble-rosbridge-suite` 설치, `~/.bashrc` 에 `export ROS_DOMAIN_ID=44`, ufw 9090 허용(같은 서브넷만), IP 고정.
2. `pcb_interfaces` 패키지 만들기(3절 4개 `.msg`), `colcon build`.
3. `station_link.py`: 검사 토픽을 커스텀 메시지로, `/inspection/state`·`/inspection/image` 추가, `/emergency_stop` 구독, `/inspection/status`·`/inspection/event` 를 `/cell/status`·`/cell/event` 로.
4. `station_core.py`: RETEST 는 result 로 안 보내고 state·event 로, 판정 그림 640px JPEG 만들기, 항목 이름 표(4-2절), `icsp_main`·`icsp_main_pins` 합치기.
5. 웹 담당에게 실제 `ros2 topic echo` 출력 회신.
