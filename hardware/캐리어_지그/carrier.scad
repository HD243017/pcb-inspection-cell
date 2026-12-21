// UNO 1장용 기판 캐리어  (단위 mm)
// OpenSCAD에서 열고 F6(렌더) → File > Export > STL
// 출력: 판 바닥을 베드에 두고, 서포트 없음. PLA, 0.2mm 레이어 권장
// 원점 = UNO 기판 좌하단(DC 잭 쪽 모서리). x = USB → 손잡이 방향

// ---- UNO R3 ----
B_L = 68.58;  B_W = 53.34;
HOLES = [[13.97, 2.54], [15.24, 50.8], [66.04, 7.62], [66.04, 35.56]];  // 실물로 확인할 것

// ---- 캐리어 ----
PLATE_T  = 3;      // 판 두께
FRONT_M  = 8;      // USB 쪽 판 여유 (USB 잭이 판 밖으로 안 나가게)
GAP      = 1.5;    // 기판 가장자리 ~ 프레임 안쪽
ARM_T    = 4;      // ㄷ자 프레임 두께  (그리퍼 벌림이 모자라면 줄이기)
FRAME_H  = 11;     // 판 윗면에서 프레임 높이
ARM_X0   = B_L / 2;  // 프레임 팔 시작 위치 (기판 중앙)
STANDOFF_D = 5;    STANDOFF_H = 4;          // 기판이 앉는 받침
CONE_D0 = 3.0;     CONE_D1 = 1.2;  CONE_H = 4;   // 원뿔 핀 (UNO 구멍 3.2)
HANDLE_L = 25;     HANDLE_W = 20;  HANDLE_H = 8; // 손잡이 (베드에 붙게 z=0부터)

PX0 = -FRONT_M;
PX1 = B_L + GAP + ARM_T;
PY0 = -(GAP + ARM_T);
PY1 = B_W + GAP + ARM_T;
echo(str("판 ", PX1 - PX0, " x ", PY1 - PY0, ", 집게 벌림 필요 폭 ", PY1 - PY0));

$fn = 48;

union() {
    // 판
    translate([PX0, PY0, 0]) cube([PX1 - PX0, PY1 - PY0, PLATE_T]);
    // ㄷ자 프레임: 양쪽 팔 + 뒤 벽
    translate([ARM_X0, PY0, 0])          cube([PX1 - ARM_X0, ARM_T, PLATE_T + FRAME_H]);
    translate([ARM_X0, PY1 - ARM_T, 0])  cube([PX1 - ARM_X0, ARM_T, PLATE_T + FRAME_H]);
    translate([PX1 - ARM_T, PY0, 0])     cube([ARM_T, PY1 - PY0, PLATE_T + FRAME_H]);
    // 손잡이
    translate([PX1 - 0.01, B_W / 2 - HANDLE_W / 2, 0]) cube([HANDLE_L + 0.01, HANDLE_W, HANDLE_H]);
    // 받침 + 원뿔 핀 4개
    for (h = HOLES)
        translate([h[0], h[1], PLATE_T - 0.01]) {
            cylinder(d = STANDOFF_D, h = STANDOFF_H + 0.01);
            translate([0, 0, STANDOFF_H]) cylinder(d1 = CONE_D0, d2 = CONE_D1, h = CONE_H);
        }
}
