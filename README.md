# Web remote for the Yeelight Screen Light Bar Pro (YLTD003)

An ESP32-C6-Zero board joins your Wi-Fi and controls the lamp over the local network. Open the board's address in a browser on your phone or computer and you get a remote: the main light, the colored backlight, effects and scenes. The same actions are available from a terminal with `curl`.

The project exists because the original remote was lost. The Yeelight cloud is not needed: the board talks to the lamp directly.

## Features

- **Quick controls (top block, always visible):** two power tiles (main light and backlight) and a "Turn everything off / on" button.
- **Main light settings (collapsed):** brightness and color temperature; the header shows the current values. Values set while the light is off are applied when you turn it on from the page.
- **Backlight schemes (open, can be collapsed):** one grid with every backlight scheme: Solid, White, color cycling (Rainbow, Warm, Cold, Neon, Pastel) and effects (Wave, Campfire, Candle, Sunset, Sunrise, Storm, Ocean, Lava, Heartbeat, Garland, Police). A scheme button turns the backlight on by itself; the lit scheme is highlighted, and the collapsed header names it. The main light and the backlight are switched separately: turning the main light off does not touch the backlight or its effect.
- **Backlight settings (collapsed):** "Lock color" (stops an effect on the current color), effect speed, "Brightness swing" for color cycling, color and saturation. A color picked while the backlight is off is used when you turn it on from the page. The backlight brightness is always 100%.
- **Sleep timer:** the backlight fades out over the chosen time (up to 120 minutes on the page, up to 240 through the API).
- **Scenes:** up to 8 saved backlight settings, stored in the board's memory and kept across reboots.
- **System block:** firmware version and build date, chip, uptime and why the board last started (power-on, reboot, crash, watchdog, brown-out), memory, server load, temperature, Wi-Fi (with the number of drops), IP, board reboot. The version is also shown next to the page title.
- **Terminal API block:** ready-made `curl` commands with a copy button.
- **Home-screen app:** "Add to Home Screen" on a phone gives the remote its own icon and opens it without the browser bar.
- **Firmware update over Wi-Fi:** from the System block (pick `firmware.bin`) or from PlatformIO (`pio run -e ota -t upload`, with `--upload-port <address>` for a board at another address).
- **Panel on the board (optional):** a rotary encoder turns the main light brightness and switches everything off with a press; a small screen shows the board's address and the state of both lights. See [Panel: encoder and screen](#panel-encoder-and-screen).
- **Battery (optional):** the board runs from an 18650 cell charged by a TP4056 module; the screen and the System block show the charge, and both the screen and the page warn when a faulty charger overcharges the cell. See [Battery: 18650 and TP4056](#battery-18650-and-tp4056).
- **Sleep on the battery:** after 2 minutes without use the board goes to light sleep, after 30 minutes to deep sleep; a turn or a press of the knob wakes it. See [Sleep](#sleep).
- **Protection:** other web sites cannot switch the lamp through your browser; an optional password (`API_TOKEN`) for the page and the API.

The effects run on the lamp itself; the board only starts them. At any moment the whole backlight shows one color: the lamp cannot show different colors along its length.

## What you need

- A Waveshare ESP32-C6-Zero board.
- A Yeelight Screen Light Bar Pro on the same Wi-Fi network.
- LAN Control enabled for the lamp in the Yeelight app.
- Optional, for the panel: a rotary encoder module with a button (KY-040 or similar) and a 0.96" OLED screen 128x64 with I2C (SSD1306).
- Optional, for battery power: an 18650 cell, a TP4056 charger module with protection (pads `B+ B- OUT+ OUT-`), a switch, a Schottky diode (1N5817, SS14 or similar) and two 100 kΩ resistors.
- [PlatformIO](https://platformio.org/) (pioarduino platform, Arduino framework).
- For the tests and checks: Python 3 and Node.js.

## Setup and build

1. Create `src/config.h`. Do not commit it, it holds your Wi-Fi password:

   ```cpp
   #pragma once
   #define LAMP_IP       "192.168.1.60"   // the lamp's address on your network
   #define LAMP_PORT     55443            // the lamp's control port
   #define WIFI_SSID     "your-network"
   #define WIFI_PASS     "your-password"
   #define WIFI_HOSTNAME "lamp-remote"    // how the board appears in the router's list (and as <name>.local, see below)
   #define API_TOKEN     ""               // optional password for the page and the API, empty - none
   ```

2. `platformio.ini` must have: the board `esp32-c6-devkitc-1`, the flags `-DARDUINO_USB_MODE=1 -DARDUINO_USB_CDC_ON_BOOT=1`, monitor speed 115200 and upload speed 460800, 4 MB flash and the `min_spiffs.csv` partition table (two 1.9 MB firmware slots for updates over Wi-Fi).

3. Build and flash:

   ```
   pio run                      # build
   pio run -t upload            # build and upload to the board
   pio device monitor           # serial monitor
   ```

4. The monitor prints the board's address: `Page: http://<address>`; the screen and the System block show it too. Open it in a browser. The page itself is in English.

   Give the board a fixed address in the router (DHCP reservation), so it does not change after the router restarts.

   The board also announces itself as `http://<WIFI_HOSTNAME>.local` (mDNS), but this works only where the network passes mDNS: many routers block it (client isolation, multicast filtering), and on Linux it needs avahi. If the name does not open, use the IP address.

The first flash after the partition table changed (firmware 1.3.0) must go over USB. The scenes are kept: their memory area did not move.

### Updates over Wi-Fi

After that, USB is not needed:

- **From the page:** System block, "Firmware update": pick `.pio/build/esp32-c6-zero/firmware.bin` (or `firmware.bin` from the GitHub Actions artifact) and press Install. Not `firmware.factory.bin`: that is a full flash image for USB.
- **From PlatformIO:** `pio run -e ota -t upload`. The board's address is `upload_port` in the `[env:ota]` section of `platformio.ini`: put your board's IP there, or add `--upload-port <address>` to the command. With a password: `LAMP_TOKEN=<token> pio run -e ota -t upload`.
- **From a terminal:** `curl -F "firmware=@.pio/build/esp32-c6-zero/firmware.bin" <address>/api/update` (plus `-H "X-Token: <token>"` with a password).

A file that arrives broken or cut off is not switched to: the board keeps running the old firmware. The System block shows which slot is running (`app0` / `app1`): it changes after every update.

### Home-screen app

Open the page on the phone and choose "Add to Home Screen" (Safari: the Share button; Chrome: the ⋮ menu). On iPhone the remote then opens full-screen like an app. On Android over plain `http://` Chrome adds a shortcut with the icon that opens in a browser tab: a full install needs HTTPS, which the board does not have.

The Wi-Fi power is limited to 8.5 dBm: on this board the radio does not work at full power.

## Panel: encoder and screen

The board works without them; if they are connected, the lamp can be controlled without a phone.

| Action | What it does |
| --- | --- |
| Turn | Main light brightness: 1%, 5%, 10% ... 100% (5% per click). Turning down past 1% turns the main light off, turning up from off turns it on. The backlight is not touched. |
| Short press | Everything off. If everything is already off: both lights on (main light at its last brightness), like "Turn everything off / on" on the page. |
| Long press (0.7 s) | Backlight on / off. |

The screen shows the board's address (open it in a browser), the battery icon in the top right corner (if a battery is measured), the main light (`off` or brightness with a bar), the backlight (`off`, `color`, the effect's name or the sleep timer), the battery (`Batt`: the charge in percent and the cell's voltage, `charging` while the TP4056 charges if `BATT_CHRG_PIN` is wired, `no cell` when the switch is off; only with `BATT_ENABLED 1`) and a status line: `lamp: ok`, `lamp: no reply`, `lamp: waiting`, `no Wi-Fi` or what the last press did. While the knob turns, the screen shows the brightness in large digits.

The screen turns off 30 s after the last turn or press, so the picture does not burn into the OLED. Any turn or press turns it on again and acts at once. On the battery the board also sleeps after a while without use, and the knob wakes it: see [Sleep](#sleep). While the screen is off the panel sends the lamp nothing; while it is on, it reads the lamp's state when the kept one is older than 30 s, like an open page.

The knob does not send every click: the lamp takes at most 36 commands a minute from the board. While the knob turns, the brightness goes to the lamp at most every 2 s; when it stops, the last value goes after 0.3 s.

### Panel wiring

Power both modules from **3V3**, not 5V: the encoder module has pull-up resistors to its `+` pin, and 5V on the board's pins damages them.

| Module | Pin | ESP32-C6-Zero |
| --- | --- | --- |
| Encoder | `CLK` | GPIO0 |
| Encoder | `DT` | GPIO1 |
| Encoder | `SW` | GPIO2 |
| Encoder | `+` | 3V3 |
| Encoder | `GND` | GND |
| Screen | `SDA` | GPIO18 |
| Screen | `SCL` | GPIO19 |
| Screen | `VCC` | 3V3 |
| Screen | `GND` | GND |

Where the pins are on the board (from the Waveshare pin list; which end is pin 1 is not stated there, so go by the labels printed on the board):

```text
 Left edge               Right edge
 5V                      TX (GPIO16)
 GND    <- encoder GND   RX (GPIO17)
 3V3    <- encoder +     GPIO14
 GPIO0  <- encoder CLK   GPIO15
 GPIO1  <- encoder DT    GPIO18  -> screen SDA
 GPIO2  <- encoder SW    GPIO19  -> screen SCL
 GPIO3  <- battery       GPIO20
 GPIO4                   GPIO21
 GPIO5                   GPIO22
```

3V3 and GND are on the left edge only: the screen's `VCC` and `GND` go there too, next to the encoder's wires (join them on a breadboard or solder two wires to one pin).

Other pins can be set in `config.h`; GPIO20-22 are free (GPIO3 too, if there is no battery). Do not use:

- GPIO8: the board's RGB LED; it must also be high at reset for the board to enter download mode;
- GPIO9: the BOOT button;
- GPIO12, GPIO13: USB (flashing over USB and the serial monitor stop working);
- GPIO15: a strapping pin (selects the JTAG source at reset).

GPIO4 and GPIO5 work as normal pins; they matter at reset only in the SDIO slave mode, which this firmware does not use.

### Panel settings in `config.h`

All are optional; the defaults are in `src/panel.h`.

```cpp
#define PANEL_ENABLED  1      // 0 - no encoder and no screen
#define ENC_PIN_A      0      // CLK
#define ENC_PIN_B      1      // DT
#define ENC_PIN_SW     2      // the button
#define ENC_REVERSE    0      // 1 - brightness goes the wrong way
#define ENC_HALF_STEP  0      // 1 - the brightness changes only every second click
#define OLED_SDA       18
#define OLED_SCL       19
#define OLED_ADDR      0x3C   // some screens use 0x3D
#define OLED_SH1106    0      // 1 - the screen has an SH1106 chip (the picture is shifted by 2 columns otherwise)
#define OLED_FLIP      0      // 1 - turn the picture by 180 degrees
#define SCREEN_SLEEP_S 30     // the screen turns off after this many seconds; 0 - never
```

If the screen does not answer at start, the monitor prints `panel: no screen at 0x3C ...` and the encoder works without it.

## Battery: 18650 and TP4056

The board can run without a cable: from an 18650 Li-ion cell that a TP4056 module charges over its own USB port. The board measures the cell's voltage and shows the charge on the screen (top right corner) and in the System block of the page.

### Battery wiring

```text
                  TP4056 (with protection)
 18650 +  ─────── B+             OUT+ ─── switch ──┬──►|── 5V    ESP32-C6-Zero
 18650 -  ─────── B-             OUT- ─────────────┼──────── GND
                                                   │
                                                 100 kΩ
                                                   ├──────── GPIO3
                                                 100 kΩ
                                                   │
                                                  GND
 USB port of the TP4056: charging
```

| From | To |
| --- | --- |
| cell `+` | TP4056 `B+` |
| cell `-` | TP4056 `B-` |
| TP4056 `OUT+` | the switch |
| the switch | the diode's anode; the cathode (the side with the stripe) goes to the board's `5V` |
| the switch | 100 kΩ to the board's `GPIO3` |
| board `GPIO3` | 100 kΩ to `GND` |
| TP4056 `OUT-` | board `GND` |
| TP4056 `CHRG` (optional) | board `GPIO20`, see below |

Why it is wired this way:

- **The cell goes to `5V`, not to `3V3`.** A full cell gives 4.2 V, and the 3V3 pin takes at most 3.6 V. The 5V pin goes through the board's regulator, which makes 3.3 V. With the diode in the way the board works until the cell drops to about 3.4 V; the charge shows 0% there.
- **The diode.** When the board's own USB cable is plugged in, its 5 V is on the 5V pin. Without the diode it would flow into `OUT+` and charge the cell past the TP4056, with no current limit. With the diode the board can be flashed over USB with the switch on.
- **A module with protection.** The one with six pads (`IN+ IN- B+ B- OUT+ OUT-`, chips DW01A and 8205A next to the TP4056) cuts the cell off at ~2.5 V and on a short circuit. The module with four pads (`IN+ IN- B+ B-`) has no protection: with it, use a protected cell.
- **The board's `GND` goes to `OUT-`, not to `B-`:** the protection switches the minus side.
- **The divider is after the switch:** with the switch off it takes nothing from the cell. The board then shows "no cell, or the switch is off".
- 100 kΩ + 100 kΩ halve the voltage: 4.2 V becomes 2.1 V on the pin, the ADC measures up to ~3.1 V. A 100 nF capacitor from GPIO3 to GND (optional) makes the readings steadier.

**Check the divider before setting `BATT_ENABLED 1`:** with the cell in and the switch on, a multimeter between GPIO3 and GND shows half the cell's voltage (1.6-2.1 V); with the switch off, 0 V. Without the divider GPIO3 is not connected to anything, the board reads a random voltage on it, may take it for an empty cell and go to sleep.

**Charging:** plug a USB cable into the TP4056's port. The red LED is on while it charges, the blue (or green) one when the cell is full. The module charges with 1 A, which suits an 18650. The board may stay on while charging.

**Charging indicator (optional):** the board shows "charging" when it sees the TP4056's `CHRG` pin pulled low. The module has no pad for it: solder a thin wire to pin 7 of the TP4056 chip (counting from the dot; this pin also goes to the red LED) and connect it to a free board pin, for example GPIO20, then set `BATT_CHRG_PIN 20`. Without it the charge level is still shown.

**How long a cell lasts:** while the board is awake it keeps Wi-Fi on, with the Wi-Fi power saving (modem sleep) off: with it the radio dozes between the router's beacons, and the page answered with delays of up to 300 ms or not at all now and then. An ESP32 with the radio on usually draws 70-100 mA, so awake all the time a 3000 mAh cell would last about 30-40 hours (not measured on this board). That is why on the battery the board sleeps when nobody uses it (see [Sleep](#sleep)): then the cell lasts as long as the board is used, plus about a milliamp in deep sleep.

**When the cell is overcharged** (above 4.25 V), the bottom row of the screen shows `OVERCHARGED: unplug!` and the page shows a red warning with the voltage. A TP4056 must stop at 4.2 V; one that goes on charges the cell above its limit, which wears it out and can make it swell or catch fire. Unplug the charger and do not use that module again until it is checked or replaced.

- The board only warns: it cannot stop the charging. The last protection is the module's own cut-off, which comes only at 4.25-4.35 V.
- **With the switch off there is no warning:** the board has no power then. Charge with the switch on.
- The board looks for it while asleep too: every 10 minutes (`BATT_CHECK_MIN`) it wakes for a moment to measure the cell, and if the cell is overcharged, it stays awake and turns the screen on.
- The warning goes away below 4.22 V. Until then the board stays awake and so draws the cell down.
- The voltage while charging reads higher than at rest. If a good charger sets the warning off, check `BATT_SCALE` first (see Calibration below).

**When the cell is empty** (below 3.35 V for 30 s), the screen shows "Battery empty / charge it" for 3 s and the board goes to deep sleep: Wi-Fi, the page and the encoder stop. This keeps the cell from running down to the protection's cut-off, and the board from restarting again and again on a sagging voltage. In deep sleep:

- every 10 minutes the board wakes for about a second and measures the cell. Once it is above 3.6 V (the cell was charged), the board starts as usual by itself;
- a press of the encoder button starts the board at once. If the cell is still below 3.35 V, it shows "Battery empty" and sleeps again;
- turning the switch off and on starts it too.

**The board stops answering on the battery?** Open the System block afterwards. "Last start: brown-out" (or an uptime that started anew) means the voltage sagged under the Wi-Fi load: check that the diode is a Schottky one, make the wires from the cell short and thick, and put a 220-470 µF capacitor between the board's `5V` and `GND`. A growing number of Wi-Fi drops means the connection to the router broke.

If the board resets because the voltage sagged (a weak cell under the Wi-Fi load) and the cell is below 3.6 V at rest, it goes to sleep at once too, instead of restarting over and over.

The board does not sleep while its USB is connected to a computer (it then runs from USB), and while the TP4056 charges if `BATT_CHRG_PIN` is wired. A USB charger without data in the board's port is not seen as USB. In deep sleep the board still draws around a milliamp (its RGB LED and regulator), so do not leave an empty cell in it for weeks: the protection cuts it off at ~2.5 V, but a cell kept that low loses capacity.

### Battery settings in `config.h`

Defaults are in `src/battery.h`. Without `BATT_ENABLED 1` the board measures nothing and the page does not show the Battery row.

```cpp
#define BATT_ENABLED  1      // 1 - the board runs from an 18650 and measures it
#define BATT_PIN      3      // the middle of the divider; an ADC1 pin (GPIO0-GPIO6)
#define BATT_SCALE    2.0f   // (R1 + R2) / R2 of the divider
#define BATT_CHRG_PIN -1     // the TP4056 CHRG pin; -1 - not wired
#define BATT_SLEEP_MV  3350  // below this for 30 s - deep sleep; 0 - never sleep
#define BATT_WAKE_MV   3600  // from deep sleep the board starts by itself only above this
#define BATT_CHECK_MIN 10    // asleep, the board measures the cell this often, minutes
#define BATT_OVER_MV   4250  // above this - the overcharge warning; 0 - never
```

The encoder button wakes the board only on GPIO0-GPIO7 (`ENC_PIN_SW`, GPIO2 by default): other pins cannot wake the ESP32-C6 from deep sleep. From this sleep only the button wakes it, not a turn: a knob bumped in a bag would start the board on an empty cell again and again.

**Calibration:** with the switch on and the charger unplugged, measure the voltage between the switch's output (the top of the divider) and the board's `GND` with a multimeter, and compare it with the System block at the same moment. If they differ, set `BATT_SCALE` to `<current BATT_SCALE> * <multimeter> / <page>`. Resistors have a tolerance of 1-5%, so a difference of a few hundredths of a volt is normal.

The charge level comes from the voltage and is approximate: under the Wi-Fi load the voltage sags a little, and while the cell charges it reads higher than it is. The monitor prints the voltage every 10 s: `Wi-Fi ok, page: http://..., battery 3.92 V 72%`.

## Sleep

On the battery the board sleeps when nobody uses it: Wi-Fi with the radio on takes 70-100 mA, the cell would last only a day or two. "Use" is a turn or a press of the knob and any request to the board: the page, `curl`, a firmware update.

| After this long without use | The board | What wakes it | After the wake |
| --- | --- | --- | --- |
| 2 min (`LIGHT_SLEEP_S`) | **Light sleep.** The screen and Wi-Fi are off, the board keeps its memory (the effect started from it, the counters in the System block). | A turn or a press: within a few milliseconds. | Wi-Fi is back in 1-3 s (the screen shows `waking up...`). The turn or press that woke the board is then carried out: turn the knob and the brightness changes once Wi-Fi is back. |
| 30 min (`DEEP_SLEEP_MIN`), light sleep counted | **Deep sleep.** Almost everything is off. | A turn or a press. | The board starts anew, like after switching it on: about 3-5 s until the screen shows the lamp. The turn or press that woke it only wakes it; turns made while it connects are carried out once it is connected. |

While the board sleeps, the page and the API do not answer: the page says the board did not respond. Turn the knob, and in a few seconds the page works again. An open page keeps the board awake (it asks for the state every 15 s); a page in a hidden tab or a phone app in the background does not.

The board does not sleep:

- while its USB port is connected to a computer (it then runs from USB);
- while the TP4056 charges, if `BATT_CHRG_PIN` is wired;
- while the cell is overcharged: the warning stays on the screen;
- without a cell (or with the switch off), and with `BATT_ENABLED 0`: it then runs from a USB power supply;
- with `PANEL_ENABLED 0`: nothing could wake it.

The empty-cell sleep (see [Battery](#battery-18650-and-tp4056)) works as before and goes first. Every 10 minutes (`BATT_CHECK_MIN`) both sleeps are interrupted for a moment to measure the cell: an overcharged one wakes the board, an empty one sends it to the empty-cell sleep once it is in deep sleep.

The System block shows how many light sleeps there were since the start next to the uptime; "Last start: wake from deep sleep" means the board was woken from deep sleep.

### Sleep settings in `config.h`

Defaults are in `src/power.h`.

```cpp
#define LIGHT_SLEEP_S  120   // light sleep after this many seconds without use; 0 - no light sleep
#define DEEP_SLEEP_MIN 30    // deep sleep after this many minutes without use; 0 - never
```

With `LIGHT_SLEEP_S 0` the board goes straight to deep sleep after `DEEP_SLEEP_MIN`. Light sleep can be woken by the encoder on any pin; deep sleep only by GPIO0-GPIO7, which the default `ENC_PIN_A`, `ENC_PIN_B` and `ENC_PIN_SW` (GPIO0, 1, 2) are. With all three on other pins the board uses light sleep only.

Each encoder pin wakes the board when it leaves the level it had when the board fell asleep, so an encoder that rests with a line pulled low (some half-step ones) works too. Such a line draws about 0.3 mA through the module's 10 kΩ pull-up all the time; turn the knob one click to stop it.

## Enclosure (3D print)

The `enclosure/` folder has a printable case for the board with the panel and the battery: a cover with a flat top that holds all the modules and a bare 18650 cell, a base that continues the cover's walls down, and the knob. The files to print are in `enclosure/out/`. The case is about 83 × 56 × 30 mm (the cover 24 mm, the base 6 mm); the knob stands 20 mm above the top.

![The enclosure](enclosure/out/view_front.png)

Inside, the cell lies along the front. The two boards stand behind it with their USB-C sockets in the back wall, so the cables leave away from you: the left opening is for flashing the ESP32, the right one for charging. The screen (left) and the knob (right) sit in one row over the boards: the screen over the ESP32, the encoder over the TP4056. Slanted slots in the back and side walls and slots in the base let the air through, because the TP4056 warms up while charging.

![Inside](enclosure/out/view_inside.png)

The parts take about 58 g of PLA: the cover 28 g, the base 17 g, the knob 13 g.

![Section through the knob](enclosure/out/view_section.png)

### Enclosure parts

- The printed cover, base and knob (PLA or PETG).
- An 18650 cell with welded solder tabs.
- 4 brass heat-set inserts, M3 × 5.7 mm with a 4.6 mm knurl. This is the common size (Ruthex, CNC Kitchen and the like). Other inserts need a different hole: set `INSERT_HOLE_D` and `INSERT_DEPTH` in `params.py` to the maker's numbers and rebuild.
- 4 countersunk M3×8 or M3×10 screws (ISO 10642 / DIN 7991).
- The nut and washer that come with the encoder.
- 4 rubber bumpers, 8 mm across.
- Hot glue for the switch and the boards, double-sided foam tape for the cell.

### Printing

| Part | Lies on | Supports |
| --- | --- | --- |
| `cover.stl` | its flat top | none: the walls, the bosses, the ribs and the screen's guide pins all grow straight up from the top. The top's edge is a 45° chamfer and the switch's rails end in a 45° slope, so nothing overhangs; the vent slots run at 45° too, and the USB openings' upper edges are short bridges. |
| `base_v2.stl` | its flat bottom | none |
| `knob.stl` | its open bottom | none; the top of the nut recess is a short bridge |

`base.stl` is the first version of the base: a flat plate inside the cover's rim, with a bay for the cell between two contact plates. It fits the same cover and screws but leaves 6 mm less height for the wiring. The rest of this section is about `base_v2.stl`.

The STL files are already laid on these faces, and `enclosure.3mf` has the cover, `base_v2` and the knob. Use 0.2 mm layers and at least 3 perimeters. The 2 mm walls of the cover then print solid.

### Assembly

1. Measure your modules with calipers and compare them with `enclosure/params.py`. Boards of the same name differ by a millimetre or two from seller to seller. Measure the cell's length too: an unprotected cell with a button top is about 65.5 mm (`CELL_LEN`), a protected one 67-70 mm. If yours differ, change the numbers and rebuild (see below).
2. Inserts: do this first, while the cover is empty. Lay the cover on its top. Set an insert on the hole in each of the 4 bosses and press it in straight with a soldering iron set to about your printing temperature. Let it sink under light pressure and stop when it is flush with the boss or 0.1-0.2 mm below it: an insert that stands proud keeps the base from closing.
3. Encoder: push it from inside through the hole in the top, its pin header towards the screen, and fix it with its washer and nut on the top. Press the knob onto the shaft: the nut hides in the recess under it. The hole is round, 6.0 mm, for a plain round shaft, and only the tight fit holds the knob. If it is too tight or too loose, change `SHAFT_FIT` in `params.py` and rebuild.
4. Screen: from inside, put the OLED's 4 mounting holes onto the 4 guide pins round the window, glass first and the pin header towards the back wall: the glass drops into its recess behind the window. About 2 mm of each pin sticks out of the board: melt the tips flat with a soldering iron (or put a drop of glue on them) to hold the board. The picture is the right way up with the default `OLED_FLIP 0`.
5. Switch: put it between the two rails at the right wall with the lever through the slot, and fix it with a drop of hot glue.
6. Boards and cell: fix them in the cover, the boards for example with hot glue, the cell with double-sided foam tape (hot glue would heat it). The cell lies along the front under the two pads of the top. The ESP32-C6-Zero goes on the left and the TP4056 on the right, USB sockets towards the back wall. Check that the sockets line up with the openings before you fix them, and fix them firmly: plugging in a cable pushes them. The base has 6 mm of free height for the wires under the boards; nothing in it holds the modules.
7. Close the case: put the base on the cover's rim. Its lip goes inside the rim and its 4 posts meet the bosses, so keep the wires away from them. Drive the 4 screws from below into the inserts (the heads sit about 5 mm deep, at the ends of the bores) and stick the bumpers into the round recesses. If the wiring needs more height, increase `BASE_DROP` in `params.py` and rebuild: only the base changes.

### Rebuilding the model

The design is made by scripts. All the sizes are in `params.py`.

```sh
cd enclosure
pip install -r requirements.txt
python topopt.py                      # topology optimisation, ~1 min: out/topopt.npz
python ribs.py                        # the ribs from it: out/ribs.json
python build_cad.py                   # the CAD model and the print files, ~10 min
python build_cad.py --draft           # quicker: the whole model without the ribs and the pictures
python build_cad.py --no-ribs         # only the cover without the ribs, for the comparison
python verify_fea.py out/cover_model.stl out/cover_noribs.stl
```

`build_cad.py` needs the command-line tool of SolidCraft. It runs `solidcraft-cli` from `PATH`; set `SOLIDCRAFT_CLI` to use another path. It also saves `out/enclosure.sc`, the design with its full history, which opens in SolidCraft (about 20 MB, so it is not in the repository). `out/enclosure.step` (the three parts) and `out/assembly.step` (with the modules' mock-ups) open in any CAD program. `build_cad.py --script-only` writes only the commands, `out/script.json`; run them in an open SolidCraft window (its MCP `batch` tool takes the file) to watch the model being built.

How the shape is made:

- **Shape.** The plan is a superellipse (exponent 8, close to a rounded rectangle) carried by a periodic fit spline, so its curvature is continuous (G2). The solid is the plan extruded up to the flat top, with a 45° chamfer round the top. The inside is the plan offset by the wall, with a chamfer that keeps the wall 2 mm thick under the outer one.
- **Topology optimisation.** `topopt.py` fills the inside of the cover with 1.5 mm cubes and runs SIMP with a density filter and Heaviside projection. It looks for the stiffest layout of 12% of the volume under five loads: a 25 N press on the knob, a 10 N side push on the knob top along X and along Y, 10 N on the screen's bezel and 40 N from a palm on the front of the top. The screw bosses hold the cover, and the rim is held sideways. The skin and the bosses always stay; the space for the modules is kept empty.
- **From the result to ribs.** The optimised material is a set of plates under the top: along the encoder's right side between the right screw bosses, behind the encoder, and a post at the back wall between the USB sockets. Over the cell there is room only for a thicker top, which the cell's pads give. `ribs.py` turns the plates into three flat 2 mm ribs. Each rib's lower edge is a spline traced from the optimised material and kept clear of the modules. Flat ribs keep the model a clean B-rep and print predictably. `verify_fea.py` voxelises the cover's STL and runs the same five loads, so the cover with ribs can be compared with the plain shell.

What the ribs give (`verify_fea.py`, PLA E = 3.5 GPa, the mean displacement where the load is applied; calculated before the vent slots were added):

| Load | Plain 2 mm shell, 27 g | With the ribs, 28 g |
| --- | --- | --- |
| Knob pressed, 25 N | 158 µm | 80 µm (−49%) |
| Knob pushed sideways, 10 N | 20-27 µm | 17-19 µm (−16 to −30%) |
| Screen pressed, 10 N | 46 µm | 35 µm (−25%) |
| Palm on the front, 40 N | 86 µm | 78 µm (−10%) |

The 1 g of ribs halves how far the top gives under the encoder's push button: they carry the knob's load to the right bosses and the back wall. The screen and the palm area get less from them: no rib fits between the screen and its board or over the cell.

## Using it from a terminal

Below, `<address>` is the board's address. If `API_TOKEN` is set, add `-H "X-Token: <token>"` (or `&token=<token>`) to every command; the Terminal API block on the page adds it for you.

```
curl <address>/api/state                                          # lamp state
curl "<address>/api/set?main=dim"                                 # dim the main light
curl "<address>/api/set?bg_power=on&hue=0&sat=100&bg_bright=80"   # red backlight
curl "<address>/api/set?bg_flow=fire&flow_ms=2000&bg_bright=80"   # campfire
curl "<address>/api/set?bg_flow=sunset&flow_ms=900000"            # sunset over 15 minutes
curl "<address>/api/set?bg_sleep=30&hue=30&sat=80&bg_bright=60"   # sleep timer for 30 minutes
curl "<address>/api/set?power=off"                                # turn the main light off
curl "<address>/api/set?power=off&bg_power=off"                   # turn everything off
curl -G "<address>/api/scene" --data-urlencode "name=Evening"     # start a scene
```

### `/api/set` parameters

Parameters can be combined with `&`.

| Parameter | Value |
| --- | --- |
| `power` | `on`, `off`: the main light only (the backlight is `bg_power`; everything off: `power=off&bg_power=off`) |
| `main` | `dim`, `restore`: dim the main light to 1% or return its brightness (`main_save` remembers the current one) |
| `bright`, `ct` | main light brightness 1-100, temperature 2700-6500 K |
| `bg_power` | `on`, `off`: the backlight |
| `hue`, `sat`, `bg_bright` | color 0-359, saturation 0-100, backlight brightness 1-100 (the page always sends 100) |
| `bg_check` | `0` with `bg_power=on`: skip the check that the backlight really turned on (saves a command) |
| `bg_flow` | `on` (rainbow), `warm`, `cold`, `neon`, `pastel`, `wave`, `fire`, `candle`, `sunset`, `sunrise`, `storm`, `ocean`, `lava`, `heart`, `garland`, `police`, `off` |
| `flow_ms` | time of one step in milliseconds; for `sunset` and `sunrise` the total duration |
| `swing` | brightness swing of color cycling, 0-90 |
| `bg_sleep` | sleep timer in minutes, 1-240 |

`wave` and `heart` take their color from `hue` and `sat`.

### Other addresses

| Address | What it does |
| --- | --- |
| `GET /` | the remote page |
| `GET /api/state` | lamp state and the last effect that was started |
| `GET /api/scene?name=...` | start a saved scene (404 if there is none; names with quotes and slashes are not found) |
| `GET`, `POST /api/scenes` | read or write the whole list of scenes |
| `GET /api/system` | board information, including the firmware version and build date |
| `POST /api/reboot` | reboot the board |
| `POST /api/update` | install new firmware (multipart, field `firmware`), the board reboots afterwards |
| `GET /manifest.webmanifest`, `/icon-192.png`, `/icon-512.png` | the home-screen app (no password needed) |

### Access

- **Other sites:** a request from a browser (its User-Agent starts with `Mozilla/`) must carry the `X-Lamp` header, otherwise the board replies 403. The page sends it. A web page from another site cannot add this header, so it cannot switch the lamp through your browser (for example with `<img src="http://<address>/api/set?power=off">`). curl and scripts are not affected. Opening an `/api/...` link in the browser address bar is refused too.
- **Password:** if `API_TOKEN` is set, every `/api/*` request must carry it in the `X-Token` header or as `token=`; otherwise the board replies 401. The page asks for it once and keeps it in the browser. The same password protects `pio run -e ota -t upload`. Without a password anyone on your network can control the lamp and install firmware.

## Lamp quirks

The remote is built the way it is because of these:

- The lamp's documented limit is 60 commands per minute, but when it gets a new connection for every command it goes silent for about a minute already at ~45 per minute (it accepts the connection and does not reply). It also sometimes does not accept a new connection at all for several seconds. Over one open connection it took 45 commands per minute for 3 minutes without a problem. So the board keeps one connection to the lamp open and sends every command over it; if the connection breaks, the next command opens a new one (and a command that hit a closed connection is repeated once). The board also keeps at least 0.3 s between commands and sends no more than 36 commands in any 60 seconds (if the limit is reached it waits for up to 10 seconds, then skips the command). The page sends slider commands no more than once per 2 s; commands that wait are joined into one request, and a newer command replaces the waiting ones it cancels ("backlight off" drops an effect that was not sent yet).
- Over the open connection the lamp sends a notification on every change, also changes made from the Yeelight app or the remote. The board keeps the lamp state from them, so `/api/state` usually costs no lamp command: the board asks the lamp with `get_prop` at most once per 30 s, after any command, and after the connection was reopened. `/api/state?fresh=1` always asks the lamp. After the lamp failed to answer, the board does not ask it for the state for 10 s.
- The `bg_set_power on` command replies "ok" but does not turn the backlight on. So the backlight is turned on with a `bg_set_scene` scene; then the board checks `bg_power` and, if needed, switches it with `bg_toggle`.
- `set_power` acts on the main light only, in both directions: the backlight, its effect and its sleep timer keep running (checked on the lamp on 2026-12-08). So "Turn everything off" sends `power=off` and `bg_power=off`. `bg_power=off` on a backlight that is already off replies "ok". The API also has `main=dim`, which dims the main light to 1%.
- The `power` property means "the main light or the backlight is on". The state of the main light is reported by `main_power`.

## Tests

Checks without a board (they also run in CI):

```
python3 tests/check_static.py
```

The board tests use a fake lamp, `tests/fake_lamp.py`: the test sends requests to the board, and the fake lamp records which commands arrived and watches the lamp's rules (the pause between commands, the 60 per minute limit, the shape of color chains).

1. In `config.h` set `LAMP_IP` to this computer's address and flash the board.
2. Run:

   ```
   pip install pytest
   BOARD_URL=http://<board address> pytest -v tests
   ```

   If `API_TOKEN` is set, add `BOARD_TOKEN=<token>`.

   If the lamp port is not 55443, add `LAMP_PORT=<port>`.

Do not touch the encoder while the tests run: its commands would mix with the tests' commands.

The scene tests temporarily overwrite the scenes on the board and restore the previous ones at the end. After the tests put the real lamp address back into `config.h`.

You can see which commands the board sends to the lamp without the tests too: `python3 tests/fake_lamp.py`.

## GitHub Actions

The workflow `.github/workflows/ci.yml` runs on every push and pull request:

- runs `tests/check_static.py` and `pytest` (the board tests are skipped without a board);
- builds the firmware with PlatformIO and saves `firmware.bin` as a run artifact. If `config.h` is not in the repository, a placeholder is created for the build.

## Project structure

```
├── platformio.ini
├── .github/workflows/ci.yml   checks and firmware build
├── src/
│   ├── main.cpp               firmware: lamp connection, API, effects, scenes
│   ├── panel.h, panel.cpp     encoder and screen on the board, their pins and options
│   ├── battery.h, battery.cpp the 18650 voltage and the TP4056 charging signal
│   ├── power.h, power.cpp     light and deep sleep without use, woken by the encoder
│   ├── index_html.h           the web page as one string (HTML, CSS, JS)
│   ├── icons.h                the app icons (generated by tools/make_icons.py)
│   └── config.h               your Wi-Fi and lamp settings (not committed)
├── tools/
│   └── make_icons.py          draws the icons and writes src/icons.h (needs Pillow)
├── enclosure/                 the 3D-printed case
│   ├── params.py              every size of the case and of the modules
│   ├── shape.py               the shared geometry: the plan, the top profile, where the modules sit
│   ├── topopt.py              topology optimisation of the cover's inside
│   ├── ribs.py                turns its result into flat ribs
│   ├── build_cad.py           the CAD model (SolidCraft) and the print files
│   ├── verify_fea.py          checks the stiffness of the printed cover
│   └── out/                   STL, 3MF and STEP files, pictures
└── tests/
    ├── fake_lamp.py           the fake lamp
    ├── test_api.py            board tests
    └── check_static.py        checks without a board
```

## Adding an effect

1. In `src/main.cpp` add a `FlowStep` array and a row in the `FLOW_DEFS` table.
2. In `src/index_html.h` add a row to the `EFFECTS` table. The button appears by itself. If you want, add the button strip animation in CSS.
3. Run `python3 tests/check_static.py`: it checks that the lists match.

## Firmware version

The version is the `FW_VERSION` define at the top of `src/main.cpp` (format `x.y.z`). Change it with every release: it is shown on the page next to the title and in the System block, together with the build date. You can also pass it from the build: `-DFW_VERSION=\"1.2.0\"` in `build_flags`.

## Known limitations

- The board speaks plain HTTP: the password travels over your Wi-Fi unencrypted.
- On the battery the page does not answer while the board sleeps (see [Sleep](#sleep)): the board cannot keep Wi-Fi connected in light sleep. The Arduino build of the ESP-IDF has its automatic light sleep (which keeps Wi-Fi) turned off, and turning it on means rebuilding the framework.
- The sleep current has not been measured on this board.
- After the board reboots, a running effect is shown on the page as "Rainbow": the lamp does not say which effect is running.
- Sunset turns the backlight off at the end, sunrise stays on the last color. The sleep timer fades in the color set on the sliders.
- Not verified on a real lamp: long effect chains (campfire, storm, garland, police, lava, ocean), long sunset and sunrise durations (up to 30 minutes), the sleep timer up to 120 minutes, the `/api/scene` reply, and the `bg_flowing`, `bg_rgb` and `main_power` properties in `get_prop`. If the lamp replies with anything other than "ok", send the lines from the serial monitor: the command (`->`) and the reply (`<-`). Every line carries the board's uptime in milliseconds, and the command line also shows how long it waited for its turn (`waited`), so you can see where the time goes.
