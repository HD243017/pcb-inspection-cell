# 관제 웹 (control_web)

PCB 검사·이송 자동화 시스템의 **관제 대시보드**입니다. 관제 PC(Windows)에서 Flask 서버로 돌아가고, 검사 셀과 터틀봇의 상태를 한 화면에서 보여 줍니다.
검사 셀이 보낸 결과를 MySQL에 저장하고, 저장이 끝나면 셀에 ACK를 보냅니다.

- 서버: Python, Flask, pymysql, roslibpy
- 화면: Jinja2 템플릿 + HTML / CSS / JavaScript (프레임워크 없음), roslibjs
- DB: MySQL 8.0
- 관제 PC에는 ROS2를 설치하지 않습니다. rosbridge 웹소켓으로만 연결합니다.

## 구성

```
검사 셀 PC (rosbridge 9090) ──┬─► 브라우저        실시간 표시: 현재 판정, 최근 판정, 검사 이력
                              └─► Flask 서버      /inspection/result → MySQL 저장 → /inspection/ack
터틀봇 쪽 우분투 PC (rosbridge 9090, 카메라 8080) ─► 브라우저   위치, 경로, 배터리, 속도, 카메라
```

## 폴더

```
├─ app.py              Flask 서버: 탭 경로, API, 화면 데이터
├─ db.py               MySQL 연결, 검사 결과 저장·조회
├─ ros_bridge.py       서버 ↔ 검사 셀 rosbridge (결과 저장 후 ACK)
├─ templates/          화면 (base.html 상속, _로 시작하는 파일은 여러 탭이 같이 쓰는 조각)
├─ static/             CSS, JavaScript, 지도 이미지
├─ maps/               ROS2 맵 원본 (.pgm + .yaml)
├─ tools/map_to_png.py 맵 원본 → static/map.png 변환
├─ db/schema.sql       MySQL 테이블 정의
├─ docs/               토픽 명세, 검사 셀과 주고받은 문서
├─ .env.example        환경 값 양식
└─ requirements.txt
```

## 설치와 실행 (Windows PowerShell)

이 폴더에서 실행합니다.

**1. 라이브러리 설치**

```powershell
pip install -r requirements.txt
```

**2. 환경 값 파일 만들기**

```powershell
Copy-Item .env.example .env
```

`.env`를 열어 값을 채웁니다. **`.env`는 저장소에 올리지 않습니다.** 값 뒤에 주석을 붙이면 주석까지 값으로 읽히니, 주석은 따로 한 줄에 씁니다.

| 이름 | 뜻 | 비우면 |
| --- | --- | --- |
| `ESTOP_PASSWORD` | 비상 정지 해제 비밀번호 | 해제할 수 없으니 꼭 넣기 |
| `ROS_HOST` | 터틀봇 rosbridge가 도는 PC의 IP | 터틀봇 값은 예시 데이터 |
| `INSPECT_ROS_HOST` | 검사 셀 PC의 IP | 검사대 값은 예시 데이터 |
| `INSPECT_IMAGE_PORT` | 검사 사진 서버 포트 | 8000 |
| `DB_USER`, `DB_PASSWORD` | MySQL 계정 | DB를 쓰지 않고 ACK도 보내지 않음 |
| `DB_HOST`, `DB_PORT`, `DB_NAME` | MySQL 위치 | `localhost`, `3306`, `pcb_fms` |

**3. DB 만들기** (처음 한 번)

```powershell
cmd /c "mysql -u root -p --default-character-set=utf8mb4 < db\schema.sql"
```

`mysql` 명령을 찾지 못하면 MySQL Workbench에서 `db/schema.sql`을 열어 실행해도 됩니다.
그다음 `pcb_fms` DB에 조회·추가·수정·삭제 권한이 있는 계정을 만들어 `.env`에 넣습니다. root 계정은 쓰지 않는 것을 권합니다.

**4. 실행**

```powershell
python app.py
```

브라우저에서 <http://localhost:5000> 을 엽니다. 같은 네트워크의 다른 PC에서는 `http://<관제 PC IP>:5000` 으로 봅니다.

DB나 셀이 꺼져 있어도 화면은 열립니다. 로봇·셀 IP와 DB를 비워 두면 예시 데이터로 볼 수 있습니다.

## 화면

| 탭 | 경로 | 내용 |
| --- | --- | --- |
| 대시보드 | `/` | 공정 현황, 오늘 검사 수, 양품률, 장비 상태, 지도, 최근 작업 |
| 터틀봇 | `/turtlebot` | 지도와 로봇 위치·경로, 카메라, 배터리·속도, 운반 이력 |
| 검사대 | `/inspect` | 검사 사진, 현재 판정(항목 12개), 최근 판정, 검사 이력 |
| 로봇암 | `/arm` | 동작 단계, 분류 이력 |
| 사용자 매뉴얼 | `/manual` | 화면 읽는 법, 문제 해결 |

## 검사 결과 저장과 ACK

1. 서버가 셀의 `/inspection/result`를 받습니다.
2. `msg_id`를 기본 키로 DB에 한 번만 저장합니다.
3. 저장에 성공하면 `/inspection/ack`(`std_msgs/msg/String`, `data` = `msg_id`)를 보냅니다. 이미 저장된 `msg_id`가 다시 와도 ACK는 다시 보냅니다.
4. 저장에 실패하면 ACK를 보내지 않습니다. 셀이 다시 보내면 그때 다시 저장합니다.

`.env`의 `INSPECT_ROS_HOST`와 `DB_USER`가 **둘 다** 있어야 동작합니다. 정상이면 터미널에 아래처럼 나옵니다.

```
[검사 셀] rosbridge 연결됨: ws://<셀 IP>:9090
[검사 결과] 저장 + ACK: <msg_id> PCB-06 PASS
```

## 구현 상태 (2026-12-21)

| 기능 | 상태 |
| --- | --- |
| 검사 결과 표시, DB 저장, ACK | 동작. 2026-12-18 실제 셀(`INS-01`)로 확인 |
| 로봇 위치, 배터리, 속도, 카메라 | 동작. 2026-12-09 정지 상태에서 확인. 주행 중에는 확인 필요 |
| 검사 사진 | 화면은 준비됨. 셀 PC 사진 서버가 생기면 확인 |
| **비상 정지, 일시정지, 복귀 버튼** | **화면과 서버 기록만 동작. 아직 로봇이나 셀에 명령을 보내지 않음** |
| 셀 상태·이벤트(`/cell/status`, `/cell/event`) | 아직 받지 않음 |
| 로봇암 탭, 공정 단계, 운반 이력, 통신 지연 | 예시 데이터 |

> 실제 장비를 멈춰야 할 때는 관제 화면의 비상 정지 버튼에 의존하지 말고 장비에서 직접 멈추세요.

## 맵 바꾸기

`maps/`에 `.pgm`과 `.yaml`을 넣고 실행합니다.

```powershell
python tools/map_to_png.py maps/map1218_clean.yaml
```

출력된 비율을 `static/css/style.css`의 `--map-ratio`에, 원점과 크기를 `static/js/dashboard.js`의 `MAP`에 넣습니다.

## 관련 문서

- [docs/ros_topics.md](docs/ros_topics.md): 전체 토픽 목록
- [docs/검사대_결과전송_제안_20261221.md](docs/검사대_결과전송_제안_20261221.md): 밀린 결과를 한 건씩 보내는 방식 제안
- [CELL_PROTOCOL_v2.md](https://github.com/HD243017/pcb-inspection-cell/blob/main/docs/CELL_PROTOCOL_v2.md): 검사 셀 통신 규격
- [TEAM_AI.md](https://github.com/HD243017/pcb-inspection-cell/blob/main/TEAM_AI.md): 파트별 담당, 작업 규칙, 요청 게시판
