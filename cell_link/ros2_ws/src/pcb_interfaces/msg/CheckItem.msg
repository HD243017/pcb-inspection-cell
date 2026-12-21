# 검사 항목 하나
string name              # 화면 이름. 예 "메인 칩"
string result            # PENDING / OK / NG
string key               # 내부 이름 (rois.json). 예 "atmega328p"
float32 score            # 점수. 점수 < threshold 이면 NG (chip_lifted 만 반대: 높이 > threshold 이면 NG)
float32 threshold        # 기준값
