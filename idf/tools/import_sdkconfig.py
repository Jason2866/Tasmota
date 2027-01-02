#!/usr/bin/env python3
"""Import the sdkconfig fragments of the Tasmota framework build.

The fragments in idf/sdkconfig/<idf>/ are copies of the "defconfig.*" files the prebuilt Tasmota
framework is made from. Run this after changing "lib_builder" in toolchain.toml. Do not edit the
copies, put Tasmota specific settings in idf/sdkconfig/feature/.

Options of the Arduino component are removed. Options of components which are not part of the project
(yet), e.g. TinyUSB or the cameras, are kept: they take effect as soon as the component is added.
"""

import argparse
import re
import sys
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

IDF_DIR = Path(__file__).resolve().parents[1]
SOURCE = "https://raw.githubusercontent.com/Jason2866/esp32-arduino-lib-builder/{sha}/configs/defconfig.{name}"

FRAGMENTS = {
    "idf55": "common 30m 40m 60m 80m 120m 250m dio qio opi qio_ram opi_ram esp32 esp32u esp32c2 esp32c3 "
             "esp32c5 esp32c6 esp32c61 esp32p4 esp32p4_es esp32s2 esp32s3",
    "idf61": "common 80m_250m qio opi_ram esp32s31",
}
ARDUINO_ONLY = re.compile(r"^(?:# )?CONFIG_(?:AUTOSTART_ARDUINO|ARDUINO_\w+|ARDUHAL_\w+|WS2812_LED_ENABLE)\b")


def fetch(job):
    idf, sha, name = job
    url = SOURCE.format(sha=sha, name=name)
    with urllib.request.urlopen(url, timeout=30) as response:
        text = response.read().decode()
    lines = [line.rstrip() for line in text.splitlines() if not ARDUINO_ONLY.match(line)]
    target = IDF_DIR / "sdkconfig" / idf / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Copy of {url}\n# Do not edit, see idf/tools/import_sdkconfig.py\n\n" + "\n".join(lines).strip() + "\n")
    return target


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    toolchain = tomllib.loads((IDF_DIR / "toolchain.toml").read_text())
    jobs = [(idf, toolchain[idf]["lib_builder"], name) for idf, names in FRAGMENTS.items() for name in names.split()]
    with ThreadPoolExecutor(8) as pool:
        for target in pool.map(fetch, jobs):
            print(target.relative_to(IDF_DIR))
    return 0


if __name__ == "__main__":
    sys.exit(main())
