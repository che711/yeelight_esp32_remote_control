// Sleep without use: light and deep. What it does is described in power.h.
#include "power.h"
#include <esp_sleep.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include "panel.h"    // the encoder pins wake the board
#include "battery.h"  // the board sleeps only on the battery

namespace {

uint32_t activityAt = 0;
RTC_DATA_ATTR bool idleSleep = false;  // the last deep sleep was the one without use; kept through the sleep

const int WAKE_PINS[] = {ENC_PIN_A, ENC_PIN_B, ENC_PIN_SW};  // the button is the last one

// Deep sleep can be woken only by an LP pin (GPIO0-GPIO7 on the ESP32-C6)
bool lpPin(int pin) { return rtc_gpio_is_valid_gpio((gpio_num_t)pin); }

bool deepWakes() {
  if (!PANEL_ENABLED) return false;
  for (int p : WAKE_PINS) if (lpPin(p)) return true;
  return false;
}

}  // namespace

void powerBegin() {
  activityAt = millis();
  // After deep sleep the wake pins are still in the low-power IO mode, where the encoder cannot read them
  if (PANEL_ENABLED && esp_reset_reason() == ESP_RST_DEEPSLEEP) {
    for (int p : WAKE_PINS) if (lpPin(p)) rtc_gpio_deinit((gpio_num_t)p);
  }
}

void powerActivity() { activityAt = millis(); }

uint32_t powerIdleMs() { return millis() - activityAt; }

PowerStep powerDue() {
  // Without the encoder nothing could wake the board. On USB or while charging the time without use does not run.
  if (!PANEL_ENABLED || !batteryPowered()) {
    activityAt = millis();
    return POWER_STAY;
  }
  uint32_t idle = millis() - activityAt;
  if (LIGHT_SLEEP_S > 0 && idle >= LIGHT_SLEEP_S * 1000UL) return POWER_LIGHT;
  if (DEEP_SLEEP_MIN > 0 && deepWakes() && idle >= DEEP_SLEEP_MIN * 60000UL) return POWER_DEEP;
  return POWER_STAY;
}

bool powerLightSleep() {
  const bool deep = DEEP_SLEEP_MIN > 0 && deepWakes();
  const uint32_t deepMs = DEEP_SLEEP_MIN * 60000UL, checkMs = BATT_OVER_CHECK_MIN * 60000UL;
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  // Each pin wakes the board when it leaves the level it has now: the encoder may rest with a line low
  // (half-step encoders), and a held button wakes it when let go
  for (int p : WAKE_PINS) {
    gpio_wakeup_enable((gpio_num_t)p, digitalRead(p) ? GPIO_INTR_LOW_LEVEL : GPIO_INTR_HIGH_LEVEL);
  }
  esp_sleep_enable_gpio_wakeup();
  bool wake = false, toDeep = false;
  while (!wake && !toDeep) {
    // Up to the deep sleep time, in parts of checkMs: between them the cell is measured
    uint32_t idle = millis() - activityAt;
    uint32_t waitMs = deep ? (idle < deepMs ? deepMs - idle : 0) : checkMs;
    if (checkMs && waitMs > checkMs) waitMs = checkMs;
    if (deep || checkMs) esp_sleep_enable_timer_wakeup(max(waitMs, (uint32_t)1000) * 1000ULL);  // shorter ones are refused
    // ESP_ERR_SLEEP_REJECT: a pin changed while the sleep was being set up - that is a wake by the encoder too
    esp_err_t err = esp_light_sleep_start();
    uint32_t causes = esp_sleep_get_wakeup_causes();
    bool byTimer = err == ESP_OK && (causes & BIT(ESP_SLEEP_WAKEUP_TIMER)) && !(causes & BIT(ESP_SLEEP_WAKEUP_GPIO));
    if (byTimer) delay(10);  // the divider's voltage settles
    wake = !byTimer || batteryCheckOver();
    toDeep = !wake && deep && millis() - activityAt >= deepMs;
  }
  for (int p : WAKE_PINS) {
    gpio_wakeup_disable((gpio_num_t)p);
    gpio_set_intr_type((gpio_num_t)p, GPIO_INTR_DISABLE);  // the encoder's interrupts are set again by panelWake()
  }
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  if (wake) activityAt = millis();
  return wake;
}

void powerDeepSleep(bool turnWakes, uint32_t checkMin) {
  idleSleep = turnWakes;
  esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);
  if (checkMin) esp_sleep_enable_timer_wakeup(checkMin * 60ULL * 1000000ULL);
  if (PANEL_ENABLED) {
    // Internal pull-ups stay on in deep sleep: many encoder modules have no resistor on SW
    esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);
    // After a check wake-up the pins are not set up yet: digitalRead would say "low" for all of them, and the sleep
    // would end at once. The delay is for the lines to rise (a debounce capacitor on the module)
    for (int p : WAKE_PINS) pinMode(p, INPUT_PULLUP);
    delay(10);
    for (int p : WAKE_PINS) {
      if (!lpPin(p) || (!turnWakes && p != ENC_PIN_SW)) continue;
      bool high = digitalRead(p);  // read before the pin goes to the low-power IO mode
      rtc_gpio_pullup_en((gpio_num_t)p);
      rtc_gpio_pulldown_dis((gpio_num_t)p);
      esp_sleep_enable_ext1_wakeup_io(1ULL << p, high ? ESP_EXT1_WAKEUP_ANY_LOW : ESP_EXT1_WAKEUP_ANY_HIGH);
    }
  }
  esp_deep_sleep_start();
}

void powerIdleDeepSleep() { powerDeepSleep(true, BATT_OVER_CHECK_MIN); }

bool powerWokeToCheck() {
  uint32_t causes = esp_sleep_get_wakeup_causes();
  return idleSleep && esp_reset_reason() == ESP_RST_DEEPSLEEP && (causes & BIT(ESP_SLEEP_WAKEUP_TIMER)) &&
         !(causes & BIT(ESP_SLEEP_WAKEUP_EXT1));
}
