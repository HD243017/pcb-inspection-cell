"""프로젝트 폴더 위치를 한 곳에서 정한다. 어느 폴더에서 실행해도 같은 파일을 쓰게 하기 위함.

각 실행 파일은 맨 위에서 이 파일이 있는 폴더(프로젝트 루트)를 sys.path 에 넣고 `import paths` 한다.
import 하면 코드 폴더(inspection, inspection/vision, cell_link)도 sys.path 에 들어가서
`import desk_inspect`, `import station_link` 처럼 예전 이름 그대로 불러올 수 있다.

  inspection/config/   설정·ROI·지그 자리·카메라 보정
  inspection/banks/    정상 보드 기준 묶음 bank_<조건>/
  data/                실행하면 쌓이는 것 (desk_results.csv, shots/, station_data/, eval/)
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
INSPECTION = os.path.join(ROOT, "inspection")
VISION = os.path.join(INSPECTION, "vision")
CONFIG = os.path.join(INSPECTION, "config")
BANKS = os.path.join(INSPECTION, "banks")
CELL_LINK = os.path.join(ROOT, "cell_link")
DATA = os.path.join(ROOT, "data")
SHOTS = os.path.join(DATA, "shots")            # 개발 촬영(desk_inspect live) 원본
STATION_DATA = os.path.join(DATA, "station_data")  # 운용 결과·사진 (사진 서버 루트)
EVAL = os.path.join(DATA, "eval")              # 평가·분석 출력(CSV, 틀린 사진, ROI 그림)

for _d in (CELL_LINK, VISION, INSPECTION, ROOT):
    if _d not in sys.path:
        sys.path.insert(0, _d)


def config(name):
    return os.path.join(CONFIG, name)


def data(name):
    return os.path.join(DATA, name)


def eval_out(name):
    os.makedirs(EVAL, exist_ok=True)
    return os.path.join(EVAL, name)


def resolve_data(p):
    """CSV 에 적힌 사진 경로를 실제 경로로. 윈도우 '\\' -> '/', 상대 경로(shots/...)는 data/ 기준."""
    if not p:
        return p
    p = p.replace("\\", "/")
    return p if os.path.isabs(p) else os.path.join(DATA, p)


def rel_data(p):
    """CSV 에 적을 때는 data/ 기준 상대 경로로(폴더를 옮겨도 안 깨지게)."""
    a = os.path.abspath(p)
    return os.path.relpath(a, DATA).replace("\\", "/") if a.startswith(DATA + os.sep) else p
