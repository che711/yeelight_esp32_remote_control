// Sleep while the board runs from the battery and nobody uses it. Wi-Fi with the radio always on takes most of
// the cell (see README, "Sleep"), so after LIGHT_SLEEP_S seconds without a turn, a press or a page request:
//   light sleep - the screen and Wi-Fi are off, the board's memory is kept. A turn or a press wakes it in a few
//                 milliseconds, Wi-Fi comes back in 1-3 s, then the turn or press that woke it is carried out.
//   deep sleep  - after DEEP_SLEEP_MIN minutes without use: almost everything is off. A turn or a press starts
//                 the board anew (like switching it on), the one that woke it is not carried out.
// While the board sleeps, the page and the API do not answer. The board does not sleep on USB from a computer
// and while the TP4056 charges (BATT_CHRG_PIN), as with the empty-cell sleep (battery.h).
// Both sleeps are interrupted every BATT_OVER_CHECK_MIN minutes to measure the cell: a cell is usually charged while
// nobody uses the board, and an overcharged one (battery.h) must wake it to show the warning.
#pragma once
#include <Arduino.h>
#include "config.h"

// ---- Options: override any of them in config.h ----
#ifndef LIGHT_SLEEP_S
#define LIGHT_SLEEP_S 120    // light sleep after this many seconds without use; 0 - no light sleep
#endif
#ifndef DEEP_SLEEP_MIN
#define DEEP_SLEEP_MIN 30    // deep sleep after this many minutes without use (light sleep counted); 0 - never
#endif

void powerBegin();         // first in setup(): after a wake from deep sleep the encoder pins go back to the encoder
void powerActivity();      // a turn, a press or a page request: the time without use starts again
uint32_t powerIdleMs();    // how long the board has not been used (0 while it does not sleep at all, e.g. on USB)

enum PowerStep { POWER_STAY, POWER_LIGHT, POWER_DEEP };
PowerStep powerDue();      // from loop(): is it time to sleep?

// Light sleep until the encoder moves, the cell is overcharged or the deep sleep time comes. Wi-Fi must be off before
// it. true - the board must wake up; false - time for deep sleep.
bool powerLightSleep();
// Deep sleep, does not return. turnWakes: a turn wakes the board too, not only a press.
// checkMin > 0: the board also wakes by itself after this many minutes to measure the cell.
void powerDeepSleep(bool turnWakes, uint32_t checkMin);
void powerIdleDeepSleep();   // deep sleep without use: a turn wakes the board, the cell is checked for an overcharge
bool powerWokeToCheck();     // the board woke by itself from powerIdleDeepSleep() to check the cell
