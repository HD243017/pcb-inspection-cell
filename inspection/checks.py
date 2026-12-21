"""판정 결과(parts_inspect.check_raw 의 res) -> 관제로 보낼 검사 항목 12개 (docs/CELL_PROTOCOL_v2.md 4-2절).

검사대(station_core)와 시험 데이터(sim/make_sim_data.py)가 같은 변환을 쓰도록 여기 한 곳에 둔다.
  - 항목 결과는 parts_inspect 의 판정(verdict)을 그대로 따른다(점수만 보고 다시 판단하지 않는다).
  - icsp_main 은 icsp_main(밝기)과 icsp_main_pins(핀 끝) 중 하나라도 NG 면 NG, 점수는 여유가 적은 쪽.
  - chip_lifted: score = 칩 높이(mm), threshold = 한계. score > threshold 면 NG(다른 항목과 반대 방향).
"""
import parts_inspect as pi

NAMES = [("atmega328p", "메인 칩"), ("chip_lifted", "칩 들뜸"), ("crystal_16mhz", "크리스탈"),
         ("cap_left", "콘덴서(왼쪽)"), ("cap_right", "콘덴서(오른쪽)"), ("usb_chip_16u2", "USB 칩"),
         ("regulator", "레귤레이터"), ("fuse", "퓨즈"), ("opamp", "OP앰프"), ("reset_button", "리셋 버튼"),
         ("icsp_16u2", "ICSP(USB칩)"), ("icsp_main", "ICSP(메인)")]
MERGE = {"icsp_main": ["icsp_main", "icsp_main_pins"]}


def pending():
    """검사 중 화면에 보일 빈 항목."""
    return [{"key": k, "name": n, "result": "PENDING", "score": 0.0, "threshold": 0.0} for k, n in NAMES]


def _num(x, nd):
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return 0.0


def to_checks(res, chip_h=None, chip_thr=None):
    """res: check_raw/check_warp 결과 목록. chip_h·chip_thr 는 res 에 chip_height 가 없을 때(시험 데이터)만 쓴다.
    rois.json 에 없는 항목은 빼고 보낸다(없는 것을 OK 로 꾸미지 않는다)."""
    by = {r["roi"]: r for r in res if r["item"] == "presence"}
    ch = next((r for r in res if r["item"] == "chip_height"), None)
    if ch is not None:
        chip_h = ch["score"]
        chip_thr = ch["thr"] if ch["thr"] not in ("", None) else chip_thr
    out = []
    for key, name in NAMES:
        if key == "chip_lifted":
            if chip_h is None:
                continue                                # 칩 핀을 못 찾음(칩 없음 등) -> 메인 칩 항목이 NG 로 알린다
            ng = chip_thr not in ("", None) and float(chip_h) > float(chip_thr)
            out.append({"key": key, "name": name, "result": "NG" if ng else "OK",
                        "score": _num(chip_h, 2), "threshold": _num(chip_thr, 2)})
            continue
        cand = [by[k] for k in MERGE.get(key, [key]) if k in by]
        if not cand:
            continue
        r = min(cand, key=lambda c: float(c["score"]) - float(c["thr"]))     # 여유가 가장 적은 쪽
        ng = any(c["verdict"] in pi.NG for c in cand)
        out.append({"key": key, "name": name, "result": "NG" if ng else "OK",
                    "score": _num(r["score"], 3), "threshold": _num(r["thr"], 3)})
    return out
