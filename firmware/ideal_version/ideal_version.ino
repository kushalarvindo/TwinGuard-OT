#define TRIG       16
#define ECHO       18
#define FLOAT_PIN  27
#define PUMP_RELAY 26

#define RELAY_ON   LOW
#define RELAY_OFF  HIGH

// Float switch in your current mount: LOW = at bottom = normal, HIGH = at top = full
#define FLOAT_FULL HIGH

float EMPTY_CM = 30.0;
float FULL_CM  = 5.0;

const int PUMP_ON_BELOW   = 30;   // % : pump starts at or below this
const int SENSOR_FULL_PCT = 98;   // % : sensor alone says "stop"

const unsigned long MAX_RUN_MS  = 5UL * 60UL * 1000UL;
const unsigned long COOLDOWN_MS = 60UL * 1000UL;
const int MAX_SENSOR_ERRORS = 5;

// How far apart sensor-level and float state are allowed to disagree
// before we call it a mismatch (for your anomaly-detection write-up)
const int MISMATCH_LEVEL_PCT = 50;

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
  bool floatFull = (digitalRead(FLOAT_PIN) == FLOAT_FULL);

  int level = -1;
  bool sensorOk = (distance >= 0);
  if (!sensorOk) {
    sensorErrors++;
  } else {
    sensorErrors = 0;
    float pct = (EMPTY_CM - distance) * 100.0 / (EMPTY_CM - FULL_CM);
    level = (int)constrain(pct, 0, 100);
  }

  bool sensorSaysFull = (level >= SENSOR_FULL_PCT);
  const char* status = "OK";

  // --- Stop conditions, checked in priority order ---
  if (floatFull) {
    setPump(false);
    status = "FLOAT SAFETY: tank full (float at top)";
  }
  else if (sensorSaysFull) {
    setPump(false);
    status = "SENSOR: tank full (level >= 98%)";
  }
  else if (sensorErrors >= MAX_SENSOR_ERRORS) {
    setPump(false);
    status = "SENSOR FAULT: pump stopped";
  }
  else if (pumpOn && millis() - pumpStart > MAX_RUN_MS) {
    setPump(false);
    cooldownUntil = millis() + COOLDOWN_MS;
    status = "MAX RUN TIME: pump stopped";
  }
  else if (millis() < cooldownUntil) {
    setPump(false);
    status = "COOLDOWN";
  }
  else if (sensorOk && !pumpOn && level <= PUMP_ON_BELOW) {
    setPump(true);
    status = "PUMP ON: level low";
  }

  // --- Mismatch check: sensor and float disagreeing strongly ---
  bool mismatch = false;
  if (sensorOk) {
    if (floatFull && level < (100 - MISMATCH_LEVEL_PCT)) mismatch = true;      // float says full, sensor says low
    if (!floatFull && level >= SENSOR_FULL_PCT) mismatch = true;               // sensor says full, float disagrees
  }

  Serial.println("\n--------------------------");
  if (!sensorOk) Serial.println("Ultrasonic: SENSOR ERROR");
  else {
    Serial.print("Distance: "); Serial.print(distance, 1); Serial.println(" cm");
    Serial.print("Water Level: "); Serial.print(level); Serial.println("%");
  }
  Serial.print("Float Switch: "); Serial.println(floatFull ? "FULL (top)" : "normal (bottom)");
  Serial.print("Pump: "); Serial.println(pumpOn ? "ON" : "OFF");
  Serial.print("Status: "); Serial.println(status);
  if (mismatch) Serial.println("** MISMATCH: sensor and float disagree **");
  Serial.println("--------------------------");

  delay(500);
}