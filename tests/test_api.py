"""Board tests with a fake lamp.

How to run:
  1. In config.h set LAMP_IP to this computer's address (LAMP_PORT = 55443) and flash the board.
  2. pip install pytest
  3. BOARD_URL=http://<board address> pytest -v tests
     If API_TOKEN is set in the firmware, also pass it: BOARD_TOKEN=<token>

The test sends requests to the board (/api/*), and the fake lamp (fake_lamp.py), which the test starts itself,
records which commands arrived. After each test it checks that the lamp's rules were not broken:
the pause between commands, the limit of 60 per minute, the shape of color flow chains.

The scene tests temporarily overwrite the scenes on the board and restore the previous ones at the end.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from fake_lamp import Command, FakeLamp

# Query parameters of a request to the board
Query = Mapping[str, str | int]

BOARD = os.environ.get("BOARD_URL", "").rstrip("/")
LAMP_PORT = int(os.environ.get("LAMP_PORT", "55443"))
TOKEN = os.environ.get("BOARD_TOKEN", "")
BOARD_CMD_PER_MIN = 36  # CMD_MAX_PER_MIN in main.cpp
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not BOARD, reason="BOARD_URL is not set (the board address, e.g. http://192.168.1.50)")


def board_effects() -> list[str]:
    """Effect names from the FLOW_DEFS table in main.cpp plus the three built directly in applySet."""
    text = (ROOT / "src" / "main.cpp").read_text(encoding="utf-8")
    names: list[str] = re.findall(r'^\s*\{"(\w+)",\s+FLOW_', text, re.M)
    assert names, "the FLOW_DEFS table was not found in main.cpp"
    return names + ["on", "wave", "fire"]


EFFECTS = board_effects()


# ---------- helpers ----------

def api(path: str, params: Query | None = None, method: str = "GET", body: bytes | None = None,
        timeout: float = 40, headers: dict[str, str] | None = None, token: bool = True) -> tuple[int, Any]:
    """Returns (status code, parsed JSON). token=False sends the request without the password."""
    url = BOARD + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    sent: dict[str, str] = {"Content-Type": "application/json"} if body is not None else {}
    if token and TOKEN:
        sent["X-Token"] = TOKEN
    sent.update(headers or {})
    req = urllib.request.Request(url, data=body, method=method, headers=sent)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "null")


def chain(cmd: Command) -> list[tuple[int, int, int]]:
    """Parses a cf chain into a list of steps (duration, color, brightness)."""
    nums = [int(x) for x in cmd.params[3].split(",")]
    return [(nums[i], nums[i + 2], nums[i + 3]) for i in range(0, len(nums), 4)]


def set_ok(params: Query) -> Any:
    status, j = api("/api/set", params)
    assert status == 200
    return j


# ---------- shared setup ----------

@pytest.fixture(scope="session")
def lamp_server() -> Iterator[FakeLamp]:
    lamp = FakeLamp(port=LAMP_PORT)
    lamp.start()
    yield lamp
    lamp.stop()


@pytest.fixture(autouse=True)
def lamp(lamp_server: FakeLamp) -> Iterator[FakeLamp]:
    lamp_server.reset_state()
    lamp_server.silent = False
    lamp_server.bg_scene_keeps_off = False
    lamp_server.clear()
    yield lamp_server
    # The board sends at most BOARD_CMD_PER_MIN commands per minute and skips a command that waits too long.
    # A pause after each test keeps the whole run below that rate, so the tests do not trip the board's own limit.
    time.sleep(len(lamp_server.commands) * 60.0 / BOARD_CMD_PER_MIN)
    assert not lamp_server.violations, "the lamp's rules were broken:\n" + "\n".join(lamp_server.violations)


@pytest.fixture
def scenes_backup() -> Iterator[None]:
    _, original = api("/api/scenes")
    yield
    api("/api/scenes", method="POST", body=json.dumps(original, ensure_ascii=False).encode("utf-8"))


def save_scenes(scenes: list[dict[str, Any]]) -> None:
    # ensure_ascii=False: the page also stores names as they are, and the board looks them up by text
    body = json.dumps(scenes, ensure_ascii=False).encode("utf-8")
    status, j = api("/api/scenes", method="POST", body=body)
    assert status == 200 and j["ok"]


# ---------- page and state ----------

def test_page_and_effect_table_match_firmware(lamp: FakeLamp) -> None:
    """The list of effects on the page matches the list in the firmware."""
    req = urllib.request.Request(BOARD + "/")
    with urllib.request.urlopen(req, timeout=20) as r:
        html = r.read().decode("utf-8")
    assert "<title>Yeelight Screen Light Bar Pro (YLTD003)</title>" in html
    page_effects = set(re.findall(r"board:\s*'(\w+)'", html))
    assert page_effects == set(EFFECTS)
    assert lamp.methods() == []  # the page does not touch the lamp


def test_system_reports_version(lamp: FakeLamp) -> None:
    status, j = api("/api/system")
    assert status == 200
    assert re.fullmatch(r"\d+\.\d+\.\d+", j["version"]), j["version"]
    assert j["build"]
    assert lamp.methods() == []  # board information does not touch the lamp


def test_state(lamp: FakeLamp) -> None:
    status, j = api("/api/state", {"fresh": 1})
    assert status == 200 and j["ok"] is True
    for key in ("power", "bright", "ct", "bg_power", "bg_bright", "hue", "sat", "bg_flow", "rgb",
                "effect", "flow_ms", "swing", "main_saved", "sleep_left"):
        assert key in j, key
    assert lamp.methods() == ["get_prop"]
    assert "main_power" in lamp.commands[0].params


def test_state_is_kept_for_a_while(lamp: FakeLamp) -> None:
    """Several open pages ask for the state, but the lamp gets one get_prop: the board keeps the reply for 10 s."""
    for _ in range(4):
        status, j = api("/api/state")
        assert status == 200 and j["ok"] is True
    assert lamp.methods().count("get_prop") <= 1
    set_ok({"ct": 4000})  # a command drops the kept reply
    lamp.clear()
    api("/api/state")
    assert lamp.methods() == ["get_prop"]


# ---------- access ----------

def test_browser_request_needs_x_lamp(lamp: FakeLamp) -> None:
    """A browser request without X-Lamp (for example <img src> on another site) is refused and does not reach the lamp."""
    status, _ = api("/api/set", {"power": "off"}, headers={"User-Agent": BROWSER_UA})
    assert status == 403
    assert lamp.methods() == []
    # The page itself sends X-Lamp
    status, j = api("/api/system", headers={"User-Agent": BROWSER_UA, "X-Lamp": "1"})
    assert status == 200 and j["version"]


@pytest.mark.skipif(not TOKEN, reason="BOARD_TOKEN is not set (the firmware has no API_TOKEN)")
def test_token_is_required(lamp: FakeLamp) -> None:
    status, _ = api("/api/set", {"power": "off"}, token=False)
    assert status == 401
    status, _ = api("/api/set", {"power": "off"}, token=False, headers={"X-Token": TOKEN + "x"})
    assert status == 401
    assert lamp.methods() == []
    status, j = api("/api/system", {"token": TOKEN}, token=False)  # the password in the query also works
    assert status == 200 and j["version"]


# ---------- main light ----------

def test_main_dim_and_restore(lamp: FakeLamp) -> None:
    assert set_ok({"main": "dim", "main_save": 70})["ok"]
    assert [c.method for c in lamp.commands] == ["set_bright"]
    assert lamp.commands[0].params[0] == 1
    lamp.clear()
    assert set_ok({"main": "restore"})["ok"]
    assert lamp.commands[0].method == "set_bright"
    assert lamp.commands[0].params[0] == 70


def test_bright_and_ct_are_clamped(lamp: FakeLamp) -> None:
    assert set_ok({"bright": 500, "ct": 100})["ok"]
    assert lamp.methods() == ["set_bright", "set_ct_abx"]
    assert lamp.commands[0].params[0] == 100
    assert lamp.commands[1].params[0] == 2700


def test_power_is_the_main_light_only(lamp: FakeLamp) -> None:
    """power=off turns off only the main light; the backlight and its effect keep running."""
    lamp.state.update(bg_power="on", bg_flowing="1")
    assert set_ok({"power": "off"})["ok"]
    assert lamp.methods() == ["set_power"]
    assert lamp.commands[0].params[0] == "off"
    assert lamp.state["main_power"] == "off"
    assert lamp.state["bg_power"] == "on" and lamp.state["bg_flowing"] == "1"


def test_all_off(lamp: FakeLamp) -> None:
    """What the "Turn everything off" button sends: both lights, the main one first."""
    lamp.state.update(bg_power="on")
    assert set_ok({"power": "off", "bg_power": "off"})["ok"]
    assert lamp.methods() == ["set_power", "bg_set_power"]
    assert lamp.state["main_power"] == "off" and lamp.state["bg_power"] == "off"


def test_all_on(lamp: FakeLamp) -> None:
    """What "Turn everything on" sends: the main light with its brightness and the backlight in the slider color."""
    lamp.state.update(power="off", main_power="off", bg_power="off")
    assert set_ok({"power": "on", "main": "restore", "bg_power": "on", "hue": 30, "sat": 80, "bg_bright": 100})["ok"]
    assert lamp.methods()[:3] == ["set_power", "set_bright", "bg_set_scene"]
    assert lamp.state["main_power"] == "on" and lamp.state["bg_power"] == "on"


# ---------- backlight ----------

def test_bg_on_uses_scene_then_checks(lamp: FakeLamp) -> None:
    assert set_ok({"bg_power": "on", "hue": 120, "sat": 90, "bg_bright": 60})["ok"]
    assert lamp.methods() == ["bg_set_scene", "get_prop"]
    assert lamp.commands[0].params == ["hsv", 120, 90, 60]
    assert lamp.state["bg_power"] == "on"


def test_bg_check_can_be_skipped(lamp: FakeLamp) -> None:
    assert set_ok({"bg_power": "on", "bg_check": 0, "hue": 0, "sat": 100, "bg_bright": 100})["ok"]
    assert lamp.methods() == ["bg_set_scene"]


def test_bg_on_falls_back_to_toggle(lamp: FakeLamp) -> None:
    lamp.bg_scene_keeps_off = True
    assert set_ok({"bg_power": "on", "hue": 0, "sat": 100, "bg_bright": 80})["ok"]
    assert lamp.methods() == ["bg_set_scene", "get_prop", "bg_toggle"]
    assert lamp.state["bg_power"] == "on"


def test_bg_off(lamp: FakeLamp) -> None:
    assert set_ok({"bg_power": "off"})["ok"]
    assert lamp.methods() == ["bg_set_power"]
    assert lamp.commands[0].params[0] == "off"


def test_stop_effect_alone_and_with_color(lamp: FakeLamp) -> None:
    assert set_ok({"bg_flow": "off"})["ok"]
    assert lamp.methods() == ["bg_stop_cf"]
    lamp.clear()
    # leaving an effect straight into a color: one command instead of two
    assert set_ok({"bg_flow": "off", "hue": 10, "sat": 50, "bg_bright": 40})["ok"]
    assert lamp.methods() == ["bg_set_scene"]
    assert lamp.commands[0].params == ["hsv", 10, 50, 40]


def test_plain_color_change_without_scene(lamp: FakeLamp) -> None:
    assert set_ok({"hue": 200, "sat": 70})["ok"]
    assert lamp.methods() == ["bg_set_hsv"]


# ---------- effects ----------

@pytest.mark.parametrize("name", EFFECTS)
def test_effect_is_one_valid_command(lamp: FakeLamp, name: str) -> None:
    j = set_ok({"bg_flow": name, "flow_ms": 3000, "bg_bright": 80, "hue": 200, "sat": 100, "swing": 20})
    assert j["ok"]
    assert lamp.methods() == ["bg_set_scene"]
    assert lamp.commands[0].params[0] == "cf"
    # the chain shape is checked by the lamp itself (violations are caught by the lamp fixture); here we check that the board remembers the effect
    lamp.clear()
    status, state = api("/api/state")
    assert status == 200 and state["effect"] == name


def test_sunset_runs_once_and_turns_off(lamp: FakeLamp) -> None:
    assert set_ok({"bg_flow": "sunset", "flow_ms": 600000, "bg_bright": 70})["ok"]
    cmd = lamp.commands[0]
    assert cmd.params[1] == 6 and cmd.params[2] == 2  # six steps, then turn off
    assert sum(d for d, _, _ in chain(cmd)) == 600000


def test_sunrise_runs_once_and_stays(lamp: FakeLamp) -> None:
    assert set_ok({"bg_flow": "sunrise", "flow_ms": 600000, "bg_bright": 70})["ok"]
    cmd = lamp.commands[0]
    assert cmd.params[1] == 6 and cmd.params[2] == 1  # six steps, then stay


def test_flashing_effects_are_not_too_fast(lamp: FakeLamp) -> None:
    set_ok({"bg_flow": "police", "flow_ms": 500, "bg_bright": 100})
    assert min(d for d, _, _ in chain(lamp.commands[0])) >= 150
    lamp.clear()
    set_ok({"bg_flow": "storm", "flow_ms": 500, "bg_bright": 100})
    assert min(d for d, _, _ in chain(lamp.commands[0])) >= 80


def test_palette_swing_dims_every_second_color(lamp: FakeLamp) -> None:
    set_ok({"bg_flow": "warm", "flow_ms": 3000, "bg_bright": 100, "swing": 50})
    steps = chain(lamp.commands[0])
    assert [b for _, _, b in steps] == [100, 50, 100, 50, 100, 50]


# ---------- sleep timer ----------

def test_sleep_timer(lamp: FakeLamp) -> None:
    assert set_ok({"bg_sleep": 30, "hue": 30, "sat": 80, "bg_bright": 60})["ok"]
    assert lamp.methods() == ["bg_set_scene"]
    cmd = lamp.commands[0]
    assert cmd.params[1] == 2 and cmd.params[2] == 2  # two steps, then turn off
    steps = chain(cmd)
    assert steps[1][0] == 30 * 60000 and steps[1][2] == 1
    lamp.clear()
    _, state = api("/api/state")
    assert state["effect"] == "sleep"
    assert 0 < state["sleep_left"] <= 1800


# ---------- scenes ----------

def test_scene_with_effect(lamp: FakeLamp, scenes_backup: None) -> None:
    save_scenes([{"n": "Test", "e": "neon", "h": 0, "s": 100, "b": 100, "fs": 4, "fm": 10, "w": 30}])
    lamp.clear()
    status, j = api("/api/scene", {"name": "Test"})
    assert status == 200 and j["ok"]
    steps = chain(lamp.commands[0])
    assert all(d == 4000 for d, _, _ in steps)
    assert [b for _, _, b in steps] == [100, 70, 100, 70, 100, 70]  # swing 30%


def test_scene_timed_effect_uses_minutes(lamp: FakeLamp, scenes_backup: None) -> None:
    save_scenes([{"n": "Sunset15", "e": "sunset", "h": 0, "s": 100, "b": 100, "fs": 3, "fm": 15, "w": 0}])
    lamp.clear()
    status, j = api("/api/scene", {"name": "Sunset15"})
    assert status == 200 and j["ok"]
    assert sum(d for d, _, _ in chain(lamp.commands[0])) == 15 * 60000


def test_scene_plain_color(lamp: FakeLamp, scenes_backup: None) -> None:
    save_scenes([{"n": "Blue", "e": "off", "h": 220, "s": 90, "b": 55, "fs": 3, "fm": 10, "w": 0}])
    lamp.clear()
    status, j = api("/api/scene", {"name": "Blue"})
    assert status == 200 and j["ok"]
    # the backlight brightness is always 100%: the 55 stored in an old scene is ignored
    assert lamp.commands[0].params == ["hsv", 220, 90, 100]


def test_scene_not_found(lamp: FakeLamp) -> None:
    status, j = api("/api/scene", {"name": "no such scene"})
    assert status == 404 and j["ok"] is False
    assert lamp.methods() == []


# ---------- lamp rules ----------

def test_pause_between_commands(lamp: FakeLamp) -> None:
    for v in (10, 20, 30, 40, 50):
        assert set_ok({"bright": v})["ok"]
    times = [c.t for c in lamp.commands]
    assert len(times) == 5
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert min(gaps) >= 0.25, gaps  # the board keeps 0.3 s between commands


def test_one_request_with_several_commands_is_fast(lamp: FakeLamp) -> None:
    """Turning off the main light with the backlight on an effect: two commands, about a third of a second apart."""
    import time
    start = time.monotonic()
    assert set_ok({"power": "off", "bg_flow": "neon", "flow_ms": 3000, "bg_bright": 100, "swing": 0})["ok"]
    assert lamp.methods() == ["set_power", "bg_set_scene"]
    assert time.monotonic() - start < 2.5


def test_silent_lamp_stops_the_chain(lamp: FakeLamp) -> None:
    lamp.silent = True
    j = set_ok({"power": "on", "bright": 50, "ct": 4000})
    assert j["ok"] is False and j["error"] == "no reply"
    assert lamp.methods() == ["set_power"]  # the remaining commands are not tried


def test_commands_share_one_connection(lamp: FakeLamp) -> None:
    """A new connection for every command made the real lamp go silent: the board keeps one open."""
    set_ok({"bright": 40})
    set_ok({"ct": 3000})
    set_ok({"bright": 60, "ct": 5000})
    assert lamp.methods() == ["set_bright", "set_ct_abx", "set_bright", "set_ct_abx"]
    assert lamp.connections <= 1


def test_board_reconnects_after_the_lamp_closes(lamp: FakeLamp) -> None:
    """The silent lamp closes the connection; the next command must go through on a new one."""
    lamp.silent = True
    set_ok({"bright": 40})
    lamp.silent = False
    lamp.clear()
    assert set_ok({"bright": 50})["ok"]
    assert lamp.methods() == ["set_bright"]


def test_silent_connection_does_not_block_the_board(lamp: FakeLamp) -> None:
    """Browsers open spare connections and send nothing on them; the board must not wait 5 s for each."""
    import socket
    import time
    host = urllib.parse.urlparse(BOARD).hostname
    port = urllib.parse.urlparse(BOARD).port or 80
    silent = [socket.create_connection((host, port), timeout=3) for _ in range(3)]
    try:
        time.sleep(0.2)
        t0 = time.time()
        status, j = api("/api/system")
        assert status == 200 and j["version"]
        assert time.time() - t0 < 3, "the board waited for the silent connections"
    finally:
        for s in silent:
            s.close()