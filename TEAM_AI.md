# TEAM_AI.md — 팀원·AI 작업 게시판

> 이 저장소에서 작업하는 **사람과 AI(Claude 등)는 작업을 시작하기 전에 이 파일을 먼저 읽는다.**
> 누가 어느 폴더를 맡는지, 서로 무엇을 약속했는지(통신 규격), 지금 누가 누구에게 무엇을 요청하고 있는지를 적는 곳이다.
> 협업 기간에만 쓰는 파일이다. 프로젝트가 끝나면 지운다.

---

## 1. AI에게: 작업 전에 지킬 것

1. **먼저 읽는다:** 이 파일 → `README.md` → 아래 3절의 규격 문서 중 내 작업과 관련된 것.
2. **내 폴더만 고친다.** 내가 맡은 폴더(2절) 밖의 파일은 고치지 않는다. 다른 폴더에 바꿀 것이 있으면 **5절 요청 게시판**에 적는다.
3. **규격 파일은 함부로 바꾸지 않는다.** 아래 파일은 여러 파트가 같이 쓴다. 바꿔야 하면 요청 게시판에 올리고, 관리자(검사대 담당)가 PR로 반영한다.
   - `cell_link/ros2_ws/src/pcb_interfaces/msg/*.msg`
   - `docs/CELL_PROTOCOL_v2.md`
   - `docs/이미지서버_설계.md` 중 URL·폴더 규칙
4. **올리지 않는 것:** 사진·결과(`data/`), bank(`inspection/banks/`), `venv/`, 비밀번호·키·토큰(`.env`, DB 비밀번호). `.gitignore`에 이미 있다. 새로 생기는 비밀값은 `.env`에 넣고 `.env.example`만 올린다.
5. **`main`에 직접 push하지 않는다.** 브랜치를 만들고 PR을 연다(6절).
6. **작업을 마치면** 4절의 내 파트 상태를 고치고, 처리한 요청은 5절에서 상태를 바꾼다.
7. 팀원의 사용자 이름·이메일·비밀번호 같은 개인 정보는 코드나 문서에 넣지 않는다.

## 2. 파트와 담당 (어디서 도는 무엇인가)

| 폴더 | 무엇 | 어디서 돌아감 | 담당 |
| --- | --- | --- | --- |
| `inspection/` | 검사대: 카메라·조명·판정·화면 | 셀 PC (Ubuntu) | 정용진 (저장소 관리자) |
| `cell_link/` | 셀 ↔ 관제 통신, 메시지 정의 | 셀 PC | 정용진 |
| `sim/` | 검사대 없이 통신 시험 | 셀 PC | 정용진 |
| `photo_server/` | 검사 사진 HTTP 서버 (포트 8000) | 셀 PC | (사진 서버 담당 이름) |
| `control_web/` | 관제 Flask 서버·웹 화면·DB | 관제 PC (Windows) | (관제 담당 이름) |
| `arm/` | 로봇암 | (미정) | (미정) — 아직 없음 |
| `topcam/` | 테이블 상단 카메라 | (미정) | (미정) — 아직 없음 |

새 파트를 시작하면 최상위에 폴더를 만들고 이 표에 한 줄을 추가한다(이 표 수정은 PR로).

## 3. 파트 사이의 약속 (규격)

| 무엇 | 값 | 문서 |
| --- | --- | --- |
| ROS2 | Humble, `ROS_DOMAIN_ID=44` | `README.md` |
| 셀 → 관제 연결 | 셀 PC의 rosbridge 웹소켓 `ws://<셀 IP>:9090` (관제가 붙는다) | `docs/CELL_PROTOCOL_v2.md` |
| 검사 결과 | `/inspection/result` (`pcb_interfaces/InspectionResult`) → 관제가 **DB에 저장한 뒤** `/inspection/ack` (data = `msg_id`) | 같은 문서 5절 |
| 진행 상태 | `/inspection/state` (`InspectionState`) | 같은 문서 |
| 셀 상태·이벤트 | `/cell/status`, `/cell/event` (`std_msgs/String` JSON) | 같은 문서 7절 |
| 비상 정지 | `/emergency_stop` (`std_msgs/Bool`, reliable + transient_local) | 같은 문서 |
| 셀 내부 전용 (관제는 무시) | `/inspection/done`, `/inspection/trigger` (로봇암용) | `docs/관제/셀_요청_20261218.md` |
| 사진 | 토픽으로 보내지 않는다. 결과의 `image_file`에 위치를 담는다. 사진 서버가 생기면 `http://<셀 IP>:8000/<날짜>/<파일>` | `docs/이미지서버_설계.md` |
| 실행 방법 | `bash start_cell.sh` | `docs/실행방법.md`, `docs/STATION.md` |

## 4. 파트별 지금 상태

작업을 마칠 때 자기 파트 칸을 고친다. 날짜를 같이 적는다.

### 검사대·통신 (`inspection/`, `cell_link/`) — 2026-12-21
- 동작: 라벨 인식 → 1초 뒤 자동 검사(약 0.5초, 12/21 최적화 전 약 2초) → PASS/FAIL → 결과 전송, ACK가 올 때까지 5초마다 재전송.
- 셀 PC 안에서 rosbridge → 웹소켓 수신까지 확인했다. 관제 화면에 결과 표시도 확인했다(12/18).
- 12/21 (브랜치 `inspection/speed-serial-ai`): 회귀 시험 `dev_tools/regress.py`, 조명 응답 확인, 배출 뒤 `/inspection/done`(`ejected` 필드, `EJECT_FAIL` 이벤트 추가), PatchCore 이상 지도 실험.
- 12/21 합침: 사진 서버·관제 브랜치. `image_file` 을 사진 서버 기준 경로 `<날짜>/<파일>` 로 바꿈(전에는 `station_data/...` 라 사진 서버에서 404). 판정 그림 품질 75(약 180KB, 관제 요청 200KB 이하).
- 12/22 관제 PC 와 실제 시험: 결과 → DB 저장 → ACK, 관제 PC 에서 사진 받기(200), 같은 `msg_id` 3번 재전송에도 이력 1건. 비상 정지는 셀 쪽만 확인(셀 PC 에서 신호를 보냄). `image_file` 은 `image_base_url` 을 넣어 전체 URL 로 보낸다.
- 남은 일: 로봇암 연결(`/inspection/trigger`, `/inspection/done`, `trigger_mode: arm`), 셀 PC IP 고정, 지그 자리·카메라 설정 고정.

### 사진 서버 (`photo_server/`) — 구현 및 로컬 시험 완료, 셀 PC·관제 검증 예정
- 설계: `docs/이미지서버_설계.md`. 셀 PC `data/station_data/`를 읽기 전용으로 내보내는 작은 HTTP 서버.

### 관제 (`control_web/`) — 2026-12-21
- 동작: 셀 rosbridge로 결과·상태 표시. Flask 서버가 `msg_id`로 MySQL에 한 번만 저장한 뒤 `/inspection/ack` 발행.
- 확인: 12/18 실제 셀(`INS-01`) 결과 2건을 시험 DB에 저장하고 ACK → 셀 `outbox` 0, 재전송 멈춤.
- 남은 일: `/cell/status`·`/cell/event` 받기, 사진 서버가 생기면 사진 확인, 비상 정지 버튼을 `/emergency_stop`에 연결(지금은 화면에만 표시되고 셀·로봇에 보내지 않음).

## 5. 요청 게시판

다른 파트에 부탁할 일은 여기에 한 줄로 적는다. 받는 쪽은 처리하면 상태를 바꾼다(`열림` → `진행 중` → `완료`).
오래된 `완료` 줄은 지워도 된다.

| 날짜 | 보냄 → 받음 | 내용 | 상태 |
| --- | --- | --- | --- |
| 12/18 | 검사대 → 관제 | Flask 서버가 `msg_id`로 DB에 한 번만 저장한 뒤 `/inspection/ack` 발행. 같은 `msg_id`가 다시 와도 ACK는 다시 보냄 (`docs/관제/셀_요청_20261218.md` 5절) | 완료 (12/18) |
| 12/18 | 검사대 → 관제 | 사진 칸을 `image_file`로 표시 (`http`로 시작하면 `<img>`, 아니면 글자) | 진행 중 (`http` 주소는 됨, 글자 표시는 남음) |
| 12/18 | 검사대 → 관제 | RETEST는 결과 칸이 아니라 상태·알림으로 표시. 모르는 이벤트 code도 `level`·`msg`로 표시 | 진행 중 (상태 표시는 됨, 이벤트 알림은 남음) |
| 12/21 | 검사대 → 관제 | 관제 코드를 `control_web/` 폴더로 이 저장소에 올리기. DB 비밀번호는 `.env`로 빼고 `.env.example`만 올림 | 완료 (12/21) |
| 12/21 | 검사대 → 사진 서버 | `docs/이미지서버_설계.md` 대로 `photo_server/photo_server.py` 작성 | 완료 |
| 12/21 | 관제 → 검사대 | 밀린 결과를 한꺼번에 재전송하지 말고, 한 건 보내고 ACK를 받으면 다음 건 보내기. `outbox_max` 200건을 늘릴 수 있는지 회신 (`control_web/docs/검사대_결과전송_제안_20261221.md`) | 완료 (12/21): 제안 규칙 ①~⑤ 그대로(5초, 3번 뒤 미룸, `resend_rounds`), `outbox_max` 2000. 추가로 결과 토픽을 받는 쪽이 없으면(관제 꺼짐) 보내지 않고 기다림. 실제 `ros_bridge.py`+가짜 DB 로 시험: 관제 꺼짐 3건 → 켜면 순서대로 저장, DB 꺼짐 → 지우지 않고 DB 켜면 저장 |
| 12/21 | 검사대 → 관제 | `image_file` 이 이제 `<날짜>/<파일>`(예 `20261221/164034_PCB-06_PASS_parts.jpg`). 지금 `inspect_image_url()` 규칙 그대로 맞음 | 완료 (12/22): 관제 PC 에서 도는 버전이 `http` 주소만 사진으로 띄워서 전체 URL 로 보냄 |
| 12/22 | 검사대 → 관제 | 비상 정지 버튼을 `/emergency_stop`(`std_msgs/msg/Bool`, `latch: true`, 정지 `true`·해제 `false`)에 연결. 지금은 눌러도 검사대가 멈추지 않음 | 열림 |
| 12/22 | 검사대 → 관제 | 관제 PC 에서 도는 코드가 저장소의 `control_web/` 과 다름(`dashboard.js` 등). 최신 코드를 올리기 | 열림 |
| 12/21 | 관제 → 검사대 | 최상위 `README.md`의 `control_web/` 설명에서 "아직 저장소에 없음" 고치기 | 완료 (12/21) |

## 6. 브랜치와 PR

- 브랜치 이름: `<폴더>/<할 일>` 예) `photo_server/first-server`, `control_web/ack-db`, `inspection/jig-overlay`
- 작업 순서
  1. `git pull` (main 최신으로)
  2. `git switch -c <브랜치>`
  3. 작업, 커밋
  4. `git push -u origin <브랜치>`
  5. GitHub에서 PR 열기
- PR 설명에 적을 것: 무엇을 왜 바꿨는지, 어떻게 확인했는지, 다른 파트에 영향이 있는지.
- 관리자(검사대 담당)가 확인하고 `main`에 합친다. 규격(3절)을 바꾸는 PR은 관련 파트 담당도 확인한다.
- 커밋 메시지는 한 줄 요약 + 필요하면 본문. 예) `photo_server: 날짜 폴더 사진 제공, ../ 차단`
