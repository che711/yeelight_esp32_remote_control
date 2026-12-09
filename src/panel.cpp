// The panel: rotary encoder with a button and a 0.96" OLED. What it does is described in panel.h.
#include "panel.h"

#if PANEL_ENABLED

#include <WiFi.h>
#include <Wire.h>
#include <U8g2lib.h>
#include "battery.h"

#if OLED_SH1106
U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(OLED_FLIP ? U8G2_R2 : U8G2_R0);
#else
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(OLED_FLIP ? U8G2_R2 : U8G2_R0);
#endif

// The lamp takes at most 36 commands a minute from the board (see main.cpp), so the knob does not send every
// click: while it turns, the brightness goes to the lamp at most every SEND_EVERY_MS, and once it stops,
// the final value goes after SEND_IDLE_MS.
const uint32_t SEND_IDLE_MS = 300;
const uint32_t SEND_EVERY_MS = 2000;
const uint32_t LEVEL_SHOW_MS = 1500;   // the big brightness number stays this long after the last click
const uint32_t LONG_PRESS_MS = 700;
const uint32_t DEBOUNCE_MS = 25;
const uint32_t TOAST_MS = 2000;
const uint32_t FRAME_MS = 100;
// While the screen is on, the board reads the lamp's state when it is older than STATE_CACHE_MS (main.cpp),
// but not sooner than SETTLE_MS after any command (an open page usually reads it first, then the board takes
// that reply) and not more often than READ_EVERY_MS (READ_RETRY_MS after the lamp did not answer)
const uint32_t SETTLE_MS = 1500;
const uint32_t READ_EVERY_MS = 2000;
const uint32_t READ_RETRY_MS = 30000;

bool screenFound = false;
bool screenOn = true;
uint32_t inputAt = 0;  // the last turn or press

bool panelScreenFound() { return screenFound; }

// ---------- Encoder ----------

volatile int32_t encClicks = 0;  // clicks not taken by panelLoop yet: + clockwise, - counterclockwise
volatile uint8_t encAB = 3;      // the last state of the A and B lines
volatile int8_t encSub = 0;      // quarter steps since the encoder last rested

// Index: old AB << 2 | new AB. +1 / -1 a quarter step; 0 - no change, or a jump over a state (a bounce)
const int8_t QDEC[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};

void IRAM_ATTR encIsr() {
  uint8_t ab = (digitalRead(ENC_PIN_A) << 1) | digitalRead(ENC_PIN_B);
  encSub += QDEC[(encAB << 2) | ab];
  encAB = ab;
  // A click counts when the encoder comes to rest: both lines high (half-step encoders also rest with both low).
  // Contact bounce adds and takes away quarter steps, they cancel out before that.
  if (ab == 3 || (ENC_HALF_STEP && ab == 0)) {
    const int8_t need = ENC_HALF_STEP ? 1 : 2;
    if (encSub >= need) encClicks++;
    else if (encSub <= -need) encClicks--;
    encSub = 0;
  }
}

int32_t takeClicks() {
  noInterrupts();
  int32_t c = encClicks;
  encClicks = 0;
  interrupts();
  return ENC_REVERSE ? -c : c;
}

// Brightness steps: 0 (off), 1, 5, 10, 15 ... 100
int levelUp(int v) { return v < 1 ? 1 : v < 5 ? 5 : min(100, (v / 5 + 1) * 5); }
int levelDown(int v) { return v <= 1 ? 0 : v <= 5 ? 1 : ((v + 4) / 5 - 1) * 5; }

// ---------- Messages and the lamp ----------

String toastText;
uint32_t toastAt = 0;

void toast(const String &text) {
  toastText = text;
  toastAt = millis() | 1;
}

// The state an action starts from. If the kept state is old, the lamp is asked first (one get_prop).
bool lampReady(LampView &v) {
  if (WiFi.status() != WL_CONNECTED) { toast("no Wi-Fi"); return false; }
  const char *err = refreshProps(false);
  lampView(v);
  if (err) toast(String("lamp: ") + err);
  return !err;
}

bool send(const std::map<String, String> &args) {
  bool ok = runSet(args);
  if (!ok) toast(lastSetSilent ? "lamp: no reply" : "lamp: refused");
  return ok;
}

// ---------- Knob: main light brightness ----------

int knobLevel = -1;  // the brightness the knob points at, 0 - off; -1 - the knob is not in use
int sentLevel = -1;  // the last one sent to the lamp
uint32_t knobAt = 0, sentAt = 0;

void sendLevel(int level) {
  LampView v;
  lampView(v);
  std::map<String, String> a;
  if (level == 0) {
    a["power"] = "off";  // the main light only, the backlight stays as it is
  } else {
    if (!v.mainOn) a["power"] = "on";
    a["bright"] = String(level);
  }
  if (send(a)) {
    assumeProp("main_power", level ? "on" : "off");
    if (level) assumeProp("bright", String(level));
  }
}

void handleKnob() {
  int32_t clicks = takeClicks();
  uint32_t now = millis();
  if (clicks) {
    inputAt = now;
    if (!screenOn && screenFound) oled.setPowerSave(0);
    screenOn = true;
    if (knobLevel < 0) {
      LampView v;
      if (!lampReady(v)) return;
      knobLevel = sentLevel = v.mainOn ? v.bright : 0;
    }
    for (; clicks > 0; clicks--) knobLevel = levelUp(knobLevel);
    for (; clicks < 0; clicks++) knobLevel = levelDown(knobLevel);
    knobAt = now;
  }
  if (knobLevel < 0) return;
  if (knobLevel != sentLevel) {
    if (now - knobAt >= SEND_IDLE_MS || now - sentAt >= SEND_EVERY_MS) {
      int level = knobLevel;
      sendLevel(level);
      sentLevel = level;
      sentAt = millis();
    }
  } else if (now - knobAt >= LEVEL_SHOW_MS) {
    knobLevel = -1;  // back to the state screen
  }
}

// ---------- Button ----------

// Short press: everything off if at least one light is on, otherwise both on (like "Turn everything" on the page)
void pressShort() {
  knobLevel = -1;  // a brightness not sent yet would undo the press
  LampView v;
  if (!lampReady(v)) return;
  bool anyOn = v.mainOn || v.bgOn;
  std::map<String, String> a;
  if (anyOn) {
    if (v.mainOn && v.bright > 1) mainSaved = v.bright;
    a["power"] = "off";
    a["bg_power"] = "off";
  } else {
    a["power"] = "on";
    a["main"] = "restore";
    a["bg_power"] = "on";
    a["hue"] = String(v.hue);
    a["sat"] = String(v.sat);
    a["bg_bright"] = "100";
  }
  if (!send(a)) return;
  assumeProp("main_power", anyOn ? "off" : "on");
  assumeProp("bg_power", anyOn ? "off" : "on");
  assumeProp("bg_flowing", "0");
  if (!anyOn) assumeProp("bright", String(mainSaved));
  toast(anyOn ? "all off" : "all on");
}

// Long press: the backlight on / off
void pressLong() {
  knobLevel = -1;
  LampView v;
  if (!lampReady(v)) return;
  std::map<String, String> a;
  if (v.bgOn) {
    a["bg_power"] = "off";
  } else {
    a["bg_power"] = "on";
    a["hue"] = String(v.hue);
    a["sat"] = String(v.sat);
    a["bg_bright"] = "100";
  }
  if (!send(a)) return;
  assumeProp("bg_power", v.bgOn ? "off" : "on");
  assumeProp("bg_flowing", "0");
  toast(v.bgOn ? "backlight off" : "backlight on");
}

void handleButton() {
  static bool raw = false, stable = false, longDone = false;
  static uint32_t rawAt = 0, downAt = 0;
  uint32_t now = millis();
  bool r = digitalRead(ENC_PIN_SW) == LOW;
  if (r != raw) { raw = r; rawAt = now; }
  if (raw != stable && now - rawAt >= DEBOUNCE_MS) {
    stable = raw;
    inputAt = now;
    if (!screenOn && screenFound) oled.setPowerSave(0);
    screenOn = true;
    if (stable) { downAt = now; longDone = false; }
    else if (!longDone) pressShort();
  }
  if (stable && !longDone && now - downAt >= LONG_PRESS_MS) {
    longDone = true;
    pressLong();
  }
}

// ---------- Screen ----------

String effectName(const LampView &v) {
  if (v.effect == "sleep" && v.sleepLeftS > 0) return "sleep " + String((v.sleepLeftS + 59) / 60) + "m";
  if (!v.flowing) return "color";
  if (v.effect == "on") return "rainbow";
  if (v.effect == "fire") return "campfire";
  if (v.effect == "heart") return "heartbeat";
  if (v.effect == "off" || v.effect == "sleep" || v.effect.length() == 0) return "effect";  // started elsewhere
  return v.effect;
}

// The battery in the top right corner: an icon filled by the charge, and the percent to its left if the
// address leaves room. While charging the fill runs from empty to full; below 10% the icon blinks.
void drawBattery(int leftFree) {
  BatteryView b;
  batteryView(b);
  if (!b.present) return;
  uint32_t tick = millis() / 500;
  const int x = 128 - 14;  // body 12 + tip 2
  if (b.charging || b.pct > 10 || tick % 2) {
    int fill = b.charging ? (tick % 5) * 25 : b.pct;
    oled.drawFrame(x, 2, 12, 8);
    oled.drawBox(x + 12, 4, 2, 4);
    oled.drawBox(x + 2, 4, 8 * fill / 100, 4);
  }
  String t = String(b.pct) + "%";
  oled.setFont(u8g2_font_6x10_tr);
  int tx = x - 2 - oled.getStrWidth(t.c_str());
  if (tx >= leftFree + 3) oled.drawStr(tx, 10, t.c_str());
}

void drawState() {
  LampView v;
  lampView(v);
  bool wifi = WiFi.status() == WL_CONNECTED;

  oled.setFont(u8g2_font_7x13B_tr);
  String top = wifi ? WiFi.localIP().toString() : String("Wi-Fi...");
  oled.drawStr(0, 11, top.c_str());
  drawBattery(oled.getStrWidth(top.c_str()));
  oled.drawHLine(0, 14, 128);

  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(0, 29, "Main");
  oled.drawStr(0, 47, "Back");
  oled.setFont(u8g2_font_7x13B_tr);
  String m = !v.known ? "?" : v.mainOn ? String(v.bright) + "%" : "off";
  oled.drawStr(34, 30, m.c_str());
  if (v.known && v.mainOn) {
    oled.drawFrame(70, 22, 58, 8);
    oled.drawBox(72, 24, 54 * constrain(v.bright, 0, 100) / 100, 4);
  }
  String b = !v.known ? "?" : v.bgOn ? effectName(v) : "off";
  oled.drawStr(34, 48, b.c_str());

  String status;
  if (toastAt && millis() - toastAt < TOAST_MS) status = toastText;
  else if (!wifi) status = "no Wi-Fi";
  else if (v.silent) status = "lamp: no reply";
  else if (!v.known) status = "lamp: waiting";
  else status = "lamp: ok";  // the address to open is in the top line
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(0, 63, status.c_str());
}

void drawLevel(int level) {
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(0, 9, "Main light");
  String t = level ? String(level) + "%" : String("OFF");
  oled.setFont(u8g2_font_logisoso28_tr);
  oled.drawStr((128 - oled.getStrWidth(t.c_str())) / 2, 46, t.c_str());
  oled.drawFrame(0, 54, 128, 10);
  oled.drawBox(2, 56, 124 * level / 100, 6);
}

// Draws into the board's memory and sends the picture to the screen only when it changed (a send takes ~25 ms)
void draw() {
  static uint32_t lastHash = 0, lastAt = 0;
  if (millis() - lastAt < FRAME_MS) return;
  lastAt = millis();
  oled.clearBuffer();
  if (knobLevel >= 0) drawLevel(knobLevel);
  else drawState();
  const uint8_t *p = oled.getBufferPtr();
  uint32_t h = 2166136261u;  // FNV-1a
  for (int i = 0; i < 128 * 64 / 8; i++) h = (h ^ p[i]) * 16777619u;
  if (h != lastHash) {
    lastHash = h;
    oled.sendBuffer();
  }
}

// While the screen is on, it shows the lamp's state: read it again when it is old
void keepStateFresh() {
  static uint32_t triedAt = 0;
  static bool failed = false;
  uint32_t now = millis();
  if (!screenOn || knobLevel >= 0 || WiFi.status() != WL_CONNECTED) return;
  if (now - lampCmdAt < SETTLE_MS) return;
  if (triedAt && now - triedAt < (failed ? READ_RETRY_MS : READ_EVERY_MS)) return;
  triedAt = now | 1;
  failed = refreshProps(false) != nullptr;  // sends nothing while the kept state is fresh
}

// ---------- setup / loop ----------

void panelBegin() {
  pinMode(ENC_PIN_A, INPUT_PULLUP);
  pinMode(ENC_PIN_B, INPUT_PULLUP);
  pinMode(ENC_PIN_SW, INPUT_PULLUP);
  encAB = (digitalRead(ENC_PIN_A) << 1) | digitalRead(ENC_PIN_B);
  attachInterrupt(digitalPinToInterrupt(ENC_PIN_A), encIsr, CHANGE);
  attachInterrupt(digitalPinToInterrupt(ENC_PIN_B), encIsr, CHANGE);
  inputAt = millis();

  Wire.begin(OLED_SDA, OLED_SCL);
  Wire.beginTransmission(OLED_ADDR);
  screenFound = Wire.endTransmission() == 0;
  if (!screenFound) {
    Serial.printf("panel: no screen at 0x%02X (SDA %d, SCL %d), the encoder works without it\n",
                  OLED_ADDR, OLED_SDA, OLED_SCL);
    return;
  }
  oled.setI2CAddress(OLED_ADDR * 2);
  oled.setBusClock(400000);
  oled.begin();
  oled.clearBuffer();
  oled.setFont(u8g2_font_7x13B_tr);
  oled.drawStr(0, 24, "Connecting to");
  oled.drawStr(0, 40, WIFI_SSID);
  oled.sendBuffer();
}

void panelGoodbye(const char *line1, const char *line2) {
  if (!screenFound) return;
  oled.setPowerSave(0);
  oled.clearBuffer();
  oled.setFont(u8g2_font_7x13B_tr);
  oled.drawStr(0, 24, line1);
  oled.drawStr(0, 40, line2);
  oled.sendBuffer();
  delay(3000);
  oled.setPowerSave(1);  // a lit OLED would keep drawing current in deep sleep
}

void panelLoop() {
  handleButton();
  handleKnob();
  if (SCREEN_SLEEP_S && screenOn && knobLevel < 0 && millis() - inputAt > SCREEN_SLEEP_S * 1000UL) {
    screenOn = false;
    if (screenFound) oled.setPowerSave(1);
  }
  if (screenOn && screenFound) draw();
  keepStateFresh();
}

#else

void panelBegin() {}
void panelLoop() {}
bool panelScreenFound() { return false; }
void panelGoodbye(const char *, const char *) {}

#endif
