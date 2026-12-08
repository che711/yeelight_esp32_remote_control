// Battery: the 18650 voltage through a divider and the TP4056 charging signal. Options in battery.h.
#include "battery.h"

#if BATT_ENABLED

namespace {

const uint32_t MEASURE_EVERY_MS = 1000;
const int SAMPLES = 16;          // ADC readings averaged in one measurement
const float SMOOTH = 0.2f;       // each measurement moves the kept voltage by this part: Wi-Fi bursts pull it down for a moment
const int NO_CELL_MV = 2500;     // lower - no cell, or the switch is off (the divider pulls the pin to GND)

// Charge level of a Li-ion cell by its voltage under a small load. 0% is set at 3.4 V: lower, the board's
// regulator cannot keep 3.3 V any more (the cell's protection cuts off only at ~2.5 V)
const int16_t CURVE[][2] = {
  {4200, 100}, {4150, 95}, {4110, 90}, {4080, 85}, {4020, 80}, {3980, 75}, {3950, 70},
  {3910, 65}, {3870, 60}, {3850, 55}, {3840, 50}, {3820, 45}, {3800, 40}, {3790, 35},
  {3770, 30}, {3750, 25}, {3730, 20}, {3710, 15}, {3690, 10}, {3610, 5}, {3400, 0},
};

float keptMv = 0;   // smoothed voltage; 0 - no cell at the last measurement
bool charging = false;

int levelOf(int mv) {
  const int n = sizeof(CURVE) / sizeof(CURVE[0]);
  if (mv >= CURVE[0][0]) return 100;
  for (int i = 1; i < n; i++) {
    if (mv >= CURVE[i][0]) {
      int v0 = CURVE[i][0], v1 = CURVE[i - 1][0], p0 = CURVE[i][1], p1 = CURVE[i - 1][1];
      return p0 + (p1 - p0) * (mv - v0) / (v1 - v0);
    }
  }
  return 0;
}

void measure() {
  uint32_t sum = 0;
  for (int i = 0; i < SAMPLES; i++) sum += analogReadMilliVolts(BATT_PIN);
  float mv = sum / (float)SAMPLES * BATT_SCALE;
  if (mv < NO_CELL_MV) keptMv = 0;
  else if (keptMv == 0) keptMv = mv;  // the first measurement after start (or after the switch was turned on)
  else keptMv += (mv - keptMv) * SMOOTH;
#if BATT_CHRG_PIN >= 0
  charging = digitalRead(BATT_CHRG_PIN) == LOW;
#endif
}

}  // namespace

void batteryBegin() {
  analogSetPinAttenuation(BATT_PIN, ADC_11db);  // up to ~3.1 V on the pin: 4.2 V / 2 fits
#if BATT_CHRG_PIN >= 0
  pinMode(BATT_CHRG_PIN, INPUT_PULLUP);  // CHRG is an open drain: it pulls the line low while charging
#endif
  measure();
}

void batteryLoop() {
  static uint32_t at = 0;
  if (millis() - at < MEASURE_EVERY_MS) return;
  at = millis();
  measure();
}

void batteryView(BatteryView &b) {
  b.present = keptMv > 0;
  b.mv = (int)(keptMv + 0.5f);
  b.pct = b.present ? levelOf(b.mv) : 0;
  b.charging = b.present && charging;
}

#else

void batteryBegin() {}
void batteryLoop() {}
void batteryView(BatteryView &b) { b = BatteryView{false, 0, 0, false}; }

#endif
