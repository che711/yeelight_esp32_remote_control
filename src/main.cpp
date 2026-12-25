#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include <Update.h>
#include <ArduinoOTA.h>
#include <esp_ota_ops.h>
#include <esp_wifi.h>
#include <esp_system.h>
#include <driver/usb_serial_jtag.h>
#include <map>
#include "config.h"
#include "index_html.h"
#include "icons.h"
#include "panel.h"
#include "battery.h"
#include "power.h"

// Firmware version, shown on the page next to the title. Change it with every release
// (or pass -DFW_VERSION=\"x.y.z\" in build_flags).
#ifndef FW_VERSION
#define FW_VERSION "1.10.0"
#endif

// The password for /api/*: set it in config.h or build_flags; empty - no password
#ifndef API_TOKEN
#define API_TOKEN ""
#endif

// WebServer serves one connection at a time, and for a connection that has sent nothing yet it waits up to 5 s.
// Browsers open spare connections in advance (Chrome does it all the time) and often send nothing on them; while
// the server waits on such a connection every other request stands in line, the page hits its time limit and shows
// "lamp not responding" although the lamp is fine. So a connection that has been silent for SILENT_DROP_MS is
// dropped as soon as another one is waiting. A browser repeats a request that was cut on such a spare connection.
const uint32_t SILENT_DROP_MS = 500;

class LampServer : public WebServer {
public:
  using WebServer::WebServer;
  void handleClient() {
    if (_currentStatus == HC_WAIT_READ && !_currentClient.available() &&
        millis() - _statusChange > SILENT_DROP_MS && _server.hasClient()) {
      _currentClient.stop();
      _currentClient = NetworkClient();
      _currentStatus = HC_NONE;
    }
    WebServer::handleClient();
  }
};

LampServer server(80);
Preferences prefs;  // board memory that survives reboots: scenes are stored here
uint32_t cmdId = 1;
uint32_t lastWifiTry = 0;
// Wi-Fi start diagnostics for /api/system: they show why the page appears late after a restart
uint32_t wifiUpMs = 0;      // board time when the board first got its IP; 0 - not yet
uint32_t wifiDrops = 0;     // disconnects (and failed connection attempts) since the start
int wifiReason = 0;         // the reason of the last of them (see onWifiEvent), 0 - none
bool wifiAsleep = false;    // the board turned Wi-Fi off for light sleep: that disconnect is not a drop
uint32_t lightSleeps = 0;   // light sleeps since the start

// Which effect was started on the backlight and with what settings. The lamp only reports
// "an effect is running or not", but after a page reload the page has to show which one,
// so the board remembers it.
String bgEffect = "off";  // off, on (rainbow), wave, fire, ...
int bgFlowMs = 3000;
int bgFlowHue = 0;
int bgFlowSat = 100;
int bgFlowSwing = 0;       // brightness swing of the color-cycling effects, in percent
int mainSaved = 70;        // main light brightness before dimming: we return to it
uint32_t sleepEndMs = 0;   // board time when the sleep timer turns the backlight off (only used to show the time left)

// Server load: the share of the last 10 seconds the board spent handling requests
uint32_t busyUs = 0;
uint32_t busyWindowStart = 0;
uint8_t busyPct = 0;

// ---------- Talking to the lamp ----------

// Pacing of the commands. The lamp's documented limit is 60 commands per minute. When the board opened a new
// connection for every command, the lamp went silent for about a minute already at ~45 commands per minute;
// over one open connection it took 45 per minute for 3 minutes without a problem (measured on 2026-12-08).
// We keep a short pause between commands and at most 36 commands in any 60 seconds.
const uint32_t CMD_MIN_GAP_MS = 300;
const int CMD_MAX_PER_MIN = 36;
const uint32_t CMD_WAIT_LIMIT_MS = 10000;  // do not block the server longer than this while waiting for a free slot
uint32_t lampSilentAt = 0;  // when the lamp last failed to answer (0 - it answered the last command)
uint32_t lampCmdAt = 0;     // when the last command was sent

// The lamp's properties as the board knows them: get_prop fills them, and the lamp's {"method":"props"}
// notifications on the open connection keep them up to date. /api/state answers from them (see handleState).
const char *const PROP_NAMES[] = {"power", "bright", "ct", "bg_power", "bg_bright", "bg_hue", "bg_sat",
                                  "bg_flowing", "bg_rgb", "main_power"};
const int PROP_N = 10;
String props[PROP_N];
uint32_t propsAt = 0;  // when get_prop last filled them; 0 - not known

// {"method":"props","params":{"ct":6400,"bg_power":"on"}}: takes the known properties from a notification
void onProps(const String &line) {
  if (!propsAt) return;  // nothing known yet: a whole get_prop comes first
  int from = line.indexOf("\"params\":{");
  if (from < 0) return;
  for (int i = 0; i < PROP_N; i++) {
    String tag = String("\"") + PROP_NAMES[i] + "\":";  // with the quote: "power" does not match "bg_power"
    int k = line.indexOf(tag, from);
    if (k < 0) continue;
    k += tag.length();
    int e = k;
    if (line[k] == '"') e = line.indexOf('"', ++k);
    else while (e < (int)line.length() && line[e] != ',' && line[e] != '}') e++;
    if (e > k) props[i] = line.substring(k, e);
  }
}

// One connection to the lamp, kept open (see the pacing note above). If it breaks, the next command opens a new one.
WiFiClient lamp;
String lampLine;  // the incoming line being collected

void lampClose() {
  lamp.stop();
  lampLine = "";
  propsAt = 0;  // notifications may have been missed: the next /api/state asks the lamp
}

bool lampConnect() {
  if (lamp.connected()) return true;
  lampClose();
  // 5 s: if the first packet is lost, the board's network stack sends it again only after 3 s
  if (!lamp.connect(LAMP_IP, LAMP_PORT, 5000)) {
    Serial.println("lamp: no connection (check LAN Control and the IP)");
    return false;
  }
  lamp.setNoDelay(true);
  Serial.println("lamp: connected");
  return true;
}

// Reads what the lamp has sent so far. Notifications are applied on the way; returns true and the line
// when the line with idTag arrives
bool lampRead(const String &idTag, String &reply) {
  while (lamp.available()) {
    char ch = (char)lamp.read();
    if (ch == '\n') {
      String line = lampLine;
      lampLine = "";
      if (idTag.length() && line.indexOf(idTag) >= 0) { reply = line; return true; }
      if (line.indexOf("\"props\"") >= 0) onProps(line);
    } else if (ch != '\r' && lampLine.length() < 1024) {
      lampLine += ch;
    }
  }
  return false;
}

// Sends one command to the lamp and returns the first line of the reply
String sendCmd(const String &method, const String &params) {
  static uint32_t lastCmd = 0;
  static uint32_t times[CMD_MAX_PER_MIN] = {0};  // when the last commands were sent (0 = not used yet)
  static int pos = 0;                            // the slot of the oldest of them
  uint32_t waitStart = millis();
  while (true) {
    uint32_t now = millis();
    bool gapOk = lastCmd == 0 || now - lastCmd >= CMD_MIN_GAP_MS;
    bool rateOk = times[pos] == 0 || now - times[pos] >= 60000;
    if (gapOk && rateOk) break;
    if (now - waitStart > CMD_WAIT_LIMIT_MS) {
      Serial.println("lamp: command limit reached, the command was skipped");
      return "";
    }
    delay(10);
  }
  uint32_t sentAt = millis();
  uint32_t waited = sentAt - waitStart;
  lastCmd = sentAt;
  lampCmdAt = sentAt;
  times[pos] = sentAt;
  pos = (pos + 1) % CMD_MAX_PER_MIN;

  uint32_t id = cmdId++;
  String idTag = String("\"id\":") + id + ",";
  String json = String("{\"id\":") + id + ",\"method\":\"" + method + "\",\"params\":" + params + "}";
  String reply;
  for (int attempt = 0; attempt < 2; attempt++) {
    bool reused = lamp.connected();
    if (!lampConnect()) break;
    lampRead("", reply);  // take in the notifications that came while the connection was idle
    // In one packet: the lamp drops the connection if "\r\n" arrives separately
    bool written = lamp.print(json + "\r\n") > 0;
    // Wait for the reply for up to 3 seconds. Before it the lamp may send {"method":"props",...} notifications:
    // lampRead handles them and waits for the line with our id.
    bool closed = !written;
    uint32_t t0 = millis();
    while (written && millis() - t0 < 3000) {
      if (lampRead(idTag, reply)) break;
      if (!lamp.connected() && !lamp.available()) { closed = true; break; }
      delay(5);
    }
    if (reply.length()) break;
    lampClose();  // the next command starts on a fresh connection
    // The lamp may close a connection that has been open for a while: then the command is repeated once on a
    // new one. A lamp that keeps the connection but does not reply (its limit) is not asked again.
    if (!(closed && reused)) break;
    Serial.println("lamp: the open connection was closed, repeating the command on a new one");
  }
  // Times are board uptime in ms: "waited" is how long the command waited for its turn, the second time is the reply
  Serial.printf("[%lu ms] -> %s  (waited %lu ms)\n[%lu ms] <- %s\n",
                (unsigned long)sentAt, json.c_str(), (unsigned long)waited, (unsigned long)millis(), reply.c_str());
  if (reply.length() == 0) {
    Serial.println("lamp: connected but no reply (maybe the command limit, wait a minute)");
  }
  lampSilentAt = reply.length() ? 0 : (millis() | 1);
  return reply;
}

// From loop(): notifications that come between commands
void lampPoll() {
  if (lamp.connected() || lamp.available()) {
    String unused;
    lampRead("", unused);
  }
}

bool replyOk(const String &reply) {
  return reply.indexOf("\"ok\"") >= 0;
}

// Extracts the values from {"id":1,"result":["60","4500",...]}
int parseResult(const String &reply, String out[], int maxCount) {
  int start = reply.indexOf("\"result\":[");
  if (start < 0) return 0;
  start += 10;
  int end = reply.indexOf(']', start);
  if (end < 0) return 0;
  String list = reply.substring(start, end);
  list.replace("\"", "");

  int count = 0, from = 0;
  while (count < maxCount) {
    int comma = list.indexOf(',', from);
    out[count++] = (comma < 0) ? list.substring(from) : list.substring(from, comma);
    if (comma < 0) break;
    from = comma + 1;
  }
  return count;
}

// ---------- Web server ----------

void handleRoot() {
  server.sendHeader("Cache-Control", "no-cache");
  // Right from flash: send() would copy the page to a String first, and a String holds no more than 65535 bytes -
  // a larger page became an empty reply
  server.send_P(200, "text/html; charset=utf-8", INDEX_HTML, sizeof(INDEX_HTML) - 1);
}

// ---------- Home-screen app (PWA) ----------
// "Add to Home Screen" on a phone takes the name, colors and icon from here; the app opens without the browser bar
const char MANIFEST[] PROGMEM = R"JSON({
  "name": "Yeelight Screen Light Bar Pro (YLTD003)",
  "short_name": "Lamp",
  "start_url": "/",
  "scope": "/",
  "display": "standalone",
  "background_color": "#0d0f24",
  "theme_color": "#0d0f24",
  "icons": [
    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}
  ]
})JSON";

void handleManifest() {
  server.sendHeader("Cache-Control", "max-age=86400");
  server.send(200, "application/manifest+json", MANIFEST);
}

// The icons do not change between firmware versions often: the browser may keep them for a week
void sendIcon(const uint8_t *data, size_t len) {
  server.sendHeader("Cache-Control", "max-age=604800");
  server.send_P(200, "image/png", (const char *)data, len);
}

// ---------- Access to /api/* ----------
// 1. A request from a browser must carry the X-Lamp header; the page sends it with every request.
//    Without this check any web page open on a phone in the same network could switch the lamp with
//    <img src="http://board/api/set?...">. Another site cannot add its own header to a request to the board
//    (the browser would first ask the board for permission, and the board does not give it), and it cannot
//    change the User-Agent. curl and scripts are not browsers, so they need nothing extra.
// 2. If API_TOKEN is set, every request must carry it: the X-Token header or ?token=.
const char *COLLECT_HEADERS[] = {"X-Token", "X-Lamp", "User-Agent"};

// Comparison that takes the same time whatever the first wrong character is
bool sameToken(const String &a, const char *b) {
  size_t n = strlen(b);
  uint8_t diff = a.length() != n;
  for (size_t i = 0; i < n; i++) diff |= (uint8_t)(i < a.length() ? a[i] : 0) ^ (uint8_t)b[i];
  return diff == 0;
}

// 0 - the request may go on, otherwise the HTTP code of the refusal
int accessError() {
  if (server.header("User-Agent").startsWith("Mozilla/") && !server.hasHeader("X-Lamp")) return 403;
  if (API_TOKEN[0] == 0) return 0;
  String t = server.hasHeader("X-Token") ? server.header("X-Token") : server.arg("token");
  return sameToken(t, API_TOKEN) ? 0 : 401;
}

bool allowed() {
  int e = accessError();
  if (e == 403) server.send(403, "application/json", "{\"ok\":false,\"error\":\"browser request without X-Lamp\"}");
  if (e == 401) server.send(401, "application/json", "{\"ok\":false,\"error\":\"token\"}");
  return e == 0;
}

// Registers an /api handler that runs only after the access check
void api(const char *path, HTTPMethod method, void (*handler)()) {
  server.on(path, method, [handler]() { if (allowed()) handler(); });
}

// Every open page asks for the state every 15 s. The board answers from props (kept up to date by the lamp's
// notifications) and asks the lamp with get_prop at most once per STATE_CACHE_MS, however many pages are open.
// The kept state is dropped by any command (applySet) and when the connection to the lamp breaks.
// ?fresh=1 always asks the lamp. After the lamp failed to answer, it is not asked for SILENT_PAUSE_MS:
// asking would only spend its limit.
const uint32_t STATE_CACHE_MS = 30000;
const uint32_t SILENT_PAUSE_MS = 10000;

// While the main light is not dimmed, remember its brightness: "main=restore" and the panel's "all on" return to it.
// The lamp reports the last brightness also while the light is off, so this works right after a start too.
void rememberBright() {
  int br = props[1].toInt();
  if (br > 1) mainSaved = br;
}

// Makes sure props hold the lamp's state: asks the lamp unless the kept state is fresh (see above).
// Returns nullptr if props are good, otherwise why not: "no reply" or "refused". Also used by the panel.
const char *refreshProps(bool fresh) {
  if (!fresh && propsAt && lamp.connected() && millis() - propsAt < STATE_CACHE_MS) {
    rememberBright();  // a notification may have changed it since the last get_prop
    return nullptr;
  }
  if (!fresh && lampSilentAt && millis() - lampSilentAt < SILENT_PAUSE_MS) return "no reply";
  String list;
  for (int i = 0; i < PROP_N; i++) list += String(i ? ",\"" : "[\"") + PROP_NAMES[i] + "\"";
  String reply = sendCmd("get_prop", list + "]");
  String v[PROP_N];
  int n = parseResult(reply, v, PROP_N);
  if (n < 7) {
    propsAt = 0;
    return reply.length() ? "refused" : "no reply";
  }
  for (int i = 0; i < PROP_N; i++) props[i] = i < n ? v[i] : String("");
  propsAt = millis() | 1;
  rememberBright();
  return nullptr;
}

// Seconds until the sleep timer turns the backlight off, 0 - no timer
int sleepLeftS() {
  int32_t left = (bgEffect == "sleep") ? (int32_t)(sleepEndMs - millis()) / 1000 : 0;
  return left > 0 ? left : 0;
}

// The voltage of an overcharged cell in millivolts, 0 - it is not overcharged: the page shows a warning.
// In /api/state too, also when the lamp does not answer: an open page always asks for it
String battOverJson() {
#if BATT_ENABLED
  BatteryView bv;
  batteryView(bv);
  return ",\"batt_over\":" + String(bv.over ? bv.mv : 0);
#else
  return "";
#endif
}

void handleState() {
  const char *err = refreshProps(server.hasArg("fresh"));
  if (err) {
    server.send(200, "application/json", String("{\"ok\":false,\"error\":\"") + err + "\"" + battOverJson() + "}");
    return;
  }
  const String *v = props;  // values the lamp did not return are empty strings
  String j = "{\"ok\":true";
  // On this lamp "power" means "on" if at least one of the two lights (main or backlight) is on.
  // The state of the main light alone is reported by "main_power"; if the lamp did not return it, use "power".
  String mainPower = v[9].length() > 0 ? v[9] : v[0];
  j += ",\"power\":\"" + mainPower + "\"";
  j += ",\"bright\":" + String(v[1].toInt());
  j += ",\"ct\":" + String(v[2].toInt());
  j += ",\"bg_power\":\"" + v[3] + "\"";
  j += ",\"bg_bright\":" + String(v[4].toInt());
  j += ",\"hue\":" + String(v[5].toInt());
  j += ",\"sat\":" + String(v[6].toInt());
  j += ",\"bg_flow\":\"" + v[7] + "\"";  // "1" - an effect is running, "0" - not
  j += ",\"rgb\":" + String(v[8].toInt());  // current backlight color, needed for "lock color"
  j += ",\"effect\":\"" + bgEffect + "\"";                          // which effect was started from this board
  j += ",\"flow_ms\":" + String(bgFlowMs);
  j += ",\"fhue\":" + String(bgFlowHue);
  j += ",\"fsat\":" + String(bgFlowSat);
  j += ",\"swing\":" + String(bgFlowSwing);
  j += ",\"main_saved\":" + String(mainSaved);
  j += ",\"sleep_left\":" + String(sleepLeftS());  // seconds until it turns off
  j += battOverJson();
  j += "}";
  server.send(200, "application/json", j);
}

// Color from hue (0-359) and saturation (0-100) to a 0xRRGGBB number for the lamp's color flow
unsigned long hsvToRgb(int hue, int sat) {
  float c = sat / 100.0f;
  float x = c * (1.0f - fabsf(fmodf(hue / 60.0f, 2.0f) - 1.0f));
  float m = 1.0f - c;
  float r = 0, g = 0, b = 0;
  if (hue < 60)       { r = c; g = x; }
  else if (hue < 120) { r = x; g = c; }
  else if (hue < 180) { g = c; b = x; }
  else if (hue < 240) { g = x; b = c; }
  else if (hue < 300) { r = x; b = c; }
  else                { r = c; b = x; }
  return ((unsigned long)lroundf((r + m) * 255) << 16) |
         ((unsigned long)lroundf((g + m) * 255) << 8) |
          (unsigned long)lroundf((b + m) * 255);
}

// Escapes quotes and backslashes so a network name cannot break the JSON
String jsonEscape(const String &in) {
  String out;
  for (size_t i = 0; i < in.length(); i++) {
    char c = in[i];
    if (c == '"' || c == '\\') { out += '\\'; out += c; }
    else if ((uint8_t)c >= 32) out += c;
  }
  return out;
}

// Why the board started last time: a brown-out means the supply voltage sagged (a weak cell, thin wires)
const char *resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "power-on";
    case ESP_RST_EXT:       return "reset pin";
    case ESP_RST_SW:        return "reboot (button, update)";
    case ESP_RST_PANIC:     return "crash (panic)";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:       return "watchdog (hang)";
    case ESP_RST_DEEPSLEEP: return "wake from deep sleep";
    case ESP_RST_BROWNOUT:  return "brown-out (voltage sagged)";
    default:                return "other";
  }
}

// Board and load information for the System block
void handleSystem() {
  float temp = temperatureRead();
  String j = "{";
  j += "\"version\":\"" FW_VERSION "\"";
  j += ",\"build\":\"" __DATE__ " " __TIME__ "\"";
  j += ",\"chip\":\"" + jsonEscape(ESP.getChipModel()) + "\"";
  j += ",\"cores\":" + String(ESP.getChipCores());
  j += ",\"cpu_mhz\":" + String(ESP.getCpuFreqMHz());
  j += ",\"heap_total\":" + String(ESP.getHeapSize());
  j += ",\"heap_free\":" + String(ESP.getFreeHeap());
  j += ",\"heap_min\":" + String(ESP.getMinFreeHeap());
  j += ",\"sketch\":" + String(ESP.getSketchSize());
  j += ",\"sketch_free\":" + String(ESP.getFreeSketchSpace());  // size of the firmware partition
  const esp_partition_t *run = esp_ota_get_running_partition();
  j += ",\"slot\":\"" + String(run ? run->label : "?") + "\"";  // app0 / app1: changes after every update
  j += ",\"uptime\":" + String(millis() / 1000);
  j += ",\"reset\":\"" + String(resetReasonText()) + "\"";
  j += ",\"reset_code\":" + String((int)esp_reset_reason());
  j += ",\"busy\":" + String(busyPct);
  j += ",\"temp\":" + (isnan(temp) ? String("null") : String(temp, 1));
  j += ",\"ssid\":\"" + jsonEscape(WiFi.SSID()) + "\"";
  j += ",\"rssi\":" + String(WiFi.RSSI());
  j += ",\"ip\":\"" + WiFi.localIP().toString() + "\"";
  j += ",\"mac\":\"" + WiFi.macAddress() + "\"";
  j += ",\"wifi_up_ms\":" + String(wifiUpMs);  // board time when Wi-Fi came up after the start
  j += ",\"wifi_drops\":" + String(wifiDrops) + ",\"wifi_reason\":" + String(wifiReason);
  j += ",\"light_sleeps\":" + String(lightSleeps);
#if BATT_ENABLED
  // The battery fields are there only when the board measures a battery (BATT_ENABLED in battery.h)
  BatteryView bv;
  batteryView(bv);
  if (bv.present) {
    j += ",\"batt_mv\":" + String(bv.mv) + ",\"batt_pct\":" + String(bv.pct);
    j += String(",\"batt_chg\":") + (BATT_CHRG_PIN < 0 ? "null" : bv.charging ? "true" : "false");
  } else {
    j += ",\"batt_mv\":null,\"batt_pct\":null,\"batt_chg\":null";  // no cell, or the switch is off
  }
  j += battOverJson();
#endif
  j += "}";
  server.send(200, "application/json", j);
}

// Scenes are stored on the board as one JSON string; the page builds and parses the list itself
void handleScenesGet() {
  server.send(200, "application/json", prefs.getString("scenes", "[]"));
}

void handleScenesPost() {
  String body = server.arg("plain");
  if (body.length() > 3000 || !body.startsWith("[") || !body.endsWith("]")) {
    server.send(400, "application/json", "{\"ok\":false}");
    return;
  }
  prefs.putString("scenes", body);
  server.send(200, "application/json", "{\"ok\":true}");
}

// ---------- Firmware update over Wi-Fi ----------
// From the page: POST /api/update with the firmware.bin file (multipart). The file goes straight into the free
// app slot of the flash; if it arrives whole, the board switches to it and reboots. A broken or cut-off file is
// not switched to: the board keeps running the old firmware.
//   curl -F "firmware=@.pio/build/esp32-c6-zero/firmware.bin" http://<address>/api/update
// From PlatformIO: pio run -e ota -t upload (ArduinoOTA, see platformio.ini).
String otaError;  // empty - so far so good

// Leaves the Wi-Fi network properly (the router gets a "goodbye"). Without it the router keeps the old entry for
// the board after a restart and does not deliver packets to it: the board had its IP 2.5 s after the start, but
// the page and even ping reached it only after ~40 s (measured on 2026-12-09).
void leaveWifi() {
  WiFi.disconnect(true);
  delay(200);  // let the frame go out
}

void restartBoard() {
  leaveWifi();
  ESP.restart();
}

void handleUpdateUpload() {
  HTTPUpload &up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    otaError = "";
    if (accessError()) { otaError = "access"; return; }  // the reply is sent by handleUpdateDone
    Serial.printf("update: %s\n", up.filename.c_str());
    if (!Update.begin(UPDATE_SIZE_UNKNOWN, U_FLASH)) otaError = Update.errorString();
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (otaError.length() == 0 && Update.write(up.buf, up.currentSize) != up.currentSize) otaError = Update.errorString();
  } else if (up.status == UPLOAD_FILE_END) {
    if (otaError.length() == 0 && !Update.end(true)) otaError = Update.errorString();
    if (otaError.length() == 0) Serial.printf("update: %u bytes written\n", (unsigned)up.totalSize);
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    otaError = "the upload was interrupted";
  }
  if (otaError.length() && otaError != "access" && Update.isRunning()) Update.abort();
}

void handleUpdateDone() {
  if (!allowed()) return;
  if (otaError.length() || !Update.isFinished()) {
    String e = otaError.length() ? otaError : String("no file");
    Serial.println("update failed: " + e);
    server.send(500, "application/json", "{\"ok\":false,\"error\":\"" + jsonEscape(e) + "\"}");
    return;
  }
  server.send(200, "application/json", "{\"ok\":true}");
  delay(300);  // let the reply reach the browser
  restartBoard();
}

// ArduinoOTA: upload from PlatformIO over Wi-Fi. It also announces the board as <WIFI_HOSTNAME>.local (mDNS).
// The password is API_TOKEN, if it is set.
void setupArduinoOta() {
  ArduinoOTA.setHostname(WIFI_HOSTNAME);
  if (API_TOKEN[0]) ArduinoOTA.setPassword(API_TOKEN);
  ArduinoOTA.onStart([] {
    powerActivity();
    Serial.println("ota: start");
  });
  ArduinoOTA.onEnd([] {  // PlatformIO has its "OK" already; ArduinoOTA restarts the board right after this
    Serial.println("ota: done, rebooting");
    leaveWifi();
  });
  ArduinoOTA.onError([](ota_error_t e) { Serial.printf("ota: error %u\n", (unsigned)e); });
  ArduinoOTA.begin();
}

void handleReboot() {
  server.send(200, "application/json", "{\"ok\":true}");
  delay(300);  // let the reply reach the browser
  restartBoard();
}

// ---------- Effects from tables ----------
// An effect step: t - transition time in hundredths of the base time (100 = the whole time),
// rgb - color (0 means "the color from the sliders"), b - brightness in percent of the chosen one.
struct FlowStep { uint16_t t; uint32_t rgb; uint8_t b; };

struct FlowDef {
  const char *name;
  const FlowStep *steps;
  uint8_t n;
  bool once;       // runs once over the given time (sunset, sunrise) instead of looping
  bool offAtEnd;   // the backlight turns off when it finishes
  bool useColor;   // the color comes from the sliders (hue, sat)
  bool swing;      // every second step is dimmed by the "swing" (color-cycling palettes)
  uint16_t minMs;  // no faster steps than this: flashing too often tires the eyes
};

// Candle: one warm color, calm small brightness changes
const FlowStep FLOW_CANDLE[] = {
  {80, 0xFF9329, 90}, {60, 0xFF8A1F, 70}, {110, 0xFF9A30, 95}, {70, 0xFF8C22, 75},
  {100, 0xFF9529, 100}, {65, 0xFF871C, 65}, {90, 0xFF9A33, 88}, {75, 0xFF8F25, 78}};

// Sunset: from warm white to red and fade out; the whole path takes the chosen time
const FlowStep FLOW_SUNSET[] = {
  {15, 0xFFE9C8, 100}, {20, 0xFFB347, 85}, {20, 0xFF7A18, 60},
  {20, 0xE8431A, 35}, {15, 0x8B1A1A, 15}, {10, 0x300606, 2}};

// Sunrise: the reverse path, from dark red to bright warm white
const FlowStep FLOW_SUNRISE[] = {
  {10, 0x300606, 2}, {15, 0x8B1A1A, 15}, {20, 0xE8431A, 35},
  {20, 0xFF7A18, 60}, {20, 0xFFB347, 85}, {15, 0xFFE9C8, 100}};

// Storm: dark blue background and rare short white flashes
const FlowStep FLOW_STORM[] = {
  {120, 0x0B1238, 20}, {3, 0xFFFFFF, 100}, {6, 0x0B1238, 15}, {3, 0xE0E8FF, 90},
  {250, 0x0A0F2E, 12}, {4, 0xFFFFFF, 100}, {10, 0x0B1238, 18}, {150, 0x101C4A, 25}};

// Ocean: green, turquoise, blue and violet slowly flow into each other
const FlowStep FLOW_OCEAN[] = {
  {100, 0x00A8A8, 70}, {120, 0x0066CC, 60}, {100, 0x2A00B8, 55},
  {120, 0x00C878, 70}, {100, 0x00B4D8, 65}, {120, 0x5A1AB8, 55}};

// Lava: dark red, crimson and orange, very slow, with rare bright flashes
const FlowStep FLOW_LAVA[] = {
  {200, 0x8B0000, 35}, {150, 0xC81E00, 55}, {120, 0xFF4500, 80}, {80, 0xFF7A00, 100},
  {160, 0xC81E00, 50}, {220, 0x600000, 25}, {140, 0xE02800, 65}};

// Heartbeat: two fast beats and a pause, color from the sliders
const FlowStep FLOW_HEART[] = {
  {12, 0, 100}, {14, 0, 30}, {12, 0, 85}, {30, 0, 12}, {110, 0, 10}};

// Garland: red, green, gold and blue change sharply (short transition, then a hold)
const FlowStep FLOW_GARLAND[] = {
  {2, 0xFF0000, 100}, {100, 0xFF0000, 100}, {2, 0x00CC00, 100}, {100, 0x00CC00, 100},
  {2, 0xFFCC00, 100}, {100, 0xFFCC00, 100}, {2, 0x0000FF, 100}, {100, 0x0000FF, 100}};

// Police: two red flashes, then two blue ones
const FlowStep FLOW_POLICE[] = {
  {5, 0xFF0000, 100}, {5, 0xFF0000, 1}, {5, 0xFF0000, 100}, {5, 0xFF0000, 1},
  {5, 0x0000FF, 100}, {5, 0x0000FF, 1}, {5, 0x0000FF, 100}, {5, 0x0000FF, 1}};

// Color-cycling palettes: six colors in a loop
const FlowStep FLOW_WARM[] = {
  {100, 0xFF3B00, 100}, {100, 0xFF6A00, 100}, {100, 0xFFA000, 100},
  {100, 0xFFC833, 100}, {100, 0xFF2D55, 100}, {100, 0xFF8A3D, 100}};
const FlowStep FLOW_COLD[] = {
  {100, 0x0066FF, 100}, {100, 0x00B4FF, 100}, {100, 0x00E0D0, 100},
  {100, 0x6A5CFF, 100}, {100, 0x00A0A0, 100}, {100, 0x3AA0FF, 100}};
const FlowStep FLOW_NEON[] = {
  {100, 0xFF00FF, 100}, {100, 0x00FFFF, 100}, {100, 0x39FF14, 100},
  {100, 0xFF1493, 100}, {100, 0x1F51FF, 100}, {100, 0xFFFF00, 100}};
const FlowStep FLOW_PASTEL[] = {
  {100, 0xFFB3BA, 100}, {100, 0xFFDFBA, 100}, {100, 0xFFFFBA, 100},
  {100, 0xBAFFC9, 100}, {100, 0xBAE1FF, 100}, {100, 0xE0BBFF, 100}};

#define FLOW_N(a) ((uint8_t)(sizeof(a) / sizeof((a)[0])))
const FlowDef FLOW_DEFS[] = {
  //  name       steps          step count           once   off at end  color  swing  min, ms
  {"candle",  FLOW_CANDLE,  FLOW_N(FLOW_CANDLE),  false, false, false, false, 50},
  {"sunset",  FLOW_SUNSET,  FLOW_N(FLOW_SUNSET),  true,  true,  false, false, 50},
  {"sunrise", FLOW_SUNRISE, FLOW_N(FLOW_SUNRISE), true,  false, false, false, 50},
  {"storm",   FLOW_STORM,   FLOW_N(FLOW_STORM),   false, false, false, false, 80},
  {"ocean",   FLOW_OCEAN,   FLOW_N(FLOW_OCEAN),   false, false, false, false, 50},
  {"lava",    FLOW_LAVA,    FLOW_N(FLOW_LAVA),    false, false, false, false, 50},
  {"heart",   FLOW_HEART,   FLOW_N(FLOW_HEART),   false, false, true,  false, 50},
  {"garland", FLOW_GARLAND, FLOW_N(FLOW_GARLAND), false, false, false, false, 50},
  {"police",  FLOW_POLICE,  FLOW_N(FLOW_POLICE),  false, false, false, false, 150},
  {"warm",    FLOW_WARM,    FLOW_N(FLOW_WARM),    false, false, false, true,  50},
  {"cold",    FLOW_COLD,    FLOW_N(FLOW_COLD),    false, false, false, true,  50},
  {"neon",    FLOW_NEON,    FLOW_N(FLOW_NEON),    false, false, false, true,  50},
  {"pastel",  FLOW_PASTEL,  FLOW_N(FLOW_PASTEL),  false, false, false, true,  50},
};

const FlowDef *findFlow(const String &name) {
  for (const FlowDef &d : FLOW_DEFS) {
    if (name == d.name) return &d;
  }
  return nullptr;
}

// Builds the chain string for the lamp's color flow
String buildFlow(const FlowDef &d, long baseMs, int br, unsigned long userRgb, int swing) {
  String f;
  for (int i = 0; i < d.n; i++) {
    if (i) f += ",";
    long t = baseMs * d.steps[i].t / 100;
    if (t < d.minMs) t = d.minMs;
    unsigned long rgb = d.steps[i].rgb ? d.steps[i].rgb : userRgb;
    int b = br * d.steps[i].b / 100;
    if (d.swing && (i % 2)) b = b * (100 - swing) / 100;  // swing: every second color is dimmer
    if (b < 1) b = 1;
    // duration, mode 1 (RGB), color, brightness
    f += String(t) + ",1," + String(rgb) + "," + String(b);
  }
  return f;
}

// Command parameters: normally from the request; when a scene is started by name (/api/scene)
// the board builds them itself
std::map<String, String> argOverlay;
bool useOverlay = false;

bool hasA(const char *key) {
  return useOverlay ? argOverlay.count(String(key)) > 0 : server.hasArg(key);
}

String getA(const char *key) {
  if (!useOverlay) return server.arg(key);
  auto it = argOverlay.find(String(key));
  return it == argOverlay.end() ? String("") : it->second;
}

// Applies the parameters to the lamp and returns true if all commands succeeded. The parameters come from
// the request (/api/set?...) or, for a scene by name, from argOverlay
bool lastSetSilent = false;  // the last applySet failed because the lamp did not reply (not because it refused a command)

bool applySet() {
  propsAt = 0;  // the lamp state is about to change: the next /api/state asks the lamp
  bool allOk = true;
  bool lampSilent = false;  // the lamp did not reply at all: no point trying the remaining commands
  auto run = [&](const String &method, const String &params) {
    if (lampSilent) { allOk = false; return; }
    String reply = sendCmd(method, params);
    if (reply.length() == 0) lampSilent = true;
    if (!replyOk(reply)) allOk = false;
  };

  if (hasA("power")) {
    run("set_power", String("[\"") + (getA("power") == "on" ? "on" : "off") + "\",\"smooth\",300]");
  }
  // power=on|off acts on the main light only: the backlight, its effect and its sleep timer keep running
  // (checked on the lamp). main=dim dims the main light to the minimum, main=restore returns the brightness.
  if (hasA("main")) {
    if (getA("main") == "dim") {
      int saved = getA("main_save").toInt();
      if (saved > 1) mainSaved = constrain(saved, 2, 100);
      run("set_bright", "[1,\"smooth\",300]");
    } else {
      run("set_bright", "[" + String(mainSaved) + ",\"smooth\",300]");
    }
  }
  if (hasA("bright")) {
    int v = constrain(getA("bright").toInt(), 1, 100);
    if (v > 1) mainSaved = v;
    run("set_bright", "[" + String(v) + ",\"smooth\",150]");
  }
  if (hasA("ct")) {
    int v = constrain(getA("ct").toInt(), 2700, 6500);
    run("set_ct_abx", "[" + String(v) + ",\"smooth\",150]");
  }
  bool bgDone = false;  // the backlight already got its color and brightness together with turning on
  if (hasA("bg_power") || hasA("bg_flow") || hasA("hue") || hasA("bg_bright") ||
      hasA("bg_sleep")) {
    sleepEndMs = 0;
    bgEffect = "off";  // any of these commands stops the effect on the lamp; starting an effect below records it again
  }
  if (hasA("bg_power")) {
    if (getA("bg_power") == "on") {
      // On this lamp bg_set_power on replies "ok" but does not turn the backlight on.
      // So we turn it on with a scene: it turns the backlight on and sets the color and brightness.
      int hue = hasA("hue") ? constrain(getA("hue").toInt(), 0, 359) : 0;
      int sat = hasA("sat") ? constrain(getA("sat").toInt(), 0, 100) : 100;
      int br  = hasA("bg_bright") ? constrain(getA("bg_bright").toInt(), 1, 100) : 100;
      run("bg_set_scene", "[\"hsv\"," + String(hue) + "," + String(sat) + "," + String(br) + "]");
      bgDone = true;
      // Check that the backlight really turned on; if not, switch it with bg_toggle.
      // bg_check=0 skips the check (the page uses it when it brings the backlight back after turning off the main light).
      if (!lampSilent && getA("bg_check") != "0") {
        String v[1];
        String st = sendCmd("get_prop", "[\"bg_power\"]");
        if (st.length() == 0) lampSilent = true;
        else if (parseResult(st, v, 1) == 1 && v[0] != "on") run("bg_toggle", "[]");
      }
    } else {
      run("bg_set_power", "[\"off\",\"smooth\",300]");
    }
  }
  // Backlight effects: the lamp cycles the colors itself, the board is not needed after the start.
  // We start them with a "cf" scene, like the plain backlight turn-on: it turns the backlight on as well.
  //   bg_flow=on      - color cycling around the rainbow
  //   bg_flow=wave    - wave: brightness smoothly rises and falls in the chosen color (hue, sat)
  //   bg_flow=fire    - campfire: warm orange-red colors with uneven flicker
  //   bg_flow=<name>  - effects from the table above (candle, sunset, sunrise, storm, ocean, lava,
  //                     heartbeat, garland, police)
  //   bg_flow=off     - stop the effect
  if (hasA("bg_flow")) {
    String mode = getA("bg_flow");
    const FlowDef *def = findFlow(mode);
    if (mode == "on" || mode == "wave" || mode == "fire" || def) {
      long flowMs = getA("flow_ms").toInt();
      int stepMs = constrain(flowMs, 500, 30000);            // time of one step
      long totalMs = constrain(flowMs, 10000L, 3600000L);    // total duration of sunset and sunrise
      int br = hasA("bg_bright") ? constrain(getA("bg_bright").toInt(), 1, 100) : 100;
      int hue = hasA("hue") ? constrain(getA("hue").toInt(), 0, 359) : 0;
      int sat = hasA("sat") ? constrain(getA("sat").toInt(), 0, 100) : 100;
      int swing = hasA("swing") ? constrain(getA("swing").toInt(), 0, 90) : 0;
      String flow = "";
      int count = 0;   // 0 - loop forever
      int action = 1;  // what to do after it stops: 1 - stay on the current color, 2 - turn off
      if (mode == "on") {
        const unsigned long colors[] = {0xFF0000, 0xFFFF00, 0x00FF00, 0x00FFFF, 0x0000FF, 0xFF00FF};
        for (int i = 0; i < 6; i++) {
          if (i) flow += ",";
          // duration, mode 1 (RGB), color, brightness (every second color is lower by the swing)
          int bb = (i % 2) ? br * (100 - swing) / 100 : br;
          flow += String(stepMs) + ",1," + String(colors[i]) + "," + String(max(1, bb));
        }
      } else if (mode == "fire") {
        // Colors and brightness are mixed up and durations differ: that makes the flame look alive.
        // The step duration is a share of the chosen time, so the flicker is faster than the color cycling.
        const unsigned long fc[] = {0xFF3C00, 0xFF8C00, 0xFF2800, 0xFFB400, 0xFF5000,
                                    0xFF6A00, 0xFFD23C, 0xFF3200, 0xFF9600, 0xFF4600};
        const int fb[] = {100, 45, 80, 30, 65, 95, 40, 75, 55, 90};      // brightness in percent of the chosen one
        const int ft[] = {15, 30, 20, 40, 12, 25, 35, 18, 28, 22};       // duration in hundredths of a step
        for (int i = 0; i < 10; i++) {
          if (i) flow += ",";
          int t = max(50, stepMs * ft[i] / 100);
          flow += String(t) + ",1," + String(fc[i]) + "," + String(max(1, br * fb[i] / 100));
        }
      } else if (mode == "wave") {
        int lo = max(1, br * 15 / 100);  // the lowest point of the wave
        String rgb = String(hsvToRgb(hue, sat));
        flow = String(stepMs) + ",1," + rgb + "," + String(lo) + "," +
               String(stepMs) + ",1," + rgb + "," + String(br);
      } else {
        flow = buildFlow(*def, def->once ? totalMs : (long)stepMs, br, hsvToRgb(hue, sat), swing);
        if (def->once) {
          count = def->n;  // a single pass: as many steps as in the table
          action = def->offAtEnd ? 2 : 1;
        }
      }
      run("bg_set_scene", "[\"cf\"," + String(count) + "," + String(action) + ",\"" + flow + "\"]");
      bgDone = true;
      bgEffect = mode;
      bgFlowMs = (def && def->once) ? (int)totalMs : stepMs;
      if (mode == "wave" || (def && def->useColor)) {
        bgFlowHue = hue;
        bgFlowSat = sat;
      }
      bgFlowSwing = swing;
    } else if (hasA("hue")) {
      // Leave the effect straight into the wanted color: one scene instead of "stop" + "set color".
      // This saves one command, and every command costs time and a share of the lamp's command limit.
      int hue = constrain(getA("hue").toInt(), 0, 359);
      int sat = hasA("sat") ? constrain(getA("sat").toInt(), 0, 100) : 100;
      int br  = hasA("bg_bright") ? constrain(getA("bg_bright").toInt(), 1, 100) : 100;
      run("bg_set_scene", "[\"hsv\"," + String(hue) + "," + String(sat) + "," + String(br) + "]");
      bgDone = true;
    } else {
      run("bg_stop_cf", "[]");
    }
  }
  // Sleep timer: over N minutes the backlight fades out smoothly. The lamp counts the time itself: a chain of two steps
  // (first the current color and brightness, then a slow fade to the minimum) and the "turn off" action at the end.
  if (hasA("bg_sleep")) {
    int minutes = constrain(getA("bg_sleep").toInt(), 1, 240);
    int hue = hasA("hue") ? constrain(getA("hue").toInt(), 0, 359) : 0;
    int sat = hasA("sat") ? constrain(getA("sat").toInt(), 0, 100) : 100;
    int br  = hasA("bg_bright") ? constrain(getA("bg_bright").toInt(), 1, 100) : 100;
    long ms = minutes * 60000L;
    String rgb = String(hsvToRgb(hue, sat));
    String flow = String("50,1,") + rgb + "," + String(br) + "," + String(ms) + ",1," + rgb + ",1";
    run("bg_set_scene", "[\"cf\",2,2,\"" + flow + "\"]");  // 2 steps, then turn off
    bgDone = true;
    bgEffect = "sleep";
    sleepEndMs = millis() + (uint32_t)ms;
  }
  if (hasA("bg_bright") && !bgDone) {
    int v = constrain(getA("bg_bright").toInt(), 1, 100);
    run("bg_set_bright", "[" + String(v) + ",\"smooth\",150]");
  }
  if (hasA("hue") && !bgDone) {
    int hue = constrain(getA("hue").toInt(), 0, 359);
    int sat = hasA("sat") ? constrain(getA("sat").toInt(), 0, 100) : 100;
    run("bg_set_hsv", "[" + String(hue) + "," + String(sat) + ",\"smooth\",150]");
  }

  lastSetSilent = lampSilent;
  return allOk;
}

void handleSet() {
  bool ok = applySet();
  // "no reply" - the lamp is silent (no connection, or its command limit); "refused" - it answered with an error,
  // for example a brightness command while that light is off
  server.send(200, "application/json", ok ? "{\"ok\":true}"
              : lastSetSilent ? "{\"ok\":false,\"error\":\"no reply\"}" : "{\"ok\":false,\"error\":\"refused\"}");
}

// Applies the given parameters as if they came in /api/set (scenes by name, the panel)
bool runSet(const std::map<String, String> &args) {
  argOverlay = args;
  useOverlay = true;
  bool ok = applySet();
  useOverlay = false;
  argOverlay.clear();
  return ok;
}

// ---------- For the panel (panel.cpp) ----------

void lampView(LampView &v) {
  v.known = props[0].length() > 0;
  v.silent = lampSilentAt != 0;
  v.mainOn = (props[9].length() ? props[9] : props[0]) == "on";  // see handleState about "power"
  v.bright = props[1].toInt();
  v.bgOn = props[3] == "on";
  v.flowing = props[7] == "1";
  v.hue = props[5].toInt();
  v.sat = props[6].length() ? props[6].toInt() : 100;
  v.effect = bgEffect;
  v.sleepLeftS = sleepLeftS();
}

// After a command the board does not take the lamp's notifications until the next get_prop (see onProps),
// so the panel writes down what the command did, and the next get_prop corrects it if needed
void assumeProp(const char *name, const String &value) {
  for (int i = 0; i < PROP_N; i++) {
    if (strcmp(PROP_NAMES[i], name) == 0) props[i] = value;
  }
}

// Extracts a number and a string from a scene record by field name
long sceneNum(const String &obj, const char *key, long def) {
  int i = obj.indexOf(String("\"") + key + "\":");
  if (i < 0) return def;
  i += strlen(key) + 3;
  int j = i;
  while (j < (int)obj.length() && obj[j] != ',' && obj[j] != '}') j++;
  return obj.substring(i, j).toInt();
}

String sceneStr(const String &obj, const char *key) {
  String tag = String("\"") + key + "\":\"";
  int i = obj.indexOf(tag);
  if (i < 0) return "";
  i += tag.length();
  int j = obj.indexOf('"', i);
  return j < 0 ? String("") : obj.substring(i, j);
}

// Starts a saved scene by name: curl "http://address/api/scene?name=Evening"
void handleScene() {
  String name = server.arg("name");
  String list = prefs.getString("scenes", "[]");
  int at = name.length() ? list.indexOf(String("\"n\":\"") + name + "\"") : -1;
  if (at < 0) {
    server.send(404, "application/json", "{\"ok\":false,\"error\":\"scene not found\"}");
    return;
  }
  String obj = list.substring(list.lastIndexOf('{', at), list.indexOf('}', at) + 1);
  String e = sceneStr(obj, "e");
  int hue = constrain(sceneNum(obj, "h", 0), 0, 359);
  int sat = constrain(sceneNum(obj, "s", 100), 0, 100);
  int br = 100;  // the backlight brightness is always 100%; old scenes may still store another value, it is ignored
  long fs = constrain(sceneNum(obj, "fs", 3), 1, 20);
  long fm = constrain(sceneNum(obj, "fm", 10), 1, 30);
  int w = constrain(sceneNum(obj, "w", 0), 0, 90);

  // The same parameters the page sends when it starts a scene.
  // The effect's properties (one-shot, color from the sliders, brightness swing) come from the FLOW_DEFS table,
  // so a new effect does not have to be added here.
  const FlowDef *def = findFlow(e);
  std::map<String, String> a;
  a["bg_bright"] = String(br);
  if (e == "off" || e.length() == 0) {
    a["bg_power"] = "on";
    a["hue"] = String(hue);
    a["sat"] = String(sat);
  } else {
    bool timed = def && def->once;
    a["bg_flow"] = (e == "rainbow") ? String("on") : e;
    a["flow_ms"] = String(timed ? fm * 60000L : fs * 1000L);
    if (e == "wave" || (def && def->useColor)) {
      a["hue"] = String(hue);
      a["sat"] = String(sat);
    }
    if (e == "rainbow" || (def && def->swing)) a["swing"] = String(w);
  }
  bool ok = runSet(a);
  server.send(200, "application/json", String("{\"ok\":") + (ok ? "true" : "false") + ",\"scene\":\"" + jsonEscape(name) + "\"}");
}

// ---------- Wi-Fi ----------

// Disconnect reason: 2/202 - authentication error, 15 - wrong password,
// 201 - network not found, 205 - connection failure
void onWifiEvent(arduino_event_id_t event, arduino_event_info_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    if (wifiAsleep) return;
    wifiDrops++;
    wifiReason = info.wifi_sta_disconnected.reason;
    Serial.printf("\ndisconnect reason: %d\n", wifiReason);
  } else if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP && !wifiUpMs) {
    wifiUpMs = millis() | 1;
  }
}

void connectWifi() {
  WiFi.onEvent(onWifiEvent);
  WiFi.mode(WIFI_STA);
  // No modem sleep: with it the radio dozes between the router's beacons, requests wait up to 300 ms and some
  // are lost - the page "does not answer" now and then. Costs current: about 2x shorter on a battery.
  // The battery is saved by light and deep sleep without use instead (power.h).
  WiFi.setSleep(false);
  WiFi.setHostname(WIFI_HOSTNAME);  // this is how the board appears in the router's list
  WiFi.setTxPower(WIFI_POWER_8_5dBm);  // on this board the radio does not work at full power
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Wi-Fi");
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 20000) {
    delay(300);
    Serial.print('.');
  }
  Serial.println();

  if (WiFi.status() != WL_CONNECTED) {
    // 1 = network not found, 4 = wrong password
    Serial.printf("Wi-Fi status: %d\n", WiFi.status());
    Serial.println("Networks the board can see:");
    WiFi.disconnect();  // scanning does not run while the board is trying to connect
    delay(500);
    int n = WiFi.scanNetworks();
    if (n <= 0) Serial.println("  (nothing found)");
    for (int i = 0; i < n; i++) {
      Serial.printf("  \"%s\"  channel %d  %d dBm\n", WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i));
    }
    WiFi.scanDelete();  // free the memory used for the scan results
  }
}

// ---------- Sleep without use (power.h) ----------

// Light sleep: the screen and Wi-Fi off until the encoder moves (or the cell is overcharged). Back with the same
// memory: the scenes, the effect started from the board, the counters. If no one moves the encoder for DEEP_SLEEP_MIN, deep sleep follows.
void sleepLight() {
  Serial.printf("no use for %u s: light sleep until the encoder moves\n", (unsigned)(powerIdleMs() / 1000));
  Serial.flush();
  int32_t channel = WiFi.channel();
  uint8_t bssid[6] = {0};
  bool known = WiFi.status() == WL_CONNECTED && WiFi.BSSID();
  if (known) memcpy(bssid, WiFi.BSSID(), 6);
  panelSleep();
  lampClose();  // the connection would be dead after the sleep anyway
  // The radio is stopped, but the board's network interface stays: the web server, OTA and mDNS live on as
  // after a usual Wi-Fi drop. (WiFi.disconnect(true) would delete the interface, and mDNS may still use it.)
  wifiAsleep = true;
  WiFi.disconnect();  // the router gets a "goodbye", see leaveWifi()
  delay(200);
  esp_wifi_stop();
  lightSleeps++;
  if (!powerLightSleep()) {  // nobody came: deep sleep
    Serial.printf("no use for %d min: deep sleep until the encoder moves\n", DEEP_SLEEP_MIN);
    Serial.flush();
    powerIdleDeepSleep();
  }
  panelWake();
  wifiAsleep = false;
  esp_wifi_start();
  WiFi.setTxPower(WIFI_POWER_8_5dBm);  // the radio starts at full power again
  WiFi.begin(WIFI_SSID, WIFI_PASS, known ? channel : 0, known ? bssid : nullptr);
  // If the router moved to another channel, loop() tries again in the usual way in 6 s
  lastWifiTry = millis() - 14000;
  Serial.printf("woken by %s, Wi-Fi is coming back\n", batteryOver() ? "an overcharged battery" : "the encoder");
}

void sleepDeep() {
  Serial.printf("no use for %d min: deep sleep until the encoder moves\n", DEEP_SLEEP_MIN);
  Serial.flush();
  panelSleep();
  lampClose();
  leaveWifi();
  powerIdleDeepSleep();
}

// ---------- setup / loop ----------

// The cell is empty: the board sleeps so it does not run the cell down (battery.h)
void sleepForBattery() {
  BatteryView bv;
  batteryView(bv);
  Serial.printf("battery empty (%.2f V): deep sleep, a check every %d min\n", bv.mv / 1000.0f, BATT_CHECK_MIN);
  Serial.flush();
  panelGoodbye("Battery empty", "charge it");
  leaveWifi();
  batterySleep();
}

void setup() {
  // First of all: a check wake-up from deep sleep goes back to sleep at once, without Wi-Fi and the screen, if the
  // cell is still empty (sleep of an empty cell) or is not overcharged (sleep without use)
  powerBegin();
  batteryBegin();
  if (powerWokeToCheck()) {
    if (batteryEmpty()) batterySleep();
    if (!batteryOver()) powerIdleDeepSleep();
  } else if (batteryWokeStillLow()) {
    batterySleep();
  }

  Serial.begin(115200);
  // After a restart the board's USB port does not appear right away: wait for the monitor for up to 8 seconds
  uint32_t t0 = millis();
  // Only when a computer is on the USB port: from a charger or the battery the port never comes up, and the
  // wait only delayed the start by 8.5 s. Right after a reset the USB detector says "connected" for a moment,
  // so during the first second it is not trusted.
  while (!Serial && millis() - t0 < 8000 && (millis() < 1000 || usb_serial_jtag_is_connected())) delay(10);
  if (Serial) delay(500);
  Serial.printf("\nstart, reason: %s (%d)\n", resetReasonText(), (int)esp_reset_reason());

  prefs.begin("lamp", false);  // memory for scenes
  panelBegin();  // encoder and screen (panel.h); the screen shows "connecting" while Wi-Fi connects
  if (batteryEmpty()) sleepForBattery();  // switched on (or woken by the button) with an empty cell
  connectWifi();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Page: http://");
    Serial.println(WiFi.localIP());
    Serial.print("Board MAC: ");
    Serial.println(WiFi.macAddress());
  } else {
    Serial.println("Wi-Fi did not connect, check config.h");
  }

  server.collectHeaders(COLLECT_HEADERS, 3);
  // Any request to the board keeps it awake: an open page asks every 15 s
  server.addMiddleware([](WebServer &, Middleware::Callback next) {
    powerActivity();
    return next();
  });
  server.enableDelay(false);  // the pause is in loop(), outside the load measurement
  server.on("/", HTTP_GET, handleRoot);
  server.on("/manifest.webmanifest", HTTP_GET, handleManifest);
  server.on("/icon-192.png", HTTP_GET, [] { sendIcon(ICON_192, ICON_192_LEN); });
  server.on("/icon-512.png", HTTP_GET, [] { sendIcon(ICON_512, ICON_512_LEN); });
  server.on("/apple-touch-icon.png", HTTP_GET, [] { sendIcon(ICON_192, ICON_192_LEN); });  // iOS asks for it by this name
  server.on("/favicon.ico", HTTP_GET, [] { sendIcon(ICON_192, ICON_192_LEN); });
  api("/api/state", HTTP_GET, handleState);
  api("/api/set", HTTP_GET, handleSet);
  api("/api/system", HTTP_GET, handleSystem);
  api("/api/scene", HTTP_GET, handleScene);
  api("/api/scenes", HTTP_GET, handleScenesGet);
  api("/api/scenes", HTTP_POST, handleScenesPost);
  api("/api/reboot", HTTP_POST, handleReboot);
  server.on("/api/update", HTTP_POST, handleUpdateDone, handleUpdateUpload);  // the access check is inside
  server.begin();
  setupArduinoOta();
}

void loop() {
  uint32_t t0 = micros();
  server.handleClient();
  ArduinoOTA.handle();
  lampPoll();
  panelLoop();
  batteryLoop();
  if (batteryEmpty()) sleepForBattery();
  if (!panelBusy() && !Update.isRunning()) {
    PowerStep step = powerDue();
    if (step == POWER_LIGHT) sleepLight();
    else if (step == POWER_DEEP) sleepDeep();
  }
  busyUs += micros() - t0;
  delay(1);  // give the time to Wi-Fi; not counted as load
  if (millis() - busyWindowStart >= 10000) {
    uint32_t pct = busyUs / ((millis() - busyWindowStart) * 10UL);  // microseconds to percent of the window
    busyPct = pct > 100 ? 100 : pct;
    busyUs = 0;
    busyWindowStart = millis();
  }

  // Every 10 seconds print the status so the address is visible even if the monitor was opened late
  static uint32_t lastInfo = 0;
  if (millis() - lastInfo > 10000) {
    lastInfo = millis();
    if (WiFi.status() == WL_CONNECTED) {
      Serial.printf("Wi-Fi ok, page: http://%s", WiFi.localIP().toString().c_str());
    } else {
      Serial.printf("Wi-Fi not connected, status %d", WiFi.status());
    }
#if BATT_ENABLED
    BatteryView bv;
    batteryView(bv);
    if (bv.present) Serial.printf(", battery %.2f V %d%%%s%s", bv.mv / 1000.0f, bv.pct, bv.charging ? " charging" : "",
                                  bv.over ? " OVERCHARGED, unplug the charger" : "");
    else Serial.print(", no battery");
#endif
    Serial.println();
  }

  if (WiFi.status() != WL_CONNECTED && millis() - lastWifiTry > 20000) {
    lastWifiTry = millis();
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASS);
  }
}
