# data/ — 실행하면 쌓이는 것 (git 에 올리지 않음)

| 폴더·파일 | 무엇 | 만드는 것 |
| --- | --- | --- |
| `station_data/YYYYMMDD/` | 운용 검사 사진(`_raw.png`, `_parts.jpg`, `_anom.jpg`). 사진 서버 루트 | 검사대(`inspection/station_core.py`) |
| `station_data/results.csv` | 운용 검사 기록 (PASS/FAIL/RETEST 모두) | 검사대 |
| `station_data/outbox.jsonl` | 관제 ACK 를 아직 못 받은 결과 | 검사대 |
| `shots/` | 개발 촬영 원본 (`desk_inspect.py live`) | 개발 |
| `desk_results.csv` | 개발 촬영 기록 (bank 를 만들 때 정상 사진 목록으로 씀) | 개발 |
| `parts_results.csv` | 개발 촬영 때 부품 판정 기록 | 개발 |
| `eval/` | 평가·분석 출력 (eval_summary.csv, eval_fail/, ROI 그림, figs/) | `parts_inspect.py eval`, dev_tools |
| `logs/` | rosbridge 로그 | `start_cell.sh` |

CSV 에 적힌 사진 경로(`shots/...`, 예전 윈도우 `shots\...`)는 이 폴더 기준이다(`paths.resolve_data`).
