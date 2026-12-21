# ROS2 토픽·서비스·메시지 형식 (초안)

- **상태**: 초안 (웹 관제 쪽 제안, 팀 회의에서 확정 예정)
- **작성일**: 2026-11-23
- **수정일**: 2026-12-08 (터틀봇 부분을 기판 1장 기준에서 **운반 1회 기준**으로 수정)
- 이 문서는 **전체 토픽을 한곳에 모은 목록**입니다. 담당자에게는 아래 문서를 따로 전달합니다.
  - 검사대: [검사대_토픽_명세서.md](검사대_토픽_명세서.md)
  - 로봇암: [로봇암_토픽_명세서.md](로봇암_토픽_명세서.md)
  - 터틀봇: [터틀봇_토픽_명세서.md](터틀봇_토픽_명세서.md) (기본 토픽·비상 정지), [터틀봇_토픽_전달.md](터틀봇_토픽_전달.md) (운반 상태·명령까지 전체)
- 로봇암 상태 값과 분류 방식은 아직 가정입니다. 로봇암 담당 팀원 확인 후 수정합니다.

---

## 1. 설계 원칙

1. **장비별로 앞 이름을 나눕니다**: `/inspection/…`(검사대), `/arm/…`(로봇암), `/transport/…`(터틀봇 운반)
2. **기판을 다루는 메시지에는 기판 ID를 넣습니다.** 검사 → 분류 → 운반 기록을 한 기판으로 묶기 위해서입니다.
   - ID(`PCB-0001` 형식)는 **검사대가 검사를 시작할 때 만들고**, 다른 장비는 받은 ID를 그대로 씁니다.
   - 검사대·로봇암은 기판 1장씩 다루므로 `product_id` 하나를 넣습니다.
   - 터틀봇은 **운반 1회에 기판 여러 장**을 싣기 때문에 운반 번호(`trip_id`)와 기판 ID 목록(`product_ids`)을 넣습니다.
3. **상태 값은 영어 대문자 문자열**로 보냅니다 (예: `IDLE`, `PICKING`). 한국어로 바꾸는 건 웹 화면에서 합니다.
4. **상태와 결과(사건)를 나눕니다.** "지금 뭐 하는 중"(상태)은 계속 발행하고, "끝났음·일어났음"(결과·사건)은 그 순간 한 번만 발행합니다.
5. **버튼 명령은 서비스**로 보냅니다. 성공/실패 응답을 받아야 하기 때문입니다.
   단, 비상 정지는 모든 장비가 동시에 들어야 하므로 토픽으로 보냅니다.
6. **결과·사건 메시지의 `header.stamp`는 DB 시각으로 그대로 저장**됩니다. 장비 PC와 서버 PC의 시계를 맞춰야 합니다 (NTP 등).

---

## 2. 토픽·서비스 목록

| 구분 | 이름 | 형식 | 보내는 쪽 → 받는 쪽 | 쓰는 화면 |
|---|---|---|---|---|
| 토픽 | `/inspection/state` | `InspectionState` | 검사대 → 웹 | 검사대 탭 현재 판정 |
| 토픽 | `/inspection/image` | `InspectionImage` | 검사대 → 웹 | 검사 사진 |
| 토픽 | `/inspection/result` | `InspectionResult` | 검사대 → 로봇암, 웹 | 최근 20개 판정, 검사 이력, 요약 수치 |
| 토픽 | `/arm/state` | `ArmState` | 로봇암 → 웹 | 로봇암 탭 동작 단계 |
| 토픽 | `/arm/sort_result` | `SortResult` | 로봇암 → 터틀봇, 웹 | 분류 이력, 오늘 분류 수 |
| 토픽 | `/transport/state` | `TransportState` | 터틀봇 → 웹 | 터틀봇 탭, 운반 이력, 공정 현황 |
| 토픽 | `/transport/event` | `TransportEvent` | 터틀봇 → 웹 | 출발·도착·하역 완료 시각 (DB 저장) |
| 토픽 | `/emergency_stop` | `std_msgs/msg/Bool` | 웹 → 모든 장비 | 비상 정지 버튼 |
| 서비스 | `/transport/pause` | `std_srvs/srv/SetBool` | 웹 → 터틀봇 | 터틀봇 일시정지 버튼 |
| 서비스 | `/transport/go_home` | `std_srvs/srv/Trigger` | 웹 → 터틀봇 | 대기 위치로 복귀 버튼 |
| 서비스 | `/transport/unload_done` | `std_srvs/srv/Trigger` | 웹(작업자 화면) → 터틀봇 | 하역 완료 버튼 |

- `/emergency_stop`은 QoS를 `transient_local`로 설정해서, 나중에 켜진 노드도 마지막 값을 받을 수 있게 합니다.

### 터틀봇 기본 토픽 (새로 정하지 않음, 이름만 확인 필요)

| 이름 | 형식 | 쓰는 화면 |
|---|---|---|
| `/robot_pose` | `geometry_msgs/msg/PoseStamped` | 공정 지도 로봇 위치·방향 (우선 사용, 10Hz) |
| `/amcl_pose` | `geometry_msgs/msg/PoseWithCovarianceStamped` | `/robot_pose`가 없을 때만 |
| `/battery_state` | `sensor_msgs/msg/BatteryState` | 배터리, 배터리 경고 |
| `/odom` | `nav_msgs/msg/Odometry` | 선속도, 각속도 |
| `/plan` | `nav_msgs/msg/Path` | 지도 위 전체 이동 경로, 남은 거리 계산 (웹에서 계산) |
| `/local_plan` | `nav_msgs/msg/Path` | 지도 위 로봇 앞쪽 단기 경로 |
| `/image_raw` | `sensor_msgs/msg/Image` | 터틀봇 카메라 (web_video_server) |

> [수정 2026-12-14] 실제 로봇 연동 결과 반영. 터틀봇이 자체 주행 노드(`navigation_bridge`)를 써서 Nav2 피드백이 없으므로, 남은 거리는 웹이 `/plan`으로 계산하고 도착 예정은 화면에서 뺐습니다.

---

## 3. 메시지 형식

팀 전용 메시지 패키지(예: `pcb_interfaces`)를 하나 만들어 모든 장비가 같이 씁니다.
rosbridge가 웹으로 넘길 때는 자동으로 JSON으로 바뀝니다.

### 검사대

```
# CheckItem.msg  (검사 항목 하나)
string name              # "납땜 상태", "부품 누락", "부품 정렬", "이물질"
string result            # PENDING / RUNNING / OK / NG
```

```
# InspectionState.msg  (검사 중 계속 발행)
std_msgs/Header header
string product_id        # "PCB-0149"
string state             # IDLE / INSPECTING / DONE / ERROR
uint8  progress          # 0~100
CheckItem[] checks
```

```
# InspectionImage.msg  (촬영 직후 한 번 발행)
std_msgs/Header header
string product_id
sensor_msgs/CompressedImage image
```

```
# InspectionResult.msg  (판정이 끝나면 한 번 발행)
std_msgs/Header header
string product_id
string verdict           # PASS / FAIL
CheckItem[] checks       # 어떤 항목에서 NG가 났는지
float32 duration_s       # 검사에 걸린 시간
```

### 로봇암

```
# ArmState.msg  (계속 발행)
std_msgs/Header header
string product_id        # 처리 중인 제품, 없으면 ""
string state             # IDLE / PICKING / CHECKING / PLACING / ERROR
string gripper           # OPEN / CLOSED
string message           # 오류 내용 등 (선택)
```

```
# SortResult.msg  (적재가 끝나면 한 번 발행. 실패해도 발행)
std_msgs/Header header
string product_id
string verdict           # PASS / FAIL
bool   success           # false면 웹 이력에 '실패'로 남고, 재시도하면 한 번 더 발행
float32 duration_s
```

### 터틀봇 운반

> [수정 2026-12-08] 예전에는 `product_id` 하나, `remain_m`, `ARRIVED` 상태를 썼습니다.
> 운반 1회에 기판 여러 장을 싣기 때문에 `trip_id` + `product_ids` 목록으로 바꾸고,
> 남은 거리는 웹이 `/plan`으로 계산하므로 뺐습니다. 도착 후 상태는 `WAITING_UNLOAD`(하역 대기)입니다.

```
# TransportState.msg  (계속 발행, 1~2 Hz + 상태가 바뀌는 순간 한 번 더)
std_msgs/Header header
uint32   trip_id         # 운반 번호. 운반이 없으면 0
string   verdict         # PASS / FAIL / ""   (한 운반에 한 종류만)
string[] product_ids     # 실린 기판 ID 목록, 예: ["PCB-0144", "PCB-0145"]
string   state           # IDLE / LOADING / MOVING / WAITING_UNLOAD / RETURNING / PAUSED / ERROR
string   destination     # PASS_DOCK / FAIL_DOCK / HOME / ""
string   message         # 오류 내용 등 (선택, 없으면 "")
```

```
# TransportEvent.msg  (일이 일어난 순간 한 번만 발행, reliable)
std_msgs/Header header   # stamp가 DB 시각으로 저장됨
uint32 trip_id
string event             # DEPARTED / ARRIVED / UNLOADED / RETURNED
```

| `event` | 언제 | DB에서 쓰는 곳 |
|---|---|---|
| `DEPARTED` | 적재가 끝나고 출발한 순간 | 출발 시각 |
| `ARRIVED` | 하역 위치에 도착한 순간 | 도착 시각 (주행 시간 = 도착 − 출발) |
| `UNLOADED` | 하역 완료 신호를 받은 순간 | 하역 완료 시각 (하역 대기 = 하역 완료 − 도착) |
| `RETURNED` | 스테이션 복귀를 마친 순간 | 운반 1회 끝 |

---

## 4. 참고

- **검사 사진과 검사 결과를 나눈 이유**: 사진은 판정 전에 먼저 찍힙니다.
  웹에서 "판정 중" 사진을 먼저 보여주려면 따로 보내야 하며, 두 메시지는 `product_id`로 짝을 맞춥니다.
- **운반은 1회 단위로 관리합니다.** 로봇암이 같은 판정의 기판만 모아 싣고, 하역 완료도 운반 1회에 한 번 알립니다.
  실린 기판 목록은 터틀봇 쪽이 `/arm/sort_result`(성공한 것만)를 모아서 `product_ids`로 보내는 방식을 제안합니다.
- **JSON 문자열(`std_msgs/String`)을 쓰는 방법도 있습니다.** 패키지를 만들 필요가 없어 시작은 쉽지만,
  필드 이름에 오타가 나도 잡아 주지 않습니다. 팀원이 여러 명이므로 커스텀 메시지를 추천합니다.

## 5. 회의에서 정할 것

- [ ] `product_id`를 검사대가 만들고, 기판을 다루는 모든 메시지에 넣는 원칙
- [ ] 메시지 방식: 커스텀 메시지 패키지 vs JSON 문자열
- [ ] 로봇암 동작 단계(`state` 값)와 분류 방식 (트레이에 놓는지, 터틀봇에 바로 싣는지)
- [ ] 검사 사진을 토픽으로 보낼지, 파일로 저장하고 경로만 보낼지
- [ ] 운반 번호(`trip_id`)를 누가 만드는지 (터틀봇 쪽 노드 제안)
- [ ] 하역 완료 신호 방식 (웹 작업자 화면 버튼 / 물리 버튼 / 센서)
- [ ] 출발 조건 (테스트 후 결정)
- [ ] 터틀봇 기본 토픽 이름이 실제 로봇과 같은지
- [ ] 장비 PC와 서버 PC 시계 동기화 방법
- [ ] ROS2 배포판
