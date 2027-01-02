/*
  TasHalTime_idf.cpp - time and delays with ESP-IDF

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#include "TasHalTime.h"

#if HAL_TIME_IDF

#include "esp_attr.h"
#include "esp_rom_sys.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static void HalFeedWatchdog(void) {
  // Returns ESP_ERR_NOT_FOUND for tasks which are not watched, this is not an error here
  (void)esp_task_wdt_reset();
}

uint32_t IRAM_ATTR HalMillis(void) {
  return (uint32_t)(esp_timer_get_time() / 1000);
}

uint32_t IRAM_ATTR HalMicros(void) {
  return (uint32_t)esp_timer_get_time();
}

void HalDelay(uint32_t ms) {
  if (ms) { HalFeedWatchdog(); }
  vTaskDelay(pdMS_TO_TICKS(ms));
  HalFeedWatchdog();
}

void IRAM_ATTR HalDelayMicroseconds(uint32_t us) {
  esp_rom_delay_us(us);
}

void HalYield(void) {
  taskYIELD();
  HalFeedWatchdog();
}

#endif  // HAL_TIME_IDF
