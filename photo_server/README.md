# 검사 사진 서버

셀 PC에서 Python 3.10 이상 표준 라이브러리로 실행한다. 저장소 루트 기준 명령이다.
[설계 문서](../docs/이미지서버_설계.md)의 사진 이름과 날짜 규칙을 따른다.

## 직접 실행

- 로컬 전용은 `python3 photo_server/photo_server.py`, 팀 LAN은 `sh photo_server/start_photo_server.sh`. 종료는 Ctrl+C.
- `curl http://127.0.0.1:8000/health`로 상태, 여유 공간, 오늘 사진 수, 시작 시각을 확인한다.
- GET/HEAD 예시 `http://192.168.0.7:8000/20261217/115520_PCB-02_FAIL_parts.jpg`
- 실제 파일은 data/station_data/YYYYMMDD/ 아래에 둔다. 사진 3종만 제공하며 목록과 내부 기록은 404 처리한다.
- 루프백과 192.168.0.0/24만 허용한다. 인증이 없는 실습망 전용이므로 외부에 공개하지 않는다.
- 접속 기록은 data/photo_access.log에 남긴다(5 MB씩 백업 3개).

## Ubuntu 사용자 서비스

직접 실행을 종료한 후 셀 PC 사용자로 `sh photo_server/install.sh` 실행. 저장소 경로가 바뀌면 재설치한다.
로그인 전 기동에는 `loginctl enable-linger "$USER"`가 필요하다. 재부팅 후 /health 확인.
중지는 `systemctl --user disable --now photo-server.service`.
검사대 담당이 image_base_url을 설정한 뒤 관제 PC에서 실제 image_file URL과 이력 화면을 확인한다.

## 정리

settings.json의 raw_days(30일), view_days(180일), min_free_gb(20 GiB)를 조정한다.
오늘과 미래 폴더는 보호한다. 여유 공간 부족 시 지난 날짜의 원본을 오래된 순으로 추가 삭제한다.
`python3 photo_server/cleanup.py`로 대상 확인. 부족 시 미리보기는 추가 삭제 후보 전체를 표시한다.
`--apply`를 붙이면 실제 삭제한다. 정책 확인 후 `systemctl --user enable --now photo-clean.timer`로 매일 03시 실행한다.
누락된 실행은 활성화 직후 보충될 수 있다. 해제는 `systemctl --user disable --now photo-clean.timer`.

## 검증

`python3 photo_server/test_server.py`로 임시 폴더에서 시험한다.
Windows Python 3.12에서 5개 통과. GET/HEAD, 차단 경로, 상태, 보관 기간, 동시 10개로 1,000회 요청을 확인했다.
작은 시험 파일로 확인한 결과이며 실사진 처리량, Ubuntu 재부팅, 관제 표시, 하루 연속 운전은 현장 확인이 필요하다.
