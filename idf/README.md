# Tasmota with CMake and Ninja

Build system for Tasmota without PlatformIO. ESP32 chips use plain ESP-IDF without Arduino, ESP8266 keeps the Arduino core.

> [!IMPORTANT]
> **Use PlatformIO for firmware.** This is not ready yet:
> - **ESP32:** the Tasmota sources still need Arduino. Until they are ported, all variants build a small test application with the real sdkconfig, partition table and flash layout of the variant.
> - **ESP8266:** `tasmota` builds the real firmware as a proof of concept. It has had a first test on a device, see the concept.

- [docs/CONCEPT.md](docs/CONCEPT.md): goal, architecture, order of work, open decisions
- [docs/MIGRATION.md](docs/MIGRATION.md): how to port code from Arduino to ESP-IDF

## Quick start

Needed are Python 3.11 or later and [uv](https://docs.astral.sh/uv/). `ccache` is optional, it makes building several variants much faster.

```sh
idf/tasbuild.py setup                       # once: ESP-IDF, compilers, Python packages
idf/tasbuild.py build tasmota32c3           # firmware and factory image
idf/tasbuild.py flash tasmota32c3 -p /dev/ttyUSB0
```

On Windows start it with `python idf\tasbuild.py`.

The firmware is in `build_output/idf/`. `tasmota32c3.bin` is for OTA updates. `tasmota32c3.factory.bin` contains bootloader, partition table, safeboot and file system, and is flashed to address 0.

`setup` installs to `~/.tasmota-idf`, or to the directory in the environment variable `TASMOTA_IDF_HOME`. Nothing else on the computer is changed. Only ESP32-S31 needs IDF 6.1, so `setup idf55` is enough for all other ESP32 chips. `setup esp8266` installs IDF 5.5 for the compiler and the Arduino core.

## Commands

| Command | Purpose |
|---|---|
| `setup [idf55\|idf61\|esp8266]` | Install ESP-IDF, the Arduino core for ESP8266 and tools |
| `list [--target esp32c3]` | Show all variants |
| `build VARIANT...` | Build one or more variants |
| `build all --parallel 4 --clean` | Build all Tasmota32 variants. `--clean` removes each build directory afterwards, otherwise all variants together need about 14 GB |
| `flash VARIANT -p PORT` | Write the factory image. **This erases the settings** of an ESP32. With `--app` only the firmware is written. ESP8266 keeps its settings |
| `menuconfig VARIANT` | Try sdkconfig options. Changes are lost when a fragment changes, permanent ones belong in `sdkconfig/` |
| `size VARIANT`, `size-components VARIANT` | Memory usage |
| `clean VARIANT...` | Remove build directories |
| `check [--online]` | Compare the variants with the PlatformIO environments |

`tasbuild.py COMMAND --help` shows all options. `build` can be left out: `idf/tasbuild.py tasmota32c3`.

## Variants

All 69 ESP32 environments of `platformio_tasmota_env32.ini` are in [variants.toml](variants.toml): 21 safeboot, 13 standard, 8 special and 27 language variants.

A variant names a board and its differences:

```toml
[variant.tasmota32-webcam]
board   = "esp32-fix"
defines = ["FIRMWARE_WEBCAM", "CAMERA_MODEL_AI_THINKER"]
```

Own variants belong in `variants_user.toml`, which is not tracked by git. Copy [variants_user_sample.toml](variants_user_sample.toml) to start. `user_config_override.h` is used as before.

ESP8266 variants are in [esp8266/variants.toml](esp8266/variants.toml), at the moment only `tasmota`: `idf/tasbuild.py build tasmota`.

**While PlatformIO builds the releases, its ini files are the reference.** Who changes an environment there, changes `variants.toml` too. `tasbuild.py check` finds the differences.

## Layout

| Path | Content |
|---|---|
| `tasbuild.py` | The command line tool |
| `toolchain.toml` | ESP-IDF versions with checksums |
| `variants.toml` | Chips, boards, variants, languages |
| `sdkconfig/idf55`, `sdkconfig/idf61` | Settings of the Tasmota framework, imported. Do not edit, see below |
| `sdkconfig/feature` | Settings of single variants, e.g. for a small safeboot |
| `main/` | `app_main()` and the test application |
| `esp8266/` | CMake project and variants for ESP8266 |
| `components/tas_config` | Defines and compiler options for all Tasmota code |
| `components/tas_hal` | Builds `lib/default/TasHal`, which PlatformIO uses as well |
| `tools/arduino_audit.py` | Counts what still depends on Arduino |
| `tools/ino2cpp.py` | Merges the `.ino` files |
| `tools/arduino_libs.py` | Finds the libraries for ESP8266 |
| `build/` | Build directories and logs, not tracked |

## New platform release

1. Enter the IDF release and the commit of `esp32-arduino-lib-builder` in `toolchain.toml`. Both are in `versions.txt` of the framework.
2. Run `idf/tools/import_sdkconfig.py`.
3. For ESP8266: enter the commit of the Arduino core. `check --online` shows the one the platform uses.
4. Run `idf/tasbuild.py check --online`, then `setup` and `build all`.
