#!/usr/bin/env python3
"""Build Tasmota with CMake and Ninja, without PlatformIO. ESP32 uses ESP-IDF, ESP8266 the Arduino core.

    idf/tasbuild.py setup                          install ESP-IDF and the tools (once)
    idf/tasbuild.py list                           show all variants
    idf/tasbuild.py build tasmota32c3              build one variant ("build" may be left out)
    idf/tasbuild.py build all --parallel 2         build all Tasmota32 variants
    idf/tasbuild.py build tasmota                  build for ESP8266 (proof of concept)
    idf/tasbuild.py flash tasmota32c3 -p PORT      flash the factory image
    idf/tasbuild.py check                          compare the variants with the PlatformIO environments

Needs Python 3.11 or later and "uv", no other Python packages.
"""

import argparse
import configparser
import csv
import gzip
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

IDF_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(IDF_DIR / "tools"))
from arduino_libs import find_libraries  # noqa: E402

ROOT = IDF_DIR.parent
BUILD_DIR = IDF_DIR / "build"
OUTPUT_DIR = ROOT / "build_output" / "idf"
HOME = Path(os.environ.get("TASMOTA_IDF_HOME", Path.home() / ".tasmota-idf"))

TOOLS = ("xtensa-esp-elf", "riscv32-esp-elf", "esp-rom-elfs")


class BuildError(Exception):
    pass


# ------------------------------------------------------------------------------------------------
# Variants
# ------------------------------------------------------------------------------------------------

def load_toml(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_variants(with_user=True):
    """Return all variants with every setting resolved."""
    data = load_toml(IDF_DIR / "variants.toml")
    raw = data["variant"]
    for key, language in data["languages"].items():
        raw[f"tasmota32-{key}"] = {"extends": "tasmota32", "defines": [f"MY_LANGUAGE={language}"]}
    user_file = IDF_DIR / "variants_user.toml"
    if with_user and user_file.exists():
        user = load_toml(user_file)
        data["board"].update(user.get("board", {}))
        raw.update(user.get("variant", {}))

    def merged(name, seen=()):
        if name not in raw:
            raise BuildError(f"variant '{seen[-1]}' extends unknown variant '{name}'")
        if name in seen:
            raise BuildError(f"variant '{name}' extends itself")
        own = raw[name]
        base = merged(own["extends"], (*seen, name)) if "extends" in own else {}
        result = {**base, **own}
        for key in ("defines", "undefine", "sdkconfig", "files"):
            result[key] = base.get(key, []) + own.get(key, [])
        return result

    variants = {}
    for name in raw:
        v = merged(name)
        if v.get("board") not in data["board"]:
            raise BuildError(f"variant '{name}': unknown board '{v.get('board')}'")
        board = data["board"][v["board"]]
        v = {**board, **v, "name": name, "config_name": board["config"], "config": data["config"][board["config"]]}
        defines = data["defaults"]["defines"] + board["defines"] + v["defines"]
        defines.append("CONFIG_TASMOTA_FLASHMODE_" + v["flash_mode"].upper())
        ota_url = v.get("ota_url", data["defaults"]["ota_url"]).format(variant=name)
        defines.append(f'OTA_URL="{ota_url}"')
        v["defines"] = [d for d in defines if d.split("=")[0] not in v["undefine"]]
        v["is_safeboot"] = "FIRMWARE_SAFEBOOT" in v["defines"]
        variants[name] = v
    return variants


def load_esp8266_variants():
    data = load_toml(IDF_DIR / "esp8266" / "variants.toml")
    defaults = data["defaults"]
    variants = {}
    for name, own in data["variant"].items():
        board = data["board"][own["board"]]
        v = {**defaults, **board, **own, "name": name, "esp8266": True, "board": own["board"]}
        ota_url = v["ota_url"].format(variant=name)
        v["defines"] = [*board["defines"], *defaults["defines"], *own.get("defines", []), f'OTA_URL="{ota_url}"']
        variants[name] = v
    return variants


def sdkconfig_fragments(v):
    """Files in the order they are applied, later ones win."""
    config = v["config"]
    base = IDF_DIR / "sdkconfig" / config["idf"]
    names = ["common", v["config_name"], config.get("flash", f"{v['flash_mhz']}m"), v["flash_mode"]]
    if psram := v.get("psram", config.get("psram")):
        names.append(psram)
    files = [base / n for n in names]
    files += [IDF_DIR / "sdkconfig" / "feature" / n for n in v["sdkconfig"]]
    for f in files:
        if not f.exists():
            raise BuildError(f"variant '{v['name']}': missing sdkconfig fragment {f.relative_to(ROOT)}")
    return files


def board_sdkconfig(v):
    return "\n".join([
        f"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_{v['cpu_mhz']}=y",
        f"CONFIG_ESPTOOLPY_FLASHSIZE_{v['flash_size']}=y",
        "CONFIG_PARTITION_TABLE_CUSTOM=y",
        f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="../partitions/{v["partitions"]}"',
    ]) + "\n"


def read_partitions(v):
    partitions = {}
    with open(ROOT / "partitions" / v["partitions"], newline="") as f:
        for row in csv.reader(f):
            if row and not row[0].startswith("#"):
                partitions[row[0].strip()] = (int(row[3], 0), int(row[4], 0))
    return partitions


# ------------------------------------------------------------------------------------------------
# ESP-IDF and tools
# ------------------------------------------------------------------------------------------------

class Toolchain:
    def __init__(self, key):
        self.key = key
        self.pin = load_toml(IDF_DIR / "toolchain.toml")[key]
        self.idf = HOME / f"esp-idf-{self.pin['version']}-{self.pin['sha256'][:8]}"
        self.tools = HOME / "tools"
        self.venv = HOME / f"venv-{key}"
        self.python = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def require(self):
        if not (self.idf / "tools" / "tools.json").exists() or not self.python.exists():
            raise BuildError(f"{self.key} is not installed, run: idf/tasbuild.py setup {self.key}")

    def environment(self):
        """Environment for CMake, built from the versions which this IDF recommends."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("IDF_", "ESP_IDF", "PYTHON", "SDKCONFIG"))}
        paths = [str(self.python.parent)]
        for tool in json.loads((self.idf / "tools" / "tools.json").read_text())["tools"]:
            version = next((x["name"] for x in tool["versions"] if x["status"] == "recommended"), None)
            base = self.tools / "tools" / tool["name"] / str(version)
            if not base.is_dir():
                if tool["name"] in TOOLS:
                    raise BuildError(f"{tool['name']} {version} is missing, run: idf/tasbuild.py setup {self.key}")
                continue
            paths += [str(base.joinpath(*p)) for p in tool["export_paths"]]
            for name, value in tool.get("export_vars", {}).items():
                env[name] = value.replace("${TOOL_PATH}", str(base))
        env["PATH"] = os.pathsep.join(paths + [env.get("PATH", "")])
        env["IDF_PATH"] = str(self.idf)
        env["IDF_TOOLS_PATH"] = str(self.tools)
        env["IDF_PYTHON_ENV_PATH"] = str(self.venv)
        # Variants with the same settings share the compiled files of ESP-IDF, although their build directories differ
        env.setdefault("CCACHE_BASEDIR", str(ROOT))
        env.setdefault("CCACHE_NOHASHDIR", "true")
        env["ESP_IDF_VERSION"] = ".".join(self.pin["version"].split(".")[:2])
        return env

    def install(self):
        uv = shutil.which("uv")
        if not uv:
            raise BuildError("'uv' not found, see https://docs.astral.sh/uv/")
        HOME.mkdir(parents=True, exist_ok=True)
        if not (self.idf / "tools" / "tools.json").exists():
            download(self.pin, self.idf)
        env = {**os.environ, "IDF_PATH": str(self.idf), "IDF_TOOLS_PATH": str(self.tools)}
        if not self.python.exists():
            run([uv, "venv", "--python", "3.13", str(self.venv)])
        major_minor = ".".join(self.pin["version"].split(".")[:2])
        run([uv, "pip", "install", "--python", str(self.python),
             "-r", str(self.idf / "tools" / "requirements" / "requirements.core.txt"),
             "-c", f"https://dl.espressif.com/dl/esp-idf/espidf.constraints.v{major_minor}.txt",
             "littlefs-python"])
        wanted = list(TOOLS) + [t for t in ("cmake", "ninja") if not shutil.which(t)]
        run([str(self.python), str(self.idf / "tools" / "idf_tools.py"), "install", "--targets=all", *wanted], env=env)
        print(f"{self.key}: ESP-IDF {self.pin['version']} is ready in {self.idf}")


class ArduinoCore:
    """Arduino core for ESP8266. It is compiled with the Xtensa compiler of ESP-IDF 5.5."""

    def __init__(self):
        self.pin = load_toml(IDF_DIR / "toolchain.toml")["esp8266"]
        self.path = HOME / f"arduino-esp8266-{self.pin['version']}"
        self.toolchain = Toolchain("idf55")

    def require(self):
        self.toolchain.require()
        if not self.path.is_dir():
            raise BuildError("the Arduino core is not installed, run: idf/tasbuild.py setup esp8266")

    def install(self):
        self.toolchain.install()
        if not self.path.is_dir():
            download(self.pin, self.path)
        print(f"esp8266: Arduino core {self.pin['version']} is ready in {self.path}")


def download(pin, target):
    """Download an archive, check it and unpack it to the directory target."""
    print(f"Downloading {pin['url']}")
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        archive = Path(tmp) / "archive"
        digest = hashlib.sha256()
        with urllib.request.urlopen(pin["url"], timeout=60) as response, open(archive, "wb") as out:
            while block := response.read(1 << 20):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != pin["sha256"]:
            raise BuildError(f"{pin['url']}: checksum is {digest.hexdigest()}, expected {pin['sha256']}")
        unpacked = Path(tmp) / "unpacked"
        with tarfile.open(archive) as tar:
            tar.extractall(unpacked, filter="tar")
        content = list(unpacked.iterdir())
        (content[0] if len(content) == 1 else unpacked).rename(target)


def run(cmd, log=None, **kwargs):
    """Run a command, on failure raise BuildError. With log the output goes to this file."""
    if log:
        with open(log, "ab") as f:
            result = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, **kwargs)
    else:
        result = subprocess.run(cmd, **kwargs)
    if result.returncode:
        hint = f", see {log}" if log else ""
        raise BuildError(f"'{Path(cmd[0]).name} {' '.join(map(str, cmd[1:3]))} ...' failed with code {result.returncode}{hint}")


# ------------------------------------------------------------------------------------------------
# Build
# ------------------------------------------------------------------------------------------------

def cmake_quote(text):
    return "[==[" + text + "]==]"


def configure(v, toolchain, env, sources, log=None):
    build = BUILD_DIR / v["name"]
    build.mkdir(parents=True, exist_ok=True)
    fragments = sdkconfig_fragments(v)
    board_file = build / "sdkconfig.board"
    board_file.write_text(board_sdkconfig(v))
    fragments.insert(len(fragments) - len(v["sdkconfig"]), board_file)

    variant_cmake = "# Generated by tasbuild.py\n"
    variant_cmake += f"set(TASMOTA_VARIANT {cmake_quote(v['name'])})\n"
    variant_cmake += f"set(TASMOTA_SOURCES {sources})\n"
    variant_cmake += "set(TASMOTA_DEFINES\n" + "".join(f"  {cmake_quote(d)}\n" for d in v["defines"]) + ")\n"
    variant_file = build / "variant.cmake"
    if not variant_file.exists() or variant_file.read_text() != variant_cmake:
        variant_file.write_text(variant_cmake)

    # ESP-IDF reads the defaults only for a new sdkconfig. Start over when one of them has changed.
    inputs = hashlib.sha256(b"".join(f.read_bytes() for f in fragments) + str(toolchain.idf).encode()).hexdigest()
    stamp = build / "inputs.sha256"
    if stamp.exists() and stamp.read_text() == inputs and (build / "build.ninja").exists():
        return build
    for name in ("sdkconfig", "CMakeCache.txt"):
        (build / name).unlink(missing_ok=True)
    run(["cmake", "-G", "Ninja", "-S", str(IDF_DIR), "-B", str(build),
         f"-DIDF_TARGET={v['config']['target']}",
         f"-DSDKCONFIG={(build / 'sdkconfig').as_posix()}",
         f"-DSDKCONFIG_DEFAULTS={';'.join(f.as_posix() for f in fragments)}",
         f"-DPYTHON={toolchain.python.as_posix()}", "-DPYTHON_DEPS_CHECKED=1", "-DESP_PLATFORM=1",
         f"-DCCACHE_ENABLE={1 if shutil.which('ccache') else 0}"], env=env, log=log)
    stamp.write_text(inputs)
    return build


def configure_esp8266(v, core, env, log=None):
    """ESP8266 has an own CMake project in idf/esp8266."""
    build = BUILD_DIR / v["name"]
    build.mkdir(parents=True, exist_ok=True)
    override = ROOT / "tasmota" / "user_config_override.h"
    if not override.exists():           # PlatformIO does the same
        shutil.copy(override.with_name("user_config_override_sample.h"), override)

    directories = [ROOT / "lib" / "default", *(ROOT / d for d in v["library_dirs"]), core.path / "libraries"]
    libraries = find_libraries(directories, {*v["ignore_libraries"], "Wire"}, ROOT)     # lib/default has an own Wire
    values = {
        "TASMOTA_VARIANT": [v["name"]],
        "TASMOTA_DEFINES": [*v["defines"], f'ARDUINO_BOARD="PLATFORMIO_{v["board"].upper()}"',
                            f"CONFIG_TASMOTA_FLASHMODE_{v['flash_mode'].upper()}"],
        "TASMOTA_FLAGS": v["flags"],
        "TASMOTA_LINK_FLAGS": v["link_flags"],
        "TASMOTA_LIBRARIES": [lib["name"] for lib in libraries],
        "ARDUINO_CORE": [core.path.as_posix()],
        "BOARD_F_CPU": [f"{v['cpu_mhz']}000000L"],
        "BOARD_FLASH_MODE": [v["flash_mode"].upper()],
        "BOARD_FLASH_MHZ": [str(v["flash_mhz"])],
        "BOARD_FLASH_SIZE": [v["flash_size"]],
        "BOARD_LDSCRIPT": [v["ldscript"]],
        "BOARD_VARIANT": [v["variant"]],
        "PYTHON": [core.toolchain.python.as_posix()],
    }
    for lib in libraries:
        for key in ("sources", "includes", "flags"):
            values[f"LIB_{lib['name']}_{key.upper()}"] = [x.as_posix() if isinstance(x, Path) else x for x in lib[key]]
    text = "# Generated by tasbuild.py\n" + "".join(
        f"set({name}" + "".join(f"\n  {cmake_quote(x)}" for x in content) + ")\n" for name, content in values.items())
    variant_file = build / "variant.cmake"
    if not variant_file.exists() or variant_file.read_text() != text:
        variant_file.write_text(text)
    if not (build / "build.ninja").exists():
        launcher = [f"-DCMAKE_{lang}_COMPILER_LAUNCHER=ccache" for lang in ("C", "CXX", "ASM")] if shutil.which("ccache") else []
        run(["cmake", "-G", "Ninja", "-S", str(IDF_DIR / "esp8266"), "-B", str(build), *launcher], env=env, log=log)
    return build


def build_esp8266(v, args, log=None):
    core = ArduinoCore()
    core.require()
    env = core.toolchain.environment()
    build = configure_esp8266(v, core, env, log)
    if args.configure_only:
        return None
    jobs = ["-j", str(args.jobs)] if args.jobs else []
    run(["ninja", "-C", str(build), *jobs, "all"], env=env, log=log)
    app = build / f"{v['name']}.bin"
    size = app.stat().st_size
    if size > v["max_size"]:
        raise BuildError(f"{app.name} has {size} bytes, the maximum is {v['max_size']}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(app, OUTPUT_DIR)
    packed = gzip.compress(app.read_bytes(), 9, mtime=0)
    (OUTPUT_DIR / f"{app.name}.gz").write_bytes(packed)
    print(f"{v['name']}: {size} bytes, {100 * size / v['max_size']:.1f}% of {v['max_size']}, compressed {len(packed)} bytes")
    return app


def otadata(size):
    """OTA data which selects app0: one esp_ota_select_entry_t with sequence number 1."""
    sequence = struct.pack("<I", 1)
    entry = sequence + b"\xff" * 24 + struct.pack("<I", zlib.crc32(sequence, 0xFFFFFFFF))
    return entry.ljust(size, b"\xff")


def build_variant(v, variants, args, log=None):
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"")
    if v.get("esp8266"):
        return build_esp8266(v, args, log)
    toolchain = Toolchain(v["config"]["idf"])
    toolchain.require()
    env = toolchain.environment()
    build = configure(v, toolchain, env, args.sources, log)
    if getattr(args, "configure_only", False):
        return None
    jobs = ["-j", str(args.jobs)] if args.jobs else []
    run(["ninja", "-C", str(build), *jobs, "all"], env=env, log=log)

    partitions = read_partitions(v)
    app = build / f"{v['name']}.bin"
    app_offset, app_size = partitions["safeboot" if v["is_safeboot"] else "app0"]
    size = app.stat().st_size
    if size > app_size:
        raise BuildError(f"{app.name} has {size} bytes, the partition only {app_size}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(app, OUTPUT_DIR)
    print(f"{v['name']}: {size} bytes, {100 * size / app_size:.1f}% of {app_size}")
    if v["is_safeboot"] or args.no_factory:
        return app
    return make_factory(v, variants, args, build, toolchain, env, partitions, log)


def make_factory(v, variants, args, build, toolchain, env, partitions, log):
    safeboot = OUTPUT_DIR / f"{v['safeboot']}.bin"
    if not safeboot.exists():
        build_variant(variants[v["safeboot"]], variants, args, log)
    flasher = json.loads((build / "flasher_args.json").read_text())
    images = [(int(offset, 0), build / name) for offset, name in flasher["flash_files"].items()
              if name.startswith(("bootloader/", "partition_table/"))]
    ota_file = build / "otadata.bin"
    ota_file.write_bytes(otadata(partitions["otadata"][1]))
    images += [(partitions["otadata"][0], ota_file), (partitions["safeboot"][0], safeboot),
               (partitions["app0"][0], build / f"{v['name']}.bin")]
    if v["files"]:
        fs_offset, fs_size = partitions["spiffs"]
        fs_file = build / "littlefs.bin"
        run([str(toolchain.python), str(IDF_DIR / "tools" / "mklittlefs.py"), str(fs_file), str(fs_size),
             *(str(ROOT / f) for f in v["files"])], log=log)
        images.append((fs_offset, fs_file))
    target = OUTPUT_DIR / f"{v['name']}.factory.bin"
    settings = flasher["flash_settings"]
    run([str(toolchain.python), "-m", "esptool", "--chip", v["config"]["target"], "merge_bin", "-o", str(target),
         "--flash_mode", settings["flash_mode"], "--flash_freq", settings["flash_freq"], "--flash_size", settings["flash_size"],
         *(str(x) for image in sorted(images) for x in (hex(image[0]), image[1]))], env=env, log=log)
    return target


def select(names, variants):
    if names == ["all"]:
        return [v for v in variants.values() if not v.get("esp8266")]
    for name in names:
        if name not in variants:
            similar = [n for n in variants if name in n]
            raise BuildError(f"unknown variant '{name}'" + (f", did you mean: {', '.join(similar[:8])}" if similar else ""))
    return [variants[n] for n in names]


def cmd_build(args):
    variants = load_variants() | load_esp8266_variants()
    selected = select(args.variants, variants)
    # Build the safeboot images first. Otherwise two variants could build the same one at the same time.
    first = {v["name"]: v for v in selected if v.get("is_safeboot")}
    if not (args.no_factory or args.configure_only):
        for v in selected:
            if not v.get("esp8266") and not v["is_safeboot"] and not (OUTPUT_DIR / f"{v['safeboot']}.bin").exists():
                first[v["safeboot"]] = variants[v["safeboot"]]
    groups = [list(first.values()), [v for v in selected if v["name"] not in first]]
    parallel = max(1, args.parallel)
    if parallel > 1 and not args.jobs:
        args.jobs = max(1, (os.cpu_count() or 1) // parallel)
    failed = []

    def job(v):
        log = BUILD_DIR / "logs" / f"{v['name']}.log" if parallel > 1 else None
        try:
            build_variant(v, variants, args, log)
            if args.clean and not args.configure_only:
                shutil.rmtree(BUILD_DIR / v["name"])
        except BuildError as e:
            failed.append(v["name"])
            print(f"ERROR: {v['name']}: {e}", file=sys.stderr)

    for group in groups:
        with ThreadPoolExecutor(parallel) as pool:
            list(pool.map(job, group))
    done = sum(map(len, groups)) - len(failed)
    print(f"{done} built, {len(failed)} failed" + (": " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


def cmd_flash(args):
    v = select([args.variant], load_variants() | load_esp8266_variants())[0]
    esp8266 = v.get("esp8266", False)
    toolchain = Toolchain("idf55" if esp8266 else v["config"]["idf"])
    toolchain.require()
    app_only = esp8266 or args.app or v["is_safeboot"]
    image = OUTPUT_DIR / (v["name"] + (".bin" if app_only else ".factory.bin"))
    if not image.exists():
        raise BuildError(f"{image.relative_to(ROOT)} not found, build it first")
    offset = 0
    if app_only and not esp8266:
        offset = read_partitions(v)["safeboot" if v["is_safeboot"] else "app0"][0]
    port = ["--port", args.port] if args.port else []
    before = ["--before", v["before_reset"].replace("-", "_")] if "before_reset" in v else []
    run([str(toolchain.python), "-m", "esptool", "--chip", "esp8266" if esp8266 else v["config"]["target"], *port, "--baud", str(args.baud or v["baud"]),
         *before, "write_flash", hex(offset), str(image)])
    return 0


def cmd_target(args):
    """Run a target of the IDF build system, e.g. menuconfig or size."""
    v = select([args.variant], load_variants())[0]
    toolchain = Toolchain(v["config"]["idf"])
    toolchain.require()
    env = toolchain.environment()
    build = configure(v, toolchain, env, args.sources)
    run(["ninja", "-C", str(build), args.command], env=env)
    return 0


def cmd_setup(args):
    known = load_toml(IDF_DIR / "toolchain.toml")
    for key in args.toolchain or known:
        if key not in known:
            raise BuildError(f"unknown toolchain '{key}', known are: {', '.join(known)}")
        (ArduinoCore() if key == "esp8266" else Toolchain(key)).install()
    return 0


def cmd_list(args):
    for name, v in load_variants().items():
        if not args.target or v["config"]["target"] == args.target:
            print(f"{name:<28} {v['config']['target']:<9} {v['config']['idf']:<8} {v['board']}")
    for name, v in load_esp8266_variants().items():
        if args.target in (None, "esp8266"):
            print(f"{name:<28} {'esp8266':<9} {'arduino':<8} {v['board']}")
    return 0


def cmd_clean(args):
    for v in select(args.variants, load_variants() | load_esp8266_variants()):
        shutil.rmtree(BUILD_DIR / v["name"], ignore_errors=True)
    return 0


# ------------------------------------------------------------------------------------------------
# Check against PlatformIO. Can be removed together with the ESP32 environments of PlatformIO.
# ------------------------------------------------------------------------------------------------

# Only used by the Arduino framework
ARDUINO_DEFINES = {"ARDUINO_TASMOTA", "ARDUINO_USB_MODE"}
# Set by the Arduino framework or by pio-tools, so not visible in the ini files
IMPLICIT_DEFINES = {"ESP32"}


class PlatformIO:
    """Just enough of PlatformIO's configuration to resolve an environment."""

    def __init__(self):
        self.ini = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",),
                                             comment_prefixes=(";", "#"), empty_lines_in_values=True)
        self.ini.optionxform = str
        for name in ("platformio.ini", "platformio_tasmota32.ini", "platformio_tasmota_env.ini", "platformio_tasmota_env32.ini"):
            self.ini.read(ROOT / name, encoding="utf-8")

    def variants(self):
        return [s[4:] for s in self.ini.sections() if s.startswith("env:tasmota32") and s != "env:tasmota32_base"]

    def get(self, section, key, default=""):
        while True:
            if self.ini.has_option(section, key):
                value = self.ini.get(section, key)
                break
            if self.ini.has_option(section, "extends"):
                section = self.ini.get(section, "extends")
            elif section.startswith("env:"):
                section = "env"             # valid for all environments
            else:
                return default
        value = "\n".join(re.sub(r"(^|\s);.*$", "", line) for line in value.splitlines())
        return re.sub(r"\$\{([^}]+)\.([\w]+(?:\.[\w]+)*)\}", self._reference, value)

    def _reference(self, match):
        text = match.group(0)[2:-1]
        # section names contain no dot, option names may
        section, key = text.split(".", 1)
        return self.get(section, key)


def defines_of(flags):
    return {t[2:] for t in shlex.split(flags.replace("\n", " ")) if t.startswith("-D")}


def sdkconfig_options(lines):
    options = {}
    for line in lines:
        line = line.strip().strip("'")
        if m := re.match(r"# (CONFIG_\w+) is no[t]? set", line):
            options[m.group(1)] = "n"
        elif m := re.match(r"(CONFIG_\w+)=(.*)", line):
            options[m.group(1)] = m.group(2)
    return options


def compare_variant(name, v, pio):
    section = f"env:{name}"
    board = json.loads((ROOT / "boards" / f"{pio.get(section, 'board').strip()}.json").read_text())
    build, upload = board["build"], board["upload"]
    extra = build["extra_flags"]
    extra = " ".join(extra) if isinstance(extra, list) else extra
    removed = defines_of(pio.get(section, "build_unflags"))
    memory_type = build.get("arduino", {}).get("memory_type", "")
    flash_mode = "opi" if memory_type.startswith("opi_") else build["flash_mode"]
    expected = defines_of(pio.get(section, "build_flags")) | defines_of(extra)
    expected = {d for d in expected if d not in removed and d.split("=")[0] not in ARDUINO_DEFINES}
    expected.add("CONFIG_TASMOTA_FLASHMODE_" + flash_mode.upper())
    if not any(d.startswith("OTA_URL=") for d in expected):
        expected.add('OTA_URL=""')

    mhz = lambda value: int(value.rstrip("L")) // 1000000
    psram = {"opi": "opi_ram", "qspi": "qio_ram"}.get(memory_type.partition("_")[2])
    options = sdkconfig_options(pio.get(section, "custom_sdkconfig").splitlines())
    options = {k: x for k, x in options.items() if k not in ("CONFIG_BT_DISABLED", "CONFIG_BT_NIMBLE_DISABLED")}  # do not exist
    fragments = [IDF_DIR / "sdkconfig" / "feature" / n for n in v["sdkconfig"]]
    ours = sdkconfig_options(line for f in fragments for line in f.read_text().splitlines())
    files = [f.strip() for f in pio.get(section, "custom_files_upload").splitlines()]
    partitions = pio.get(section, "board_build.partitions") or build["partitions"]
    pairs = {
        "defines": (set(v["defines"]) - IMPLICIT_DEFINES, expected),
        "config": (v["config_name"], build.get("chip_variant", build["mcu"])),
        "target": (v["config"]["target"], build["mcu"]),
        "cpu_mhz": (v["cpu_mhz"], mhz(pio.get(section, "board_build.f_cpu").strip() or build["f_cpu"])),
        "flash_mode": (v["flash_mode"], flash_mode),
        "flash_mhz": (v["flash_mhz"], mhz(build.get("f_boot", build["f_flash"]))),
        "flash_size": (v["flash_size"], upload["flash_size"]),
        "psram": (v.get("psram"), psram),
        "partitions": (v["partitions"], partitions.strip().removeprefix("partitions/")),
        "safeboot": (v["safeboot"] + ".bin", upload["arduino"]["flash_extra_images"][0][1]),
        "baud": (v["baud"], upload["speed"]),
        "files": (v["files"], [f for f in files if f and f != "no_files"]),
        "platform": (Toolchain(v["config"]["idf"]).pin["platform"], pio.get(section, "platform").strip()),
        # options which PlatformIO sets and we do not, or which differ
        "sdkconfig": ({k: ours.get(k) for k in options}, options),
    }
    errors = []
    for key, (ours_value, theirs) in pairs.items():
        if ours_value == theirs:
            continue
        if isinstance(theirs, set):
            errors.append(f"{name}: {key}: missing {sorted(theirs - ours_value)}, additional {sorted(ours_value - theirs)}")
        elif isinstance(theirs, dict):
            differs = {k: (ours_value[k], theirs[k]) for k in theirs if ours_value[k] != theirs[k]}
            errors.append(f"{name}: {key}: (ours, PlatformIO) {differs}")
        else:
            errors.append(f"{name}: {key}: {ours_value!r}, PlatformIO has {theirs!r}")
    return errors


def compare_esp8266_variant(name, v, pio):
    section = f"env:{name}"
    board = json.loads((ROOT / "boards" / f"{pio.get(section, 'board').strip()}.json").read_text())
    build, upload = board["build"], board["upload"]
    flags = shlex.split(pio.get(section, "build_flags").replace("\n", " "))
    mhz = lambda value: int(value.rstrip("L")) // 1000000
    pairs = {
        "defines": (set(v["defines"]), defines_of(pio.get(section, "build_flags")) | defines_of(build["extra_flags"])),
        "flags": (v["flags"], [f for f in flags if not f.startswith(("-D", "-Wl,"))]),
        "link_flags": (v["link_flags"], [f for f in flags if f.startswith("-Wl,") and not f.startswith("-Wl,-Map")]),
        "library_dirs": (v["library_dirs"], pio.get(section, "lib_extra_dirs").split()),
        "ignore_libraries": (set(v["ignore_libraries"]), set(pio.get(section, "lib_ignore").split())),
        "cpu_mhz": (v["cpu_mhz"], mhz(build["f_cpu"])),
        "flash_mode": (v["flash_mode"], build["flash_mode"]),
        "flash_mhz": (v["flash_mhz"], mhz(build["f_flash"])),
        "ldscript": (v["ldscript"], build["arduino"]["ldscript"]),
        "variant": (v["variant"], build["variant"]),
        "max_size": (v["max_size"], upload["maximum_size"]),
        "baud": (v["baud"], upload["speed"]),
        "platform": (load_toml(IDF_DIR / "toolchain.toml")["esp8266"]["platform"], pio.get(section, "platform").strip()),
    }
    return [f"{name}: {key}: {ours!r}, PlatformIO has {theirs!r}" for key, (ours, theirs) in pairs.items() if ours != theirs]


def check_platform_release(key):
    """Download the platform release and compare the IDF or Arduino core it uses with toolchain.toml."""
    pin = load_toml(IDF_DIR / "toolchain.toml")[key]
    with urllib.request.urlopen(pin["platform"], timeout=60) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    name = min((n for n in archive.namelist() if n.endswith("platform.json")), key=len)
    packages = json.loads(archive.read(name))["packages"]
    if key == "esp8266":                # a branch, resolve it to the commit
        used = packages["framework-arduinoespressif8266"]["version"]
        repository, branch = re.fullmatch(r"https://github.com/(.+)/archive/(.+)\.zip", used).groups()
        request = urllib.request.Request(f"https://api.github.com/repos/{repository}/commits/{branch}",
                                         headers={"Accept": "application/vnd.github.sha"})
        with urllib.request.urlopen(request, timeout=60) as response:
            used = f"https://github.com/{repository}/archive/{response.read().decode().strip()}.tar.gz"
    else:
        used = packages["framework-espidf"]["version"]
    return [] if used == pin["url"] else [f"toolchain.toml: {key}: url is {pin['url']}, the platform uses {used}"]


def cmd_check(args):
    pio = PlatformIO()
    variants = load_variants(with_user=False)
    reference = pio.variants()
    errors = [f"{n}: missing in variants.toml" for n in reference if n not in variants]
    errors += [f"{n}: not a PlatformIO environment" for n in variants if n not in reference]
    for name in reference:
        if name in variants:
            sdkconfig_fragments(variants[name])
            errors += compare_variant(name, variants[name], pio)
    esp8266 = load_esp8266_variants()
    for name, v in esp8266.items():
        errors += compare_esp8266_variant(name, v, pio)
    if args.online:
        for key in load_toml(IDF_DIR / "toolchain.toml"):
            errors += check_platform_release(key)
    for e in errors:
        print("ERROR:", e, file=sys.stderr)
    print(f"{len(reference) + len(esp8266)} PlatformIO environments compared, {len(errors)} differences")
    return 1 if errors else 0


# ------------------------------------------------------------------------------------------------

def main():
    sys.stdout.reconfigure(line_buffering=True)     # show finished variants at once, also in a log file
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("setup", help="install ESP-IDF, compilers and Python environment")
    p.add_argument("toolchain", nargs="*", metavar="TOOLCHAIN", help="idf55, idf61 (only ESP32-S31) or esp8266, default: all")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("list", help="show all variants")
    p.add_argument("--target", help="only for this chip, e.g. esp32c3")
    p.set_defaults(func=cmd_list)

    sources = argparse.ArgumentParser(add_help=False)
    sources.add_argument("--sources", choices=["scaffold", "tasmota"], default="scaffold",
                         help="scaffold: test application (default); tasmota: the real sources, fails until they are ported")

    p = sub.add_parser("build", parents=[sources], help="build firmware")
    p.add_argument("variants", nargs="+", metavar="VARIANT", help="variant names or 'all'")
    p.add_argument("-j", "--jobs", type=int, help="compile jobs per variant")
    p.add_argument("--parallel", type=int, default=1, help="variants to build at the same time, output goes to idf/build/logs")
    p.add_argument("--no-factory", action="store_true", help="only the application, no factory image")
    p.add_argument("--clean", action="store_true", help="remove the build directory (about 200 MB) of each variant which was built")
    p.add_argument("--configure-only", action="store_true", help="stop after CMake, e.g. to inspect the sdkconfig")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("flash", help="write the firmware to a device")
    p.add_argument("variant", metavar="VARIANT")
    p.add_argument("-p", "--port")
    p.add_argument("-b", "--baud", type=int)
    p.add_argument("--app", action="store_true", help="only the application, keep settings and file system")
    p.set_defaults(func=cmd_flash)

    for name, text in (("menuconfig", "change the sdkconfig of a build"), ("size", "show memory usage"),
                       ("size-components", "show memory usage per component")):
        p = sub.add_parser(name, parents=[sources], help=text)
        p.add_argument("variant", metavar="VARIANT")
        p.set_defaults(func=cmd_target)

    p = sub.add_parser("clean", help="remove build directories")
    p.add_argument("variants", nargs="+", metavar="VARIANT")
    p.set_defaults(func=cmd_clean)

    p = sub.add_parser("check", help="compare the variants with the PlatformIO environments")
    p.add_argument("--online", action="store_true", help="also compare the IDF version with the platform release")
    p.set_defaults(func=cmd_check)

    argv = sys.argv[1:]
    if argv and argv[0].startswith("tasmota"):
        argv.insert(0, "build")
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except BuildError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
