// Battery: the 18650 voltage through a divider and the TP4056 charging signal. Options in battery.h.
#include "battery.h"

#if BATT_ENABLED

#include <esp_sleep.h>
#include <esp_system.h>
#include <driver/usb_serial_jtag.h>
#include "power.h"  // deep sleep, woken by the encoder button

namespace {

const uint32_t MEASURE_EVERY_MS = 1000;
const int SAMPLES = 16;          // ADC readings averaged in one measurement
const float SMOOTH = 0.2f;       // each measurement moves the kept voltage by this part: Wi-Fi bursts pull it down for a moment
const int NO_CELL_MV = 2500;     // lower - no cell, or the switch is off (the divider pulls the pin to GND)
const int OVER_BACK_MV = 30;     // the overcharge warning goes away this much below BATT_OVER_MV: no flicker at the edge
const uint32_t EMPTY_HOLD_MS = 30000;  // the cell must stay below BATT_SLEEP_MV this long: not a short dip
// After a reset the USB detector says "connected" until it sees no USB frames for a few ms, and a computer
// needs a moment to find the board again after deep sleep. So a decision at start waits this long.
const uint32_t USB_SETTLE_MS = 1000;

// Charge level of a Li-ion cell by its voltage under a small load. 0% is set at 3.4 V: lower, the board's
// regulator cannot keep 3.3 V any more (the cell's protection cuts off only at ~2.5 V)
const int16_t CURVE[][2] = {
  {4200, 100}, {4150, 95}, {4110, 90}, {4080, 85}, {4020, 80}, {3980, 75}, {3950, 70},
  {3910, 65}, {3870, 60}, {3850, 55}, {3840, 50}, {3820, 45}, {3800, 40}, {3790, 35},
  {3770, 30}, {3750, 25}, {3730, 20}, {3710, 15}, {3690, 10}, {3610, 5}, {3400, 0},
};

float keptMv = 0;   // smoothed voltage; 0 - no cell at the last measurement
bool charging = false;
bool over = false;  // the cell is overcharged
uint32_t lowSince = 0;  // when the cell went below BATT_SLEEP_MV; 0 - it is not
bool emptyAtStart = false;  // the board started with an empty cell: it sleeps right from setup()

// The board's USB is connected to a computer (a charger without data is not seen): then it does not sleep
bool onUsb() { return usb_serial_jtag_is_connected(); }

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
  over = BATT_OVER_MV > 0 && keptMv > (over ? BATT_OVER_MV - OVER_BACK_MV : BATT_OVER_MV);
  bool low = BATT_SLEEP_MV > 0 && keptMv > 0 && keptMv < BATT_SLEEP_MV && !charging && !onUsb();
  if (!low) lowSince = 0;
  else if (!lowSince) lowSince = millis() | 1;
}

void settleUsb() {
  while (millis() < USB_SETTLE_MS) delay(10);
}

}  // namespace

void batteryBegin() {
  analogSetPinAttenuation(BATT_PIN, ADC_11db);  // up to ~3.1 V on the pin: 4.2 V / 2 fits
#if BATT_CHRG_PIN >= 0
  pinMode(BATT_CHRG_PIN, INPUT_PULLUP);  // CHRG is an open drain: it pulls the line low while charging
#endif
  measure();
  // Started with an empty cell (switched on, or woken by the button)? Also after a brown-out reset with a weak
  // cell: at rest, before Wi-Fi, it may read above BATT_SLEEP_MV, but Wi-Fi pulls it down and the board resets
  // again before EMPTY_HOLD_MS - over and over. Decided by the voltage first: right after a reset the USB
  // detector still says "connected", so it is asked after USB_SETTLE_MS.
  bool brownout = esp_reset_reason() == ESP_RST_BROWNOUT;
  auto emptyNow = [&] {
    return BATT_SLEEP_MV > 0 && keptMv > 0 && !charging &&
           (keptMv < BATT_SLEEP_MV || (brownout && keptMv < BATT_WAKE_MV));
  };
  if (emptyNow()) {
    settleUsb();
    measure();
    emptyAtStart = emptyNow() && !onUsb();
  }
}

bool batteryWokeStillLow() {
  if (BATT_SLEEP_MV <= 0 || !(esp_sleep_get_wakeup_causes() & BIT(ESP_SLEEP_WAKEUP_TIMER))) return false;
  if (keptMv == 0 || keptMv >= BATT_WAKE_MV || charging) return false;  // no cell: the board is on USB
  settleUsb();
  return !onUsb();
}

bool batteryEmpty() {
  return emptyAtStart || (lowSince && millis() - lowSince >= EMPTY_HOLD_MS);
}

bool batteryOver() { return over; }

bool batteryCheckOver() {
  keptMv = 0;  // no smoothing with the voltage from before the sleep
  measure();
  return over;
}

// Only the button wakes it, not a turn: a knob bumped in a bag would start the board on an empty cell again and again
void batterySleep() { powerDeepSleep(false, BATT_CHECK_MIN); }

bool batteryPowered() { return keptMv > 0 && !charging && !onUsb(); }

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
  b.over = over;
}

#else

void batteryBegin() {}
void batteryLoop() {}
void batteryView(BatteryView &b) { b = BatteryView{false, 0, 0, false, false}; }
bool batteryOver() { return false; }
bool batteryCheckOver() { return false; }
bool batteryWokeStillLow() { return false; }
bool batteryEmpty() { return false; }
void batterySleep() {}
bool batteryPowered() { return false; }

#endif
