// Battery power: an 18650 cell with a TP4056 charger module (the one with protection: pads B+ B- OUT+ OUT-).
// The board measures the cell's voltage through a resistor divider on an ADC pin and turns it into a
// charge level. If the TP4056's CHRG pin is wired to the board, it also shows that the cell is charging.
// When the cell is empty the board goes to deep sleep, so it does not run the cell down to the protection's cut-off.
// When the cell is overcharged (a faulty charger) the screen and the page warn; the board cannot stop the charging.
// The wiring is in README.md, "Battery: 18650 and TP4056".
#pragma once
#include <Arduino.h>
#include "config.h"

// ---- Options: override any of them in config.h ----
#ifndef BATT_ENABLED
#define BATT_ENABLED 0       // 1 - the board runs from an 18650 and measures it
#endif
#ifndef BATT_PIN
#define BATT_PIN 3           // the middle of the divider; must be an ADC1 pin (GPIO0-GPIO6 on the ESP32-C6)
#endif
#ifndef BATT_SCALE
#define BATT_SCALE 2.0f      // (R1 + R2) / R2 of the divider; 100k + 100k - 2.0. Tune it by a multimeter
#endif
#ifndef BATT_CHRG_PIN
#define BATT_CHRG_PIN -1     // the TP4056 CHRG pin (low while charging); -1 - not wired
#endif
#ifndef BATT_SLEEP_MV
#define BATT_SLEEP_MV 3350   // below this for 30 s the board goes to deep sleep; 0 - never
#endif
#ifndef BATT_WAKE_MV
#define BATT_WAKE_MV 3600    // from deep sleep the board starts again only above this: the cell was charged
#endif
#ifndef BATT_CHECK_MIN
#define BATT_CHECK_MIN 10    // asleep, the board wakes up this often for a moment to measure the cell
#endif
#ifndef BATT_OVER_MV
#define BATT_OVER_MV 4250    // above this the cell is overcharged: a warning on the screen and the page; 0 - never
#endif

// The sleep without use (power.h) is interrupted this often to look for an overcharge, minutes; 0 - never
const uint32_t BATT_OVER_CHECK_MIN = BATT_OVER_MV > 0 ? BATT_CHECK_MIN : 0;

struct BatteryView {
  bool present;    // a cell is measured (the voltage is above 2.5 V; lower - no cell or the switch is off)
  int mv;          // the cell's voltage, millivolts
  int pct;         // charge level 0-100, from the voltage (approximate)
  bool charging;   // the TP4056 is charging the cell (only with BATT_CHRG_PIN)
  bool over;       // overcharged: above BATT_OVER_MV, until it is 30 mV below it
};

void batteryBegin();               // from setup()
void batteryLoop();                // from loop(): measures once a second
void batteryView(BatteryView &b);  // the last measurement
bool batteryOver();                // the cell is overcharged (as of the last measurement)
bool batteryCheckOver();           // measures anew (after a sleep the kept voltage is old) and tells the same
// Deep sleep:
bool batteryWokeStillLow();        // a check wake-up from deep sleep and the cell is still not charged
bool batteryEmpty();               // the cell is empty (and the board is not on USB from a computer): time to sleep
void batterySleep();               // deep sleep until a check finds the cell charged, or the encoder button is pressed
// Sleep without use (power.h): the board runs from the cell - a cell is measured, it does not charge
// and the board is not on USB from a computer
bool batteryPowered();
