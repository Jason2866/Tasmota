/*
  app_main.cpp - start of Tasmota32 without Arduino

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

/*********************************************************************************************\
 * Replaces main.cpp and initArduino() of the Arduino core. setup() and loop() are those of
 * tasmota.ino. Still to be ported from there, together with the code which needs it:
 * - release of the Bluetooth memory if Bluetooth is not used
 * - feeding the USB CDC console
\*********************************************************************************************/

#include <TasHal.h>

#include "esp_heap_caps.h"
#include "esp_private/esp_psram_extram.h"
#include "esp_psram.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"

// Tasmota has its own version in support_esp32.ino, it returns SET_ESP32_STACK_SIZE
__attribute__((weak)) size_t getArduinoLoopTaskStackSize(void) {
  return 8 * 1024;
}

void setup(void);
void loop(void);

static void InitNvs(void) {
  esp_err_t err = nvs_flash_init();
  if ((ESP_ERR_NVS_NO_FREE_PAGES == err) || (ESP_ERR_NVS_NEW_VERSION_FOUND == err)) {
    nvs_flash_erase();
    nvs_flash_init();
  }
}

// With CONFIG_SPIRAM_BOOT_INIT the IDF has done this before app_main()
static void InitPsram(void) {
#if defined(CONFIG_SPIRAM) && !defined(CONFIG_SPIRAM_BOOT_INIT)
  if (esp_psram_init() != ESP_OK) { return; }
  if (esp_psram_extram_add_to_heap_allocator() != ESP_OK) { return; }
  heap_caps_malloc_extmem_enable(CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL);
#endif
}

static void LoopTask(void *) {
  setup();
  while (true) {
#ifdef CONFIG_FREERTOS_UNICORE
    // Give the idle task a chance to run if loop() never waits
    static uint32_t last_yield = 0;
    if (HalMillis() - last_yield > 2000) {
      last_yield = HalMillis();
      vTaskDelay(5);
    }
#endif
    loop();
  }
}

extern "C" void app_main(void) {
  InitPsram();
  InitNvs();
  // Same priority and core as the loop task of Arduino
  xTaskCreatePinnedToCore(LoopTask, "loopTask", getArduinoLoopTaskStackSize(), nullptr, 1, nullptr, configNUM_CORES - 1);
}
