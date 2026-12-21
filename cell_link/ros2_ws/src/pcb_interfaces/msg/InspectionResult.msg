# 판정 결과 (판정 1건에 한 번, ACK 가 없으면 같은 msg_id 로 재전송)
std_msgs/Header header
string product_id
string verdict           # PASS / FAIL
CheckItem[] checks
float32 duration_s       # 검사에 걸린 시간 (초)
string msg_id            # 검사 1건 고유 번호. ACK·중복 방지
string station_id        # 예 "INS-01"
string image_file        # 셀 PC 에 저장된 원본 판정 사진 경로
