# Porting code from Arduino to ESP-IDF

For everyone who changes a driver, a core file or a library. Why it is done this way is in [CONCEPT.md](CONCEPT.md).

## Port a file

1. See what is left to do:

   ```sh
   idf/tools/arduino_audit.py                  # summary
   idf/tools/arduino_audit.py --files gpio     # files which use the GPIO functions, most hits first
   idf/tools/arduino_audit.py --libs           # the same for the libraries
   ```

2. Replace the Arduino calls with the table below. Do not change anything else in the same commit.
3. Build with PlatformIO for ESP32 **and** ESP8266, and test. This is the firmware users get.
4. When the audit finds nothing more in the file, add it to `idf/tools/ported_files.txt`. The check then fails if Arduino calls come back.
5. Run `idf/tools/arduino_audit.py --write-baseline` and commit the new numbers with the change.

`idf/tasbuild.py build tasmota32 --sources tasmota` tries to compile the real sources without Arduino. It stops at the first missing Arduino header, until phase 6 is done.

## What replaces what

**HAL** is ready to use, with `#include <TasHal.h>`:

| Arduino | HAL |
|---|---|
| `millis()`, `micros()` | `HalMillis()`, `HalMicros()` |
| `delay()`, `delayMicroseconds()`, `yield()` | `HalDelay()`, `HalDelayMicroseconds()`, `HalYield()` |
| `pinMode(pin, OUTPUT)` | `HalPinMode(pin, HAL_PIN_OUTPUT)` |
| `digitalWrite()`, `digitalRead()` | `HalPinWrite()`, `HalPinRead()` |
| `attachInterruptArg(pin, isr, arg, CHANGE)` | `HalPinAttachInterrupt(pin, isr, arg, HAL_PIN_CHANGE)` |
| `attachInterrupt(pin, isr, mode)` | The same function. The ISR gets a `void *arg` |
| `PROGMEM`, `PSTR()`, `..._P()` | Stay, `TasHalFlash.h` has them without Arduino |

**Not available yet.** Planned replacement, in the order of the phases:

| Arduino | Replacement on ESP32 | Phase |
|---|---|---|
| `analogWrite()`, `ledc...()` | `driver/ledc.h`, based on the PWM code in `esp8266toEsp32.cpp` | 1 |
| `analogRead()` | `esp_adc/adc_oneshot.h` with calibration | 1 |
| `Ticker` | `esp_timer` | 1 |
| `ESP.restart()`, `ESP.getFreeHeap()`, ... | `esp_restart()`, `heap_caps_get_free_size()`, ... Most have a wrapper in `support_esp32.ino` | 1 |
| `perimanSetPinBus()` and others | Own table with the owner of each pin. Used by the GPIO viewer and Ethernet | 1 |
| `Serial`, `HardwareSerial` | `driver/uart.h`, USB console with `usb_serial_jtag` or TinyUSB | 2 |
| `Wire` | `driver/i2c_master.h`, behind the existing functions in `support_a_i2c.ino` | 2 |
| `SPI` | `driver/spi_master.h` | 2 |
| `String` | `char` buffers, else `TasString` (see CONCEPT.md, decision 1) | 3 |
| `Stream`, `Print` | Plain functions with buffer and length | 3 |
| `LittleFS`, `SD`, `File` | `esp_vfs` with `fopen()`, `opendir()`, ... | 4 |
| `Update` | `esp_ota_ops.h` | 4 |
| `WiFi`, `ETH` | `esp_wifi.h`, `esp_eth.h`, `esp_netif.h`, `esp_event.h` | 5 |
| `IPAddress` | `ip_addr_t` from lwIP | 5 |
| `WiFiClient`, `WiFiUDP` | lwIP sockets | 5 |
| `HTTPClient` | `esp_http_client` | 5 |
| `WebServer`, `DNSServer` | Own classes on sockets (see CONCEPT.md, decision 2) | 5 |

Wait with a category until its HAL module exists. Calling the IDF directly in shared code breaks ESP8266, and it mixes two drivers for the same hardware.

## Add a HAL module

1. `TasHalXxx.h` declares the functions. With `HAL_XXX_IDF` set to 0 they are inline functions which call Arduino.
2. `TasHalXxx_idf.cpp` has the ESP-IDF version, inside `#if HAL_XXX_IDF`. Add it to `idf/components/tas_hal/CMakeLists.txt` and to `ported_files.txt`.
3. Add `HAL_XXX_IDF` to `TasHalConfig.h`, for all three cases.
4. Put in only what Tasmota uses. Use functions and plain types, no Arduino classes.

## Switch a module to ESP-IDF in the PlatformIO build

This is the step which changes the behaviour for users, so it gets its own pull request.

1. The audit shows no use of this category in `tasmota/` and in the libraries which are built for ESP32.
2. Set `HAL_XXX_IDF` to 1 for ESP32 in `TasHalConfig.h`.
3. Test each chip family on hardware. Boards with special wiring first, such as shared buses, strapping pins and input-only pins.

Never switch while other code still calls the Arduino functions of this module.

## Traps

These are differences between Arduino and ESP-IDF which compile without a warning.

**GPIO**
- Arduino's `digitalWrite()` ignores a pin without a previous Arduino `pinMode()`. Pins set up by the IDF do not count.
- Tasmota reads outputs back. In the IDF an output needs `GPIO_MODE_INPUT_OUTPUT`, with `GPIO_MODE_OUTPUT` it always reads 0.
- `gpio_config()` also sets the interrupt type. Calling it for a pin with an interrupt switches the interrupt off. `HalPinMode()` handles this.
- Do not use `ESP_INTR_FLAG_IRAM` for the GPIO interrupt service. `gpio_set_level()` and `gpio_get_level()` are in flash, so the chip would crash when flash is written. Arduino does not use the flag either.

**Time and tasks**
- `vTaskDelay()` counts ticks. Use `HalDelay()` or `pdMS_TO_TICKS()`.
- WiFi and IP events run in the event task, not in `loop()`. Only set flags or copy data there.
- `app_main()` starts the loop task with the same stack size, priority and core as Arduino. Code may rely on `loop()` being the only task which uses the Tasmota globals.

**Buses**
- `driver/i2c_master.h` and the old `driver/i2c.h` cannot be used in the same firmware. It compiles, but aborts at boot. All libraries have to change together.
- Arduino's `SPI` and `spi_master` cannot share a bus without coordination. Today uDisplay wraps `spiTransaction` for this.

**Compiler and linker**
- `include/esp32x_fixes.h` changes `int32_t` on RISC-V, and with it the names of C++ functions. Every component with Tasmota code needs `REQUIRES tas_config`, or the linker does not find functions.
- The `--wrap` options for `analogWrite`, `ledcReadFreq`, `delay` and `spiTransaction` replace Arduino functions. They go away with their callers.
- The wraps for `panicHandler` and `xt_unhandled_exception` belong to the crash recorder and have to be added to the CMake build, but not for safeboot.

**Settings**
- PSRAM is not initialized by the IDF on `qio_ram` boards, because GPIO16/17 may be used for something else. `app_main()` does it.
- `CONFIG_ARDUINO_...` options do not exist any longer. `grep` for them in code you port.
- `ARDUINO_USB_MODE` selects the console in `tasmota.ino`, `support.ino` and `TasmotaSerial.cpp`. It needs an own define in phase 2.

## Port a library

Decide in this order:

1. **Is there an IDF component which does the same?** Use it, e.g. for mDNS, camera, JPEG, modem or LittleFS.
2. **Is the library used by more than one driver, or is it large?** Port it once, with the HAL. Check first if the upstream project supports ESP-IDF already.
3. **Does one small driver use it?** Often the driver needs a few register accesses. Move them into the driver and drop the library.
4. **Is nobody able to test it?** Ask before removing it.

The largest ones are IRremoteESP8266 (431 uses), RadioLib (414), HttpClientLight (302), ESP8266Audio (218) and ESP-Mail-Client (207).

Every library becomes a component in `idf/components/` with a `CMakeLists.txt` which points to the sources in `lib/`. `tas_hal` is the example.

## What happens to the PlatformIO scripts

| `pio-tools/` | In the ESP-IDF build |
|---|---|
| `pre_source_dir.py` | `tools/ino2cpp.py` |
| `post_esp32.py` | `tasbuild.py`: factory image, OTA data, file system. Missing: download of a prebuilt safeboot, detection of the flash size |
| `name-firmware.py` | Files are in `build_output/idf/` |
| `add_c_flags.py` | `components/tas_config` |
| `set_partition_table.py`, `strip-flags.py` | Not needed |
| `compress-html.py`, `gen-berry-*.py`, `solidify-from-url.py` | To be called from CMake, phase 6 |
| `picolibc_flags.py`, `esp32_stubs.py`, `wrap_aes.py`, `wrap_printf.py` | To be added to the CMake build, phase 6. They reduce the size, so they matter for safeboot |
| `override_copy.py`, `gzip-firmware.py`, `metrics-firmware.py`, `http-uploader.py`, `sftp-uploader.py` | To be added to `tasbuild.py`, phase 7 |
