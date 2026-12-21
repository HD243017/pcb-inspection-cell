"""시험용 검사 결과 만들기 (검사대·로봇암 없이 관제 연동 시험).

bank_jigcase 의 실제 정상 사진(12/8, 지그+케이스+LED)을 실제 검사 코드(parts_inspect.check_warp)로
처음 보는 보드처럼(같은 보드 사진은 비교에서 뺌) 다시 판정해서 PASS 결과를 만든다.
FAIL 은 같은 사진의 부품 자리에 검은 테이프 같은 사각형을 그려 넣은 **가짜 불량**이다(점수는 실제 검사 코드 값).
RETEST 는 라벨 못 읽음(no_id) 상황을 흉내 낸다(사진·점수 없음).

  cd ~/Desktop/pcb_testing && venv/bin/python sim/make_sim_data.py
  -> sim/data/NNN.json, NNN.jpg  (cell_sim.py 가 순서대로 보냄)
"""
import json
import os
import random
import shutil
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import paths  # noqa: E402,F401  (inspection/vision 을 sys.path 에)
os.chdir(ROOT)
import parts_inspect as pi  # noqa: E402
from checks import to_checks  # noqa: E402  (inspection/checks.py, 검사대와 같은 변환)

OUT = os.path.join(ROOT, "sim", "data")
BANK = "jigcase"
SEED = 1217

# 순서: 정상 위주로 섞고, 가짜 불량 6개, 라벨 못 읽음 2개(바로 뒤에 같은 기판 재검사)
PLAN = ["pass", "pass", "cover_crystal_16mhz", "pass", "retest", "pass", "cover_cap_left", "pass",
        "cover_regulator", "pass", "pass", "cover_atmega328p", "retest", "pass", "cover_icsp_main",
        "pass", "cover_fuse", "pass"]


def fake_tape(img, box_mm, rng):
    """부품 자리를 검은 테이프처럼 덮는다 (실제 불량 시험에서 쓴 검은 테이프 흉내)."""
    v = img.copy()
    x0, y0, x1, y1 = pi._box_px(box_mm, v.shape)
    pad = 6
    x0, y0, x1, y1 = x0 + pad, y0 + pad, x1 - pad, y1 - pad
    patch = np.full((y1 - y0, x1 - x0, 3), 28, np.uint8)
    patch = cv2.add(patch, rng.integers(0, 12, patch.shape, dtype=np.uint8))
    v[y0:y1, x0:x1] = patch
    return v


def main():
    rng = np.random.default_rng(SEED)
    random.seed(SEED)
    rois = pi.load_rois()
    bank = pi.load_bank(BANK, rois)
    if bank is None:
        sys.exit(f"{pi.bank_dir(BANK)} 없음")
    chip_thr = float(bank.thr["chip_height"]["thr"])
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)

    by_board = {}
    for i, r in enumerate(bank.index):
        by_board.setdefault(r["board"], []).append(i)
    boards = sorted(by_board)
    last_board = None
    for n, kind in enumerate(PLAN):
        board = last_board if (PLAN[n - 1] == "retest" and n > 0) else random.choice(boards)
        if kind == "retest":
            board = random.choice(boards)
            case = {"kind": "retest", "product_id": "", "detail": "no_id",
                    "note": f"라벨 못 읽음 흉내 ({board}). 다음 건에서 같은 기판 재검사", "next_board": board}
            json.dump(case, open(os.path.join(OUT, f"{n:03d}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print(f"{n:03d} RETEST no_id ({board})")
            last_board = board
            continue
        i = random.choice(by_board[board])
        row = bank.index[i]
        img = cv2.imread(os.path.join(bank.dir, row["file"]))
        defect = "none"
        if kind.startswith("cover_"):
            defect = kind
            img = fake_tape(img, rois[kind[6:]]["box_mm"], rng)
        idx = bank.allowed(exclude_board=board)        # 처음 보는 보드처럼
        res = pi.check_warp(img, bank.golden, rois, bank, idx)
        chip_h = float(row["chip_h"])
        checks = to_checks(res, chip_h, chip_thr)
        verdict = "FAIL" if any(c["result"] == "NG" for c in checks) else "PASS"
        ng = [c["key"] for c in checks if c["result"] == "NG"]
        head = f"SIM {board}  {verdict}  NG: {', '.join(ng) if ng else 'none'}  chip_h {chip_h:.1f}mm"
        view = pi.draw_parts(img, res, head)
        cv2.putText(view, "SIMULATION", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 6)
        cv2.putText(view, "SIMULATION", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
        small = cv2.resize(view, (640, round(view.shape[0] * 640 / view.shape[1])), interpolation=cv2.INTER_AREA)
        cv2.imwrite(os.path.join(OUT, f"{n:03d}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 85])
        case = {"kind": kind, "product_id": board, "verdict": verdict, "checks": checks, "defect": defect,
                "src": os.path.relpath(os.path.join(pi.bank_dir(BANK), row["file"]), ROOT),
                "duration_s": round(random.uniform(2.4, 2.8), 2)}
        json.dump(case, open(os.path.join(OUT, f"{n:03d}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        kb = os.path.getsize(os.path.join(OUT, f"{n:03d}.jpg")) / 1024
        print(f"{n:03d} {board} {verdict:4s} {defect:22s} NG={ng}  jpg {kb:.0f}KB")
        last_board = board


if __name__ == "__main__":
    main()
