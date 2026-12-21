"""
ROS2 맵(.pgm + .yaml)을 대시보드 공정 지도용 PNG로 바꿉니다.

실행:
    python tools/map_to_png.py maps/map1218_clean.yaml
    → static/map.png 저장 + 잘라낸 뒤의 맵 정보 출력

하는 일:
    1. 맵 바깥의 '모르는 곳'(회색) 테두리를 잘라냅니다. (방 부분만 크게 보이게)
    2. 색을 대시보드에 맞게 바꿉니다: 빈 공간 → 흰색, 벽 → 회색, 모르는 곳 → 투명
    3. 잘라낸 만큼 origin을 다시 계산해서 출력합니다. (좌표 변환할 때 이 값을 씁니다)

필요: pip install pillow
맵을 새로 그리면 이 스크립트를 다시 실행하고, 출력된 가로/세로 비율을 style.css의 --map-ratio에 넣으세요.
"""
import sys
from pathlib import Path

from PIL import Image

FREE_COLOR = (255, 255, 255, 255)   # 빈 공간
WALL_COLOR = (138, 150, 168, 255)   # 벽 (style.css의 지도 벽 색 #8a96a8)
UNKNOWN_COLOR = (0, 0, 0, 0)        # 모르는 곳 (투명)


def read_yaml(path):
    """map.yaml에서 필요한 값만 읽습니다 (PyYAML 없이)."""
    info = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        info[key] = value
    origin = [float(v) for v in info["origin"].strip("[]").split(",")]
    return {
        "image": info["image"],
        "resolution": float(info["resolution"]),
        "origin": origin,
        "negate": int(info.get("negate", 0)),
        "occupied_thresh": float(info.get("occupied_thresh", 0.65)),
        "free_thresh": float(info.get("free_thresh", 0.196)),
    }


def main(yaml_path, out_path="static/map.png"):
    meta = read_yaml(yaml_path)
    src = Image.open(Path(yaml_path).parent / meta["image"]).convert("L")
    w, h = src.size
    px = src.load()

    # 점유 확률 계산 (ROS map_server와 같은 방식): 0 = 빈 공간, 1 = 벽
    def kind(v):
        p = v / 255 if meta["negate"] else (255 - v) / 255
        if p > meta["occupied_thresh"]:
            return "wall"
        if p < meta["free_thresh"]:
            return "free"
        return "unknown"

    # 1. 모르는 곳이 아닌 픽셀이 있는 범위만 남김
    known = [(x, y) for y in range(h) for x in range(w) if kind(px[x, y]) != "unknown"]
    left = min(x for x, _ in known)
    right = max(x for x, _ in known)
    top = min(y for _, y in known)
    bottom = max(y for _, y in known)

    # 2. 색 바꾸기
    cw, ch = right - left + 1, bottom - top + 1
    out = Image.new("RGBA", (cw, ch))
    colors = {"free": FREE_COLOR, "wall": WALL_COLOR, "unknown": UNKNOWN_COLOR}
    for y in range(ch):
        for x in range(cw):
            out.putpixel((x, y), colors[kind(px[left + x, top + y])])
    out.save(out_path)

    # 3. 잘라낸 뒤의 origin (origin은 이미지 '왼쪽 아래' 모서리의 좌표)
    res = meta["resolution"]
    ox = meta["origin"][0] + left * res
    oy = meta["origin"][1] + (h - 1 - bottom) * res
    print(f"저장: {out_path}")
    print(f"크기: {cw} x {ch} px  (원본 {w} x {h}, 잘라낸 위치 x {left}~{right}, y {top}~{bottom})")
    print(f"가로/세로 비율 (--map-ratio): {cw / ch:.4f}")
    print(f"resolution: {res}  origin: [{ox:.4f}, {oy:.4f}, {meta['origin'][2]}]")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법: python tools/map_to_png.py <map.yaml> [저장할 png 경로]")
        sys.exit(1)
    main(*sys.argv[1:3])
