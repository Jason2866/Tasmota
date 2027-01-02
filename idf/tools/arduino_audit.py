#!/usr/bin/env python3
"""Measure how much of the Tasmota32 code still depends on Arduino.

The audit is lexical. It removes comments and the contents of string literals, skips code that is
only compiled for ESP8266 or only together with Arduino, and counts the use of Arduino APIs by
category.

    arduino_audit.py                       summary per category and area
    arduino_audit.py --files wire          files using a category, most hits first
    arduino_audit.py --write-baseline      store the current numbers
    arduino_audit.py --check               fail if a number went up, or if a ported file regressed

Example code below lib/ is not considered.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).with_name("arduino_baseline.json")
PORTED = Path(__file__).with_name("ported_files.txt")

SUFFIXES = {".ino", ".h", ".hpp", ".c", ".cpp", ".inc"}
SKIP_DIRS = {"examples", "example", "test", "tests", "extras", "html_compressed", "html_uncompressed"}

# Category -> pattern. "core" categories have to reach zero for ESP32.
CATEGORIES = {
    "include":   r'#\s*include\s*[<"](?:Arduino|WString|Stream|StreamString|Print|Printable|HardwareSerial|IPAddress|Wire|SPI|'
                 r'WiFi\w*|ESP8266\w+|HTTPClient|Update|Ticker|EEPROM|Preferences|FS|LittleFS|FFat|SD|SD_MMC|ETH|DNSServer|'
                 r'ESPmDNS|WebServer|esp32-hal[\w-]*|esp8266toEsp32|vfs_api)\.h[>"]',
    "string":    r'\bString\b',
    "stream":    r'\b(?:Stream|StreamString|Print|Printable|HardwareSerial|HWCDC|USBCDC)\b(?!\s*\()',
    "serial":    r'\bSerial[0-2]?\s*(?:\.|->)',
    "gpio":      r'\b(?:digitalWrite|digitalRead|pinMode|attachInterrupt|attachInterruptArg|detachInterrupt|shiftOut|shiftIn|pulseIn|digitalPinToInterrupt)\s*\(',
    "analog":    r'\b(?:analogRead\w*|analogWrite\w*|analogSet\w*|ledc[A-Z]\w*|dacWrite|dacDisable|touchRead|rmt(?:Init|Write\w*|Read\w*|Deinit|Set\w*))\s*\(',
    "time":      r'\b(?:delay|delayMicroseconds|yield|millis|micros|optimistic_yield|configTime|configTzTime)\s*\(',
    "wire":      r'\b(?:TwoWire|Wire1?)\b',
    "spi":       r'\b(?:SPIClass|SPISettings|spiFrequencyToClockDiv)\b|\bSPI\s*\.',
    "wifi":      r'\b(?:WiFi|Wifi|ETH|WiFiMulti|WiFiHelper)\s*\.|\bWiFiEvent\w*\b',
    "socket":    r'\b(?:WiFiClient\w*|WiFiServer|WiFiUDP|NetworkClient\w*|NetworkServer|NetworkUDP|AsyncUDP\w*|IPAddress|IPv6Address)\b',
    "http":      r'\b(?:HTTPClient\w*|HttpClientLight|HTTPUpdate\w*|ESPhttpUpdate|httpUpdateLight|ESP8266WebServer|WebServer|TasmotaWebServer|DNSServer)\b|\bWebserver\s*->',
    "fs":        r'\b(?:LittleFS|FFat|SD|SD_MMC|TfsFS)\s*\.|\b(?:File|FS|fs::\w+)\b',
    "update":    r'\b(?:Update|TasUpdate)\s*\.',
    "esp":       r'\bESP\s*\.',
    "ticker":    r'\bTicker\b',
    "arduino_if": r'\b(?:ESP_ARDUINO_VERSION\w*|ARDUINO(?:_[A-Z0-9_]+)?)\b',
}
# Macros without any run time behaviour. They are needed to share the sources with ESP8266.
NEUTRAL = {
    "flash_macros": r'\b(?:PROGMEM|PSTR|PGM_P|FPSTR|F|pgm_read_\w+|\w+_P)\b(?=\s*\(|\s*[\[={;])',
}
PATTERNS = {name: re.compile(rx) for name, rx in {**CATEGORIES, **NEUTRAL}.items()}

# ---------------------------------------------------------------------------------------------
# Preprocessor: evaluate the conditions which select the platform for a build without Arduino.
# Everything else is unknown (None).
# ---------------------------------------------------------------------------------------------

KNOWN = {"ESP8266": False, "ESP32": True}
HAL_BACKEND = re.compile(r"HAL_[A-Z0-9]+_IDF")      # see lib/default/TasHal/src/TasHalConfig.h
TOKEN = re.compile(r'\s*(defined\b|[A-Za-z_]\w*|&&|\|\||!=|==|<=|>=|[!()<>]|[^\s])')


def known(name, is_defined=False):
    if name == "ARDUINO":                   # "#if ARDUINO >= 100" stays unknown, old libraries use it
        return False if is_defined else None
    if name and HAL_BACKEND.fullmatch(name):
        return True
    return KNOWN.get(name)


def evaluate(expr):
    tokens = TOKEN.findall(expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1] if pos <= len(tokens) else None

    def p_or():
        left = p_and()
        while peek() == "||":
            take()
            right = p_and()
            left = True if True in (left, right) else (None if None in (left, right) else False)
        return left

    def p_and():
        left = p_unary()
        while peek() == "&&":
            take()
            right = p_unary()
            left = False if False in (left, right) else (None if None in (left, right) else True)
        return left

    def p_unary():
        token = take()
        if token is None:
            return None
        if token == "!":
            value = p_unary()
            return None if value is None else not value
        if token == "(":
            value = p_or()
            if peek() != ")":               # arithmetic or a comparison inside the parentheses
                depth = 1
                while peek() is not None and depth:
                    t = take()
                    depth += (t == "(") - (t == ")")
                return None
            take()
        elif token == "defined":
            name = take()
            if name == "(":
                name = take()
                take()
            value = known(name, is_defined=True)
        else:
            value = known(token)
            if peek() == "(":               # function-like macro, e.g. ESP_IDF_VERSION_VAL(5, 0, 0)
                depth = 0
                while peek() is not None:
                    t = take()
                    depth += (t == "(") - (t == ")")
                    if not depth:
                        break
                value = None
        if peek() not in (None, "&&", "||", ")"):  # comparison or arithmetic
            while peek() not in (None, "&&", "||", ")"):
                if take() == "(":
                    depth = 1
                    while peek() is not None and depth:
                        t = take()
                        depth += (t == "(") - (t == ")")
            return None
        return value

    return p_or()


DIRECTIVE = re.compile(r'^\s*#\s*(ifdef|ifndef|if|elif|else|endif)\b(.*)$')


def esp32_lines(lines):
    """Yield the lines which can be compiled for ESP32, with their line numbers."""
    stack = []                              # (this branch is active, a former branch was surely taken)
    for number, line in enumerate(lines, 1):
        m = DIRECTIVE.match(line)
        if m:
            kind, arg = m.group(1), m.group(2)
            if kind in ("ifdef", "ifndef"):
                name = arg.split()[0] if arg.split() else ""
                value = known(name, is_defined=True)
                if kind == "ifndef" and value is not None:
                    value = not value
                stack.append((value is not False, value is True))
            elif kind == "if":
                value = evaluate(arg)
                stack.append((value is not False, value is True))
            elif kind == "elif" and stack:
                _, taken = stack[-1]
                value = evaluate(arg)
                stack[-1] = (not taken and value is not False, taken or value is True)
            elif kind == "else" and stack:
                _, taken = stack[-1]
                stack[-1] = (not taken, True)
            elif kind == "endif" and stack:
                stack.pop()
            if all(active for active, _ in stack):
                yield number, line
            continue
        if all(active for active, _ in stack):
            yield number, line


STRIP = re.compile(r'//[^\n]*|/\*.*?\*/|R"([^()\\ ]{0,16})\(.*?\)\1"|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def clean(text):
    def blank(m):
        s = m.group(0)
        newlines = "\n" * s.count("\n")
        if s.startswith("/"):
            return " " + newlines
        line_start = text.rfind("\n", 0, m.start()) + 1
        if re.match(r'\s*#\s*include', text[line_start:m.start()]):
            return s                        # keep the name of the header
        return '""' + newlines
    return STRIP.sub(blank, text.replace("\\\n", " "))


# ---------------------------------------------------------------------------------------------

def area_of(rel):
    parts = rel.parts
    if parts[0] == "tasmota":
        if len(parts) == 2 or parts[1] in ("include", "tasmota_support"):
            return "core"
        return {"tasmota_xdrv_driver": "drivers", "tasmota_xsns_sensor": "sensors",
                "tasmota_xnrg_energy": "energy", "tasmota_xlgt_light": "light",
                "tasmota_xdsp_display": "display", "tasmota_xx2c_global": "core"}.get(parts[1], "other")
    return "/".join(parts[:2])


def source_files():
    for base in ("tasmota", "lib"):
        for path in sorted((ROOT / base).rglob("*")):
            rel = path.relative_to(ROOT)
            if path.suffix in SUFFIXES and path.is_file() and not SKIP_DIRS & {p.lower() for p in rel.parts[:-1]}:
                yield path, rel


def scan_file(item):
    path, rel = item
    text = clean(path.read_text(encoding="utf-8", errors="replace"))
    code = "\n".join(line for _, line in esp32_lines(text.split("\n")))
    hits = {name: n for name, rx in PATTERNS.items() if (n := sum(1 for _ in rx.finditer(code)))}
    return rel.as_posix(), hits


def scan():
    with ProcessPoolExecutor() as pool:
        return dict(pool.map(scan_file, source_files(), chunksize=16))


def totals(result):
    by_category = Counter()
    for hits in result.values():
        for name in CATEGORIES:
            by_category[name] += hits.get(name, 0)
    return dict(by_category)


def print_summary(result):
    areas = ["core", "drivers", "sensors", "energy", "light", "display", "other", "lib"]
    hits = defaultdict(Counter)
    files = Counter()
    clean_files = Counter()
    for name, counts in result.items():
        area = area_of(Path(name))
        area = "lib" if area.startswith("lib/") else area
        files[area] += 1
        if not any(c in counts for c in CATEGORIES):
            clean_files[area] += 1
        for category, n in counts.items():
            hits[category][area] += n
    header = f"{'category':<13}" + "".join(f"{a:>9}" for a in areas) + f"{'total':>9}"
    print(header)
    print("-" * len(header))
    for category in CATEGORIES:
        row = hits[category]
        print(f"{category:<13}" + "".join(f"{row[a]:>9}" for a in areas) + f"{sum(row.values()):>9}")
    print("-" * len(header))
    for title, row in (("files", files), ("  clean", clean_files)):
        print(f"{title:<13}" + "".join(f"{row[a]:>9}" for a in areas) + f"{sum(row.values()):>9}")
    row = hits["flash_macros"]
    print(f"{'(flash macros)':<14}" + "".join(f"{row[a]:>9}" for a in areas)[1:] + f"{sum(row.values()):>9}")


def ported_files():
    if not PORTED.exists():
        return []
    lines = (line.split("#")[0].strip() for line in PORTED.read_text().splitlines())
    return [line for line in lines if line]


def check(result):
    errors = []
    for name in ported_files():
        if name not in result:
            errors.append(f"{name}: listed in {PORTED.name} but not found")
            continue
        for category in CATEGORIES:
            if n := result[name].get(category):
                errors.append(f"{name}: marked as ported, but uses Arduino category '{category}' ({n}x)")
    if not BASELINE.exists():
        errors.append(f"{BASELINE.name} is missing, create it with --write-baseline")
    else:
        baseline = json.loads(BASELINE.read_text())
        now = totals(result)
        for category in CATEGORIES:
            if now[category] > baseline.get(category, 0):
                errors.append(f"category '{category}' went up from {baseline.get(category, 0)} to {now[category]}")
            elif now[category] < baseline[category]:
                print(f"category '{category}' went down from {baseline[category]} to {now[category]}, update the baseline")
    for error in errors:
        print("ERROR:", error, file=sys.stderr)
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--files", metavar="CATEGORY", choices=list(PATTERNS), help="list the files using a category")
    parser.add_argument("--libs", action="store_true", help="hits per library")
    parser.add_argument("--json", action="store_true", help="print all results as JSON")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    result = scan()
    if args.json:
        json.dump(result, sys.stdout, indent=1)
    elif args.files:
        rows = sorted(((h[args.files], n) for n, h in result.items() if args.files in h), reverse=True)
        for n, name in rows:
            print(f"{n:6} {name}")
        print(f"{sum(n for n, _ in rows):6} in {len(rows)} files")
    elif args.libs:
        per_lib = defaultdict(Counter)
        for name, counts in result.items():
            parts = name.split("/")
            if parts[0] == "lib" and len(parts) > 3:
                per_lib["/".join(parts[1:3])].update({c: n for c, n in counts.items() if c in CATEGORIES})
        for lib, counts in sorted(per_lib.items(), key=lambda kv: -sum(kv[1].values())):
            print(f"{sum(counts.values()):6} {lib:<58} " + " ".join(f"{c}:{n}" for c, n in counts.most_common(5)))
    elif args.write_baseline:
        BASELINE.write_text(json.dumps(totals(result), indent=2) + "\n")
        print(f"{BASELINE.relative_to(ROOT)} written")
    elif args.check:
        return check(result)
    else:
        print_summary(result)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
