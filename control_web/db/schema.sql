-- =====================================================================
-- PCB 검사·이송 관제 DB 스키마 (MySQL 8.0 이상)
--
-- 구조
--   transports (터틀봇 1회 운반 = 1줄, 판정 1종류만 실음)
--     └─ products (기판 1장 = 1줄, 라벨 번호 PCB-00 ~ PCB-49)
--          ├─ inspections (검사 1건 = 1줄, 기본 키 msg_id. 재작업 후 다시 검사하면 1:N)
--          │    ├─ inspection_checks (검사 항목별 결과 12개, 1:N)
--          │    └─ inspection_photos (검사 사진 경로, 1:N)
--          └─ arm_sorts (로봇암 분류·적재, 1:N  ← 실패 후 재시도 포함)
--   estop_events (비상 정지 기록, 단독)
--
-- 원칙
--   - 지나간 기록만 저장. 실시간 값(로봇 위치, 배터리, 검사 진행률 등)은 저장하지 않음
--   - 집계 값(양품률, 시간대별 개수, 평균 시간)은 저장하지 않고 쿼리로 계산
--   - 시간은 DATETIME으로 저장하고, 소요 시간은 TIMESTAMPDIFF로 계산
--   - 사진 파일은 폴더에 저장하고 DB에는 경로만
--   - 판정(PASS/FAIL)은 products.verdict 한 곳에만 저장
--   - DB에 쓰는 곳은 웹 서버(또는 ros_bridge.py) 한 곳
--   - [수정 2026-12-17] 검사 결과는 msg_id(검사 1건 고유 번호)로 한 번만 저장
--       셀은 /inspection/ack(DB 저장 확인)를 받을 때까지 같은 결과를 5초마다 다시 보냄
--       → INSERT IGNORE(또는 ON DUPLICATE KEY)로 넣고, 이미 있던 msg_id여도 ACK는 다시 보냄
--   - [메모] 공정 흐름이 셀 담당 문서(docs/관제_전달사항.md 6절) 기준으로 바뀔 예정
--       (터틀봇이 셀에 하역 → 셀 검사 → 셀이 다시 적재). transports·arm_sorts는 흐름 확정 후 고침
--
-- 실행 (PowerShell)
--   cmd /c "mysql -u <계정> -p --default-character-set=utf8mb4 < db\schema.sql"
--   [수정] Get-Content로 넘기면 PowerShell 5.1이 파일을 CP949로 읽어 한글 ENUM 값이 깨짐.
--          파일을 mysql에 직접 넘기고 utf8mb4를 지정해야 한글이 그대로 저장됨.
-- 접속 정보(주소·계정·비밀번호)는 코드에 넣지 않고 .env에 둡니다.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS pcb_fms
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
USE pcb_fms;


-- ---------------------------------------------------------------------
-- 1회 운반: 같은 판정의 기판을 싣고 해당 구역까지 가서 하역 완료까지
--   주행 시간      = arrived_at  - started_at
--   하역 대기 시간 = unloaded_at - arrived_at  (작업자 쪽 병목 확인)
-- ---------------------------------------------------------------------
CREATE TABLE transports (
  trip_id      INT AUTO_INCREMENT PRIMARY KEY,
  verdict      ENUM('PASS', 'FAIL') NOT NULL,            -- 이 운반에 실린 판정 (섞이지 않음)
  dest         VARCHAR(20) NOT NULL,                     -- 정상품 하역 / 불량품 하역
  board_count  INT NOT NULL DEFAULT 0,                   -- 실제로 실린 장수 (출발 조건은 미정)
  status       ENUM('적재 중', '운반 중', '하역 대기', '완료') NOT NULL,
  started_at   DATETIME NULL,                            -- 출발
  arrived_at   DATETIME NULL,                            -- 도착
  unloaded_at  DATETIME NULL,                            -- 하역 완료 (운반 1회 단위로 확인)
  distance_m   DECIMAL(6, 2) NULL,
  INDEX idx_transports_start (started_at),
  -- [수정] products가 (운반 번호, 판정) 쌍으로 참조할 수 있게 함 → 판정 섞임 차단에 필요
  UNIQUE KEY uq_trip_verdict (trip_id, verdict),
  -- [수정] 코드 실수로 음수 장수·거리가 저장되지 않게 막음
  CHECK (board_count >= 0),
  CHECK (distance_m >= 0)
) ENGINE = InnoDB;


-- ---------------------------------------------------------------------
-- 기판 1장
--   운반이 시작된 뒤에는 transports.status와 같은 트랜잭션에서 함께 바꿈
-- ---------------------------------------------------------------------
CREATE TABLE products (
  pcb_id        VARCHAR(20) PRIMARY KEY,                 -- 예: 'PCB-48' (검사대가 기판 라벨을 읽음, PCB-00 ~ PCB-49)
  verdict       ENUM('PASS', 'FAIL') NULL,               -- 가장 최근 검사의 판정 (판정 전엔 NULL). 운반 판정과 맞추는 데 씀
  status        ENUM('검사 중', '분류 중', '적재 대기', '운반 중', '하역 대기', '완료') NOT NULL,
  transport_id  INT NULL,                                -- 아직 안 실렸으면 NULL
  created_at    DATETIME NOT NULL,                       -- 검사대 투입 시각
  INDEX idx_products_created (created_at),
  INDEX idx_products_trip (transport_id),
  -- [수정] 기판 판정과 운반 판정이 같아야만 연결됨 → FAIL 기판이 PASS 운반에 실리면 DB가 거부
  --        (transport_id나 verdict가 NULL이면 검사하지 않음)
  FOREIGN KEY (transport_id, verdict) REFERENCES transports(trip_id, verdict)
) ENGINE = InnoDB;


-- ---------------------------------------------------------------------
-- 검사대 판정 (/inspection/result 1건 = 1줄)
-- [수정 2026-12-17] 기본 키를 msg_id로 바꿈
--   - 같은 기판을 재작업 후 다시 검사하면 같은 pcb_id가 다시 옴(정상) → pcb_id는 UNIQUE가 아님
--   - 재전송된 결과는 같은 msg_id라 기본 키에 막혀 한 번만 저장됨
--   - 검사마다 판정이 다를 수 있어서 판정을 검사별로도 남김.
--     products.verdict는 '지금 이 기판의 판정'(최근 검사), inspections.verdict는 '그 검사의 판정'(이력)
-- RETEST(판정 못 함)는 결과로 오지 않으므로 저장하지 않음 (다시 검사해서 PASS/FAIL이 나오면 그때 1줄)
-- ---------------------------------------------------------------------
CREATE TABLE inspections (
  msg_id       VARCHAR(40) PRIMARY KEY,                  -- 예: 'INS-01-20261217-143244-048'
  pcb_id       VARCHAR(20) NOT NULL,
  station_id   VARCHAR(20) NOT NULL,                     -- 예: 'INS-01' (셀이 늘어날 때 구분)
  verdict      ENUM('PASS', 'FAIL') NOT NULL,
  duration_s   DECIMAL(6, 2) NULL,                       -- 검사에 걸린 시간 (평균 사이클 계산)
  inspected_at DATETIME(3) NOT NULL,                     -- header.stamp (셀 PC 시각, NTP 동기화)
  received_at  DATETIME(3) NOT NULL,                     -- 관제가 처음 받은 시각 (늦게 도착한 결과 확인용)
  image_file   VARCHAR(255) NULL,                        -- 셀 PC에 저장된 원본 사진 경로 (추적용)
  INDEX idx_inspections_pcb (pcb_id, inspected_at),      -- 기판별 이력
  INDEX idx_inspections_time (inspected_at),             -- 오늘 검사 수·양품률
  CHECK (duration_s >= 0),
  FOREIGN KEY (pcb_id) REFERENCES products(pcb_id) ON DELETE CASCADE
) ENGINE = InnoDB;


-- 검사 항목별 결과 (실제 12개: 메인 칩, 칩 들뜸, 크리스탈, 콘덴서 2개, USB 칩, 레귤레이터, 퓨즈, OP앰프, 리셋 버튼, ICSP 2개)
CREATE TABLE inspection_checks (
  msg_id     VARCHAR(40) NOT NULL,
  check_key  VARCHAR(30) NOT NULL,                       -- 내부 이름 (예: 'atmega328p'). 화면 이름이 바뀌어도 그대로
  name       VARCHAR(30) NOT NULL,                       -- 화면 이름 (예: '메인 칩')
  result     ENUM('OK', 'NG') NOT NULL,
  score      FLOAT NULL,                                 -- 점수
  threshold  FLOAT NULL,                                 -- 기준값 (점수 < 기준이면 NG, 칩 들뜸만 반대)
  PRIMARY KEY (msg_id, check_key),
  INDEX idx_checks_ng (check_key, result),               -- 항목별 불량 수 집계
  FOREIGN KEY (msg_id) REFERENCES inspections(msg_id) ON DELETE CASCADE
) ENGINE = InnoDB;


-- 검사 사진 (파일은 날짜별 폴더에 저장, DB에는 경로만. 셀은 판정 그림 1장만 보냄)
CREATE TABLE inspection_photos (
  id         INT AUTO_INCREMENT PRIMARY KEY,
  msg_id     VARCHAR(40) NOT NULL,
  kind       VARCHAR(20) NOT NULL,                       -- 판정 그림 / 원본
  file_path  VARCHAR(255) NOT NULL,                      -- 예: captures/2026-12-17/INS-01-20261217-143244-048.jpg
  taken_at   DATETIME(3) NOT NULL,
  INDEX idx_photos_msg (msg_id),
  FOREIGN KEY (msg_id) REFERENCES inspections(msg_id) ON DELETE CASCADE
) ENGINE = InnoDB;


-- ---------------------------------------------------------------------
-- 로봇암 분류·적재 (슬롯은 판정으로 정해지고, 소요 시간은 시각으로 계산)
-- ---------------------------------------------------------------------
CREATE TABLE arm_sorts (
  id           INT AUTO_INCREMENT PRIMARY KEY,
  -- [수정] UNIQUE 제거: 실패 후 재시도를 새 줄로 남기기 위함 (실패 횟수 집계 가능)
  pcb_id       VARCHAR(20) NOT NULL,
  started_at   DATETIME NOT NULL,
  finished_at  DATETIME NULL,                            -- 적재 완료
  status       ENUM('진행 중', '적재 완료', '실패') NOT NULL,
  INDEX idx_arm_pcb (pcb_id),
  -- [수정] ON DELETE CASCADE: 제품을 지우면 분류 기록도 같이 지워짐
  FOREIGN KEY (pcb_id) REFERENCES products(pcb_id) ON DELETE CASCADE
) ENGINE = InnoDB;


-- ---------------------------------------------------------------------
-- 비상 정지 기록 (released_at이 NULL인 줄이 있으면 정지 중)
--   서버를 다시 켜도 정지 상태가 유지되도록 하기 위함
--   정지 중일 때 새 줄을 또 넣지 않는 것은 앱(app.py)에서 확인
-- ---------------------------------------------------------------------
CREATE TABLE estop_events (
  id           INT AUTO_INCREMENT PRIMARY KEY,
  pressed_at   DATETIME NOT NULL,
  released_at  DATETIME NULL
) ENGINE = InnoDB;
