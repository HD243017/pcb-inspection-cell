# 판정 그림 (기판 1장마다 한 번, result 바로 앞)
std_msgs/Header header
string product_id
sensor_msgs/CompressedImage image    # JPEG, 가로 640px
string msg_id            # 같은 검사의 InspectionResult.msg_id
