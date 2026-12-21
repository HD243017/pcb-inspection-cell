// 검사대 바닥 지그: 받침판 + 깔때기 레일 + 스토퍼  (단위 mm)
// OpenSCAD에서 열고 F6(렌더) → File > Export > STL
// 출력: 받침판 바닥을 베드에 두고, 서포트 없음
// 원점 = 스토퍼 면. +x = 로봇암 쪽(입구), y = 좌우(중심 0)
// 덮개·카메라는 이 파일에 없음: 카메라 축은 x = 42.29, 덮개 앞면 안쪽은 x = 88

// ---- 캐리어 치수 (carrier.scad와 같게 유지) ----
CAR_W = 53.34 + 2 * (1.5 + 4);   // 64.34

// ---- 지그 ----
BASE_T     = 5;     // 받침판 두께
STOP_L     = 10;    // 스토퍼 길이
STOP_H     = 5;     // 스토퍼 높이 (받침판 윗면 위). 캐리어 판 모서리만 닿고 USB 잭보다 낮음
RAIL_H     = 2;     // 레일 높이 (캐리어 판 두께 3보다 낮게)
FIT_CLR    = 0.3;   // 맞춤 구간 한쪽 여유 (프린터에 맞게 조정)
FIT_LEN    = 20;    // 딱 맞는 구간 길이
TAPER_END  = 95;    // 깔때기 끝나는 위치
WIDE_EXTRA = 6;     // 입구 쪽 한쪽 여유
BASE_END   = 150;   // 받침판 입구 끝
BASE_HW    = 45;    // 받침판 반폭 (전체 90)
RAIL_OUT   = CAR_W / 2 + WIDE_EXTRA + 6;

A = CAR_W / 2 + FIT_CLR;     // 맞춤 구간 레일 안쪽 반폭
B = CAR_W / 2 + WIDE_EXTRA;  // 입구 쪽 레일 안쪽 반폭

module rail() {
    translate([0, 0, BASE_T - 0.01])
        linear_extrude(height = RAIL_H + 0.01)
            polygon([[0, A], [FIT_LEN, A], [TAPER_END, B], [BASE_END, B],
                     [BASE_END, RAIL_OUT], [0, RAIL_OUT]]);
}

TEST_CUT = false;   // true로 바꾸면 스토퍼 쪽 30mm만 잘라서 맞춤 시험 출력

module jig() union() {
    translate([-STOP_L, -BASE_HW, 0]) cube([BASE_END + STOP_L, 2 * BASE_HW, BASE_T]);
    translate([-STOP_L, -RAIL_OUT, BASE_T - 0.01]) cube([STOP_L, 2 * RAIL_OUT, STOP_H + 0.01]);
    rail();
    mirror([0, 1, 0]) rail();
}

if (TEST_CUT)
    intersection() { jig(); translate([-STOP_L, -BASE_HW, 0]) cube([30 + STOP_L, 2 * BASE_HW, 20]); }
else
    jig();
