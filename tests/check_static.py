"""Checks that need neither the board nor the lamp. They run in GitHub Actions and by hand:
    python3 tests/check_static.py
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
errors: list[str] = []


def fail(text: str) -> None:
    errors.append(text)
    print("ERROR:", text)


main_cpp = (ROOT / "src" / "main.cpp").read_text(encoding="utf-8")
page_h = (ROOT / "src" / "index_html.h").read_text(encoding="utf-8")

# 1. The list of effects in the firmware and on the page is the same
firmware = set(re.findall(r'^\s*\{"(\w+)",\s+FLOW_', main_cpp, re.M)) | {"on", "wave", "fire"}
page = set(re.findall(r"board:\s*'(\w+)'", page_h))
if firmware != page:
    fail("the effect lists differ: only in the firmware %s, only on the page %s"
         % (sorted(firmware - page), sorted(page - firmware)))

# 2. The page is one R"HTML(...)HTML" string: the string terminator appears exactly once
if page_h.count('R"HTML(') != 1:
    fail('index_html.h must have exactly one R"HTML( start')
if page_h.count(')HTML"') != 1:
    fail(')HTML" appeared in the page text: it ends the string too early')

# 3. The page script parses without errors
m = re.search(r"<script>(.*?)</script>", page_h, re.S)
if not m:
    fail("index_html.h has no <script> tag")
elif not shutil.which("node"):
    print("node was not found, the script syntax was not checked")
else:
    with tempfile.TemporaryDirectory() as tmp:
        js = Path(tmp) / "page.js"
        js.write_text(m.group(1), encoding="utf-8")
        r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
        if r.returncode:
            fail("the page script has an error:\n" + r.stderr)

# 4. Every effect in the firmware table has a steps array
for name in re.findall(r'^\s*\{"(\w+)",\s+(FLOW_\w+),', main_cpp, re.M):
    if not re.search(r"const FlowStep %s\[\]" % name[1], main_cpp):
        fail("the steps array %s was not found for the effect %s" % (name[1], name[0]))

# 5. The firmware has a version in the form x.y.z (it is shown on the page next to the title)
if not re.search(r'#define FW_VERSION "\d+\.\d+\.\d+"', main_cpp):
    fail('main.cpp must define FW_VERSION as "x.y.z"')
if "\"fw\"" not in page_h or "showVersion" not in page_h:
    fail("the page does not show the firmware version")

# 6. The home-screen app: the manifest is valid JSON and every icon it names is served by the board
m = re.search(r'R"JSON\((.*?)\)JSON"', main_cpp, re.S)
if not m:
    fail("main.cpp has no MANIFEST")
else:
    try:
        manifest = json.loads(m.group(1))
        for icon in manifest.get("icons", []):
            if '"%s"' % icon["src"] not in main_cpp:
                fail("the manifest names %s, but the board does not serve it" % icon["src"])
    except ValueError as e:
        fail("the manifest is not valid JSON: %s" % e)
icons_h = ROOT / "src" / "icons.h"
if not icons_h.exists() or "ICON_192" not in icons_h.read_text() or "ICON_512" not in icons_h.read_text():
    fail("src/icons.h with ICON_192 and ICON_512 is missing: python3 tools/make_icons.py")

if errors:
    sys.exit(1)
print("ok: %d effects, the page and its script are fine" % len(page))
