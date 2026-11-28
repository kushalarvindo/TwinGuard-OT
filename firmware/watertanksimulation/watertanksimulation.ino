  // ---------- PINS ----------
#define TRIG       16
#define ECHO       18
#define FLOAT_PIN  27
#define PUMP_RELAY 26

// Relay: most modules turn ON when the pin is LOW
#define RELAY_ON   LOW
#define RELAY_OFF  HIGH

// Float switch: which pin state means "water too high"?
// If lifting the float does NOT stop the pump, change LOW to HIGH.
#define FLOAT_TRIGGERED LOW

// ---------- TANK CALIBRATION (cm) ----------
float EMPTY_CM = 30.0;
float FULL_CM  = 5.0;

// ---------- CONTROL ----------
const int PUMP_ON_BELOW  = 30;   // % : pump starts at or below this
const int PUMP_OFF_ABOVE = 80;   // % : pump stops at or above this

// ---------- SAFETY ----------
const unsigned long MAX_RUN_MS   = 5UL * 60UL * 1000UL;  // 5 min max run
const unsigned long COOLDOWN_MS  = 60UL * 1000UL;        // rest after a timeout
const int MAX_SENSOR_ERRORS = 5;

bool pumpOn = false;
unsigned long pumpStart = 0;
unsigned long cooldownUntil = 0;
int sensorErrors = 0;

float readCm() {
  digitalWrite(TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG, LOW);
  long t = pulseIn(ECHO, HIGH, 30000);
  if (t == 0) return -1;
  return t * 0.0343 / 2.0;
}

float readMedian() {
  float v[5];
  int count = 0;
  for (int i = 0; i < 5; i++) {
    float d = readCm();
    if (d > 0) v[count++] = d;
    delay(60);
  }
  if (count < 3) return -1;
  for (int i = 0; i < count - 1; i++)
    for (int j = i + 1; j < count; j++)
      if (v[j] < v[i]) { float tmp = v[i]; v[i] = v[j]; v[j] = tmp; }
  return v[count / 2];
}

void setPump(bool on) {
  if (on == pumpOn) return;
  pumpOn = on;
  digitalWrite(PUMP_RELAY, on ? RELAY_ON : RELAY_OFF);
  if (on) pumpStart = millis();
}

void setup() {
  Serial.begin(115200);
  pinMode(TRIG, OUTPUT);
  pinMode(ECHO, INPUT);
  pinMode(FLOAT_PIN, INPUT_PULLUP);
  pinMode(PUMP_RELAY, OUTPUT);
  digitalWrite(PUMP_RELAY, RELAY_OFF);
  digitalWrite(TRIG, LOW);
  Serial.println("WATER LEVEL CONTROLLER STARTED");
}

void loop() {
  float distance = readMedian();
  bool floatTriggered = (digitalRead(FLOAT_PIN) == FLOAT_TRIGGERED);

  int level = -1;
  if (distance < 0) {
    sensorErrors++;
  } else {
    sensorErrors = 0;
    float pct = (EMPTY_CM - distance) * 100.0 / (EMPTY_CM - FULL_CM);
    level = (int)constrain(pct, 0, 100);
  }

  const char* status = "OK";

  // Safety checks come first
  if (floatTriggered) {
    setPump(false);
    status = "FLOAT SAFETY: tank too full";
  } else if (sensorErrors >= MAX_SENSOR_ERRORS) {
    setPump(false);
    status = "SENSOR FAULT: pump stopped";
  } else if (pumpOn && millis() - pumpStart > MAX_RUN_MS) {
    setPump(false);
    cooldownUntil = millis() + COOLDOWN_MS;
    status = "MAX RUN TIME: pump stopped";
  } else if (millis() < cooldownUntil) {
    setPump(false);
    status = "COOLDOWN";
  } else if (level >= 0) {
    if (!pumpOn && level <= PUMP_ON_BELOW) setPump(true);
    else if (pumpOn && level >= PUMP_OFF_ABOVE) setPump(false);
  }

  Serial.println("\n--------------------------");
  if (distance < 0) Serial.println("Ultrasonic: SENSOR ERROR");
  else {
    Serial.print("Distance: "); Serial.print(distance, 1); Serial.println(" cm");
    Serial.print("Water Level: "); Serial.print(level); Serial.println("%");
  }
  Serial.print("Float Switch: "); Serial.println(floatTriggered ? "TRIGGERED" : "normal");
  Serial.print("Pump: "); Serial.println(pumpOn ? "ON" : "OFF");
  Serial.print("Status: "); Serial.println(status);
  Serial.println("--------------------------");

  delay(500);
}