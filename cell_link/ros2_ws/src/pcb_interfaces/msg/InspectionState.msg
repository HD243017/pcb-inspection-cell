# 검사 진행 상태 (1 Hz + 상태가 바뀔 때)
std_msgs/Header header
string product_id        # 지그 안 기판 ID. 모르면 ""
string state             # IDLE / INSPECTING / DONE / RETEST / ERROR
uint8 progress           # 0~100
CheckItem[] checks
string detail            # RETEST·ERROR 이유. 예 "no_id", "camera", "estop"
