// Battery power: an 18650 cell with a TP4056 charger module (the one with protection: pads B+ B- OUT+ OUT-).
// The board measures the cell's voltage through a resistor divider on an ADC pin and turns it into a
// charge level. If the TP4056's CHRG pin is wired to the board, it also shows that the cell is charging.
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

struct BatteryView {
  bool present;    // a cell is measured (the voltage is above 2.5 V; lower - no cell or the switch is off)
  int mv;          // the cell's voltage, millivolts
  int pct;         // charge level 0-100, from the voltage (approximate)
  bool charging;   // the TP4056 is charging the cell (only with BATT_CHRG_PIN)
};

void batteryBegin();               // from setup()
void batteryLoop();                // from loop(): measures once a second
void batteryView(BatteryView &b);  // the last measurement
