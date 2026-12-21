# 사진 서버 (아직 없음)

검사 사진을 셀 PC 에 두고 관제 PC 가 URL 로 받아 보게 하는 작은 웹 서버. 담당: 사진 서버 팀원.

- 설계·인터페이스·주의점·시작 코드: [docs/이미지서버_설계.md](../docs/이미지서버_설계.md)
- 서버 루트 폴더: `data/station_data/` (검사대가 `YYYYMMDD/HHMMSS_<기판ID>_<결과>_<종류>.jpg|png` 로 저장)
- 포트: 8000. 다 만들면 `inspection/config/station_config.json` 의 `"image_base_url": "http://192.168.0.7:8000/"` 만 넣으면
  결과 메시지의 `image_file` 이 URL 로 바뀐다.
- 실행은 루트의 `start_cell.sh` 에 한 줄 추가해서 같이 켠다.
