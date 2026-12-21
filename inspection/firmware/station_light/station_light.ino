// 검사대 조명: DFR0457 MOSFET + 12V LED바
// 시리얼(115200)로 명령: 1=켜기, 0=끄기, b0~b255=밝기, t=깜빡임 시험. 응답 "LIGHT n"
// 안전: 명령이 10초 동안 없으면 스스로 끈다 (PC 프로그램이 죽어도 LED 가 켜진 채로 남지 않게)
// 검사대 프로그램(station_core.py)은 켜 두는 동안 3초마다 켜기 명령을 다시 보낸다.
const int LED_PIN = 9;     // PWM 핀
int level = 0;
unsigned long lastCmd = 0;
const unsigned long AUTO_OFF_MS = 10000;

void setLevel(int v) {
  level = constrain(v, 0, 255);
  analogWrite(LED_PIN, level);
  Serial.print("LIGHT "); Serial.println(level);   // PC가 응답으로 확인
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  Serial.begin(115200);
  setLevel(0);
  Serial.println("READY");
}

void loop() {
  if (level > 0 && millis() - lastCmd > AUTO_OFF_MS) setLevel(0);   // 안전 끄기
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  lastCmd = millis();
  if (cmd == "1") setLevel(255);
  else if (cmd == "0") setLevel(0);
  else if (cmd.startsWith("b")) setLevel(cmd.substring(1).toInt());
  else if (cmd == "t") {                // 켜고 끄는 시간 확인용
    for (int i = 0; i < 5; i++) { setLevel(255); delay(500); setLevel(0); delay(500); }
  }
  else Serial.println("ERR");
}
