# Tasmota without PlatformIO, Tasmota32 without Arduino

This document describes the goal, the architecture and the order of work. How to port code is in [MIGRATION.md](MIGRATION.md), how to build is in [../README.md](../README.md).

## Goal

1. Tasmota for the ESP32 family uses ESP-IDF only. No Arduino core, no Arduino libraries, no Arduino API calls.
2. When this is done, CMake and Ninja replace PlatformIO for the ESP32 variants.
3. All Tasmota32 variants stay available. Each one is built with a single command: `idf/tasbuild.py build tasmota32c3`.

ESP8266 keeps the Arduino core and keeps sharing the sources with ESP32. Only its build system changes to CMake and Ninja, as a separate line of work: see [ESP8266](#esp8266).

## Where we are

Measured with `idf/tools/arduino_audit.py` on 2027-01-02 (commit 079adaa4c). It counts the use of Arduino APIs in code which is compiled for ESP32. Library examples are not considered.

| Use of | Tasmota sources | Libraries |
|---|---:|---:|
| `delay()`, `millis()`, ... | 972 | 1063 |
| `String` | 847 | 916 |
| GPIO functions | 606 | 695 |
| `WiFi.`, `ETH.` and events | 452 | 30 |
| Web server, HTTP client, DNS server | 400 | 124 |
| `Wire` | 340 | 592 |
| Sockets, `IPAddress` | 303 | 195 |
| File systems | 186 | 146 |
| `Serial` and streams | 120 | 787 |
| `SPI` | 98 | 272 |
| `ESP.` | 69 | 38 |
| PWM and ADC | 42 | 48 |
| `Ticker` | 30 | 0 |
| `Update` | 12 | 19 |

Library numbers are an upper limit, as not every library is used on ESP32.

Three facts shape the plan:

- **A large part is easy.** Of the 409 driver, sensor, energy, light and display files, 130 use no Arduino API at all. Another 104 only need time and GPIO functions, 33 more only I2C, SPI or ADC in addition.
- **The hard part is concentrated.** Network, web server and file system are used in few places: `support_wifi.ino`, `xdrv_01_9_webserver.ino`, `xdrv_50_filesystem.ino`, `xdrv_10_scripter.ino` and the Berry drivers `xdrv_52_*`.
- **Flash is tight.** `tasmota32c5ser-safeboot` has 835696 bytes in a partition of 851968. Nothing may make safeboot larger.

## Architecture

```
  tasmota/*.ino                shared by ESP8266 and ESP32
  lib/*                        libraries, only those which are ported or native IDF
        |
        v
  lib/default/TasHal           Tasmota's own small API, e.g. HalPinWrite(), HalMillis()
        |
        +-- ESP-IDF backend    ESP32
        +-- Arduino backend    ESP8266, and ESP32 during the migration
```

### One HAL with a switch for each module

Shared code cannot call the IDF directly, because ESP8266 has to compile it too. It calls `Hal...` functions. ESP32-only code may use the IDF directly where this is simpler.

Every HAL module (time, GPIO, I2C, ...) has two backends. In PlatformIO builds the Arduino backend is the default: thin inline functions, so porting a caller does not change the behaviour. When no caller of the Arduino functions is left, the module is switched to the IDF backend with one define, still in the PlatformIO build. So every step is tested by the users of the development builds, long before CMake builds the releases.

The switch has to be made for a whole module. Mixing does not work. Arduino's `digitalWrite()` silently ignores a pin which was not configured with Arduino's `pinMode()`, so a relay would just not switch.

### The HAL is not a second Arduino

It contains what Tasmota uses and nothing else. It has no classes like `TwoWire` or `HardwareSerial` and no global objects. Code which needs an Arduino class to compile has to be changed, not supported.

### The `.ino` files stay

`tasmota.ino` and the files in `tasmota_*/` are merged into one C++ file, as PlatformIO does. The sources depend on this: shared static variables, order of the files, generated prototypes. ESP8266 needs it anyway. `idf/tools/ino2cpp.py` does the merge for CMake. For the current sources it generates the same 6423 prototypes in the same order as PlatformIO.

### The Tasmota platform stays the master

`idf/toolchain.toml` names the IDF which the platform release in `platformio_tasmota32.ini` uses, at the moment IDF 5.5.5 for platform 2026.12.50 and IDF 6.1.1 for ESP32-S31. The sdkconfig fragments are copies of those the Tasmota framework is built from. `tasbuild.py check` fails if they no longer match.

## Order of work

Each phase ends with a state that can be released. Releases are built with PlatformIO until phase 7 is complete.

| Phase | Content | Done when |
|---|---|---|
| 0 | Build scaffold, variant table, audit, first HAL modules (time, GPIO) | **Done** |
| 1 | Time, GPIO, PWM, ADC, `Ticker`, `ESP.` functions, watchdog, pin ownership | `time`, `gpio`, `analog`, `ticker` and `esp` are 0 in `tasmota/`, and their HAL modules run on the IDF backend |
| 2 | UART (`TasmotaSerial`, console), I2C, SPI | `serial`, `wire` and `spi` are 0 in `tasmota/` |
| 3 | `String` and `Stream` | `string` and `stream` are 0 in `tasmota/` |
| 4 | File systems, OTA update | `fs` and `update` are 0 in `tasmota/` |
| 5 | Network: WiFi, Ethernet, sockets, TLS client, MQTT, DNS, mDNS, HTTP client, web server | `wifi`, `socket` and `http` are 0 in `tasmota/` |
| 6 | Libraries which are still in use | `tasbuild.py build tasmota32 --sources tasmota` links |
| 7 | Change of the build system | see below |

Libraries are ported in the phase of the bus they use. Phase 6 is for the rest. Safeboot has the fewest dependencies, so it is the first firmware to become free of Arduino, after phase 5.

The audit numbers may only go down. `arduino_audit.py --check` compares them with a baseline.

### Phase 7: change of the build system

1. All variants build with `--sources tasmota`, and the scaffold is removed.
2. The size of each firmware is compared with the PlatformIO build. Safeboot has to fit in all partition tables.
3. Hardware test for each chip: boot, WiFi, Ethernet, OTA from the last Arduino based release and back, settings and file system are kept.
4. Both builds run in CI for one release cycle. Releases come from CMake.
5. When ESP8266 has changed too, PlatformIO is removed completely. Until then only the ESP32 parts of `platformio*.ini`, `boards/esp32*.json`, `pio-tools/`, `pins_arduino/` and `tasbuild.py check` are removed.

## ESP8266

### Why it keeps Arduino

ESP-IDF does not support ESP8266. The alternative would be the ESP8266_RTOS_SDK, which corresponds to an old state of ESP-IDF and would need its own port of every driver. FreeRTOS would also need RAM and flash which ESP8266 does not have to spare. So ESP8266 uses the Arduino backend of the HAL permanently.

### Changing the build system

This does not depend on the phases above. ESP8266 can change before ESP32, as no source has to be ported.

It is less work than it seems. The Arduino core contains the SDK, the linker scripts and the tool which creates the image. The compiler is the one ESP-IDF 5.5 installs for ESP32, it supports ESP8266 as well. Only the Arduino core has to be downloaded in addition.

**Proof of concept:** `idf/tasbuild.py build tasmota` builds the real firmware. Compared with PlatformIO, same sources and same settings:

| | PlatformIO | CMake |
|---|---:|---:|
| `tasmota.bin` | 642352 bytes | 642240 bytes |
| IRAM (`.text` and `.text1`) | 30413 bytes | 30393 bytes |
| RAM (`.data`, `.rodata`, `.bss`, `.noinit`) | 41428 bytes | 41428 bytes |

With the same link order and the same paths the files have the same size, and all but one function are in the same kind of memory. The differences are explained:

- PlatformIO stores the installation path of the core in the firmware, in error messages. The CMake build removes it.
- `__wrap_vprintf()` is in flash instead of IRAM. The linker script selects code by file name (`*.cpp.o`), and PlatformIO names this object `printf_stubs.o`.
- The libraries are linked in alphabetical order.

Tested on 2027-01-02 on an ESP8266EX with 4 MB flash, with the 1 MB layout of `tasmota`: flashing over a PlatformIO build keeps the settings, WiFi, MQTT, console and web pages work, free heap is the same. OTA works from the CMake build to the official development build and back, each time by way of the official `tasmota-minimal`. **Not tested:** relays, sensors, a device with 1 MB flash, longer operation.

### What is left to do

| Step | Content | Done when |
|---|---|---|
| 1 | Complete the hardware test: relays, sensors, a device with 1 MB flash, some days of operation | It behaves like the PlatformIO build |
| 2 | The other 36 variants in `esp8266/variants.toml`: two more boards (`esp8266_4M2M`, `esp8266_zbbridge`), variants with fewer library folders, 27 languages | `tasbuild.py check` compares all of them, and none is larger than with PlatformIO |
| 3 | Compression with zopfli. `tasmota.bin.gz` has 461433 bytes, PlatformIO reaches 454046. Devices with 1 MB need the smaller file for OTA | Same size as with PlatformIO |
| 4 | File system images, compression of the web pages, map files | The release files are complete |
| 5 | Both builds in CI for one release cycle, then releases come from CMake | |

Libraries are found with the rules of PlatformIO (`library.json`, `library.properties`), but without searching the sources for `#include`. Every library which fits ESP8266 is compiled, the linker takes what is used. A new library works without changing the build.

## Decisions to be made

These choices change the work and should be made by the maintainers. Each has a recommendation.

| # | Question | Needed for | Recommendation |
|---|---|---|---|
| 1 | What replaces `String`? | Phase 3 | `char` buffers and the existing `Response...` functions in the core. Where a dynamic string is needed, a small own class `TasString` with the methods in use. `std::string` has no number formatting or `replace()` like `String`, so it would change more code. |
| 2 | What replaces the web server? | Phase 5 | An own server class on sockets which is called from `loop()`. `esp_http_server` runs the handlers in its own task, and the web handlers of all drivers access global data without locks. Berry already uses `esp_http_server` and keeps it. |
| 3 | Flash frequency of ESP32 boards | Phase 7 | The `esp32` board sets 40 MHz, but the prebuilt framework libraries are configured for 80 MHz flash and PSRAM. A native build has one setting for both. The scaffold uses the board value (40 MHz), which is the safe one. 80 MHz needs a test with slow flash chips, 40 MHz a test of the PSRAM speed. |
| 4 | What happens to libraries without a maintainer or users? | Phase 6 | Ask before porting. Each library in `lib/lib_deprecated` which is dropped saves work. This removes features, so it needs a decision for each one. |

## Risks

| Risk | Measure |
|---|---|
| **Firmware size without LTO.** PlatformIO compiles Tasmota with `-flto`, ESP-IDF has no option for it. | Compare after phase 1 with safeboot. If needed, LTO is enabled for the Tasmota components only. |
| **Drift.** New drivers keep adding Arduino calls while the old ones are ported. | `arduino_audit.py --check` makes new calls visible. It should run in CI from phase 1 on. Contributors use the HAL as soon as a module exists. |
| **Changed behaviour on rare hardware.** | One module at a time, switched in the development builds, with a define to go back. |
| **The OTA path breaks.** Devices in the field update from an Arduino based firmware. | Partition tables, OTA data, NVS and the file system format stay as they are. The scaffold already uses them. |
| **Two reference configurations.** | `tasbuild.py check` compares all 69 Tasmota32 variants and `tasmota` with the PlatformIO environments. |
| **Code in the wrong memory on ESP8266.** The linker script depends on file names. | `esp8266/object_names.cmake` sets them. Without it the link fails, as IRAM overflows. |
