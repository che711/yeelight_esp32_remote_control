// The panel on the board: a rotary encoder with a button and a 0.96" OLED (SSD1306, 128x64, I2C).
//   turn        - main light brightness (5% per click, 1% at the bottom; below 1% the main light turns off)
//   short press - turn everything off, or everything on if all is off (like the button on the page)
//   long press  - backlight on / off
// The screen shows the board's address and the state of both lights and turns itself off after
// SCREEN_SLEEP_S seconds (an OLED that shows the same picture for days burns in). While the screen is off
// the first turn or press wakes it up: the board first learns the lamp's state, then acts.
// The encoder also wakes the board from light and deep sleep (power.h).
#pragma once
#include <Arduino.h>
#include <map>
#include "config.h"

// ---- Options: override any of them in config.h ----
#ifndef PANEL_ENABLED
#define PANEL_ENABLED 1      // 0 - the board has no encoder and no screen
#endif
#ifndef ENC_PIN_A
#define ENC_PIN_A 0          // encoder CLK
#endif
#ifndef ENC_PIN_B
#define ENC_PIN_B 1          // encoder DT
#endif
#ifndef ENC_PIN_SW
#define ENC_PIN_SW 2         // encoder button SW
#endif
#ifndef ENC_REVERSE
#define ENC_REVERSE 0        // 1 - the brightness goes the wrong way: swap the direction
#endif
#ifndef ENC_HALF_STEP
#define ENC_HALF_STEP 0      // 1 - the brightness changes only every second click: the encoder makes two clicks per signal cycle
#endif
#ifndef OLED_SDA
#define OLED_SDA 18
#endif
#ifndef OLED_SCL
#define OLED_SCL 19
#endif
#ifndef OLED_ADDR
#define OLED_ADDR 0x3C       // some modules use 0x3D
#endif
#ifndef OLED_SH1106
#define OLED_SH1106 0        // 1 - the screen has an SH1106 chip (usually the 1.3" ones): the picture is shifted otherwise
#endif
#ifndef OLED_FLIP
#define OLED_FLIP 0          // 1 - turn the picture by 180 degrees
#endif
#ifndef SCREEN_SLEEP_S
#define SCREEN_SLEEP_S 30    // the screen turns off after this many seconds without the encoder; 0 - never
#endif

void panelBegin();             // from setup(), before Wi-Fi: the screen shows that the board is connecting
void panelLoop();              // from loop()
bool panelScreenFound();       // the screen answered on I2C at start
void panelGoodbye(const char *line1, const char *line2);  // shows a message for 3 s, then turns the screen off
bool panelBusy();              // a press or a brightness is not finished yet: the board must not sleep
void panelSleep();             // before light or deep sleep: the screen off, the encoder's interrupts off
void panelWake();              // after light sleep: the encoder and the screen work again; what woke the board
                               // (a turn or a press) is carried out once Wi-Fi is back

// ---- What the panel takes from main.cpp ----

// The lamp's state as the board knows it (no lamp command is sent for it)
struct LampView {
  bool known;      // the lamp's state has been read at least once
  bool silent;     // the lamp did not answer the last command
  bool mainOn;
  int bright;      // main light brightness, 1-100
  bool bgOn;
  bool flowing;    // an effect is running on the backlight
  int hue, sat;    // backlight color
  String effect;   // the effect started from this board (bgEffect in main.cpp)
  int sleepLeftS;  // seconds until the sleep timer turns the backlight off, 0 - no timer
};
void lampView(LampView &v);
extern uint32_t lampCmdAt;     // when the last command was sent to the lamp (board time, ms)
extern int mainSaved;          // main light brightness to return to
const char *refreshProps(bool fresh);  // asks the lamp if the kept state is old; nullptr - ok, otherwise the error
bool runSet(const std::map<String, String> &args);  // like /api/set with these parameters
extern bool lastSetSilent;     // runSet failed because the lamp did not answer (not because it refused)
void assumeProp(const char *name, const String &value);  // shows a command's result before the lamp confirms it
