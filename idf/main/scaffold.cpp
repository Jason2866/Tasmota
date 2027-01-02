/*
  scaffold.cpp - test application of the ESP-IDF build

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

/*********************************************************************************************\
 * This is NOT Tasmota. It proves that toolchain, sdkconfig, partitions, boot sequence and HAL work
 * for a variant as long as the Tasmota sources are not ported. Output goes to the serial console.
\*********************************************************************************************/

#include <stdio.h>
#include <TasHal.h>

#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"

static void ShowPartitions(void) {
  esp_partition_iterator_t it = esp_partition_find(ESP_PARTITION_TYPE_ANY, ESP_PARTITION_SUBTYPE_ANY, nullptr);
  for (; it; it = esp_partition_next(it)) {
    const esp_partition_t *part = esp_partition_get(it);
    printf("  %-10s type %u subtype 0x%02X offset 0x%06X size 0x%06X\n", part->label, (unsigned)part->type,
           (unsigned)part->subtype, (unsigned)part->address, (unsigned)part->size);
  }
}

void setup(void) {
  printf("\nTasmota32 ESP-IDF scaffold, this is not a Tasmota firmware\n");
  printf("Chip %s, IDF %s, CPU %d MHz\n", CONFIG_IDF_TARGET, esp_app_get_description()->idf_ver, CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ);
  printf("Update URL %s\n", OTA_URL);
  printf("Free heap %u, free PSRAM %u\n", (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
         (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
  printf("Running from partition '%s'\n", esp_ota_get_running_partition()->label);
  ShowPartitions();
#ifdef ARDUINO
#error This build must not contain Arduino
#endif
  uint32_t start = HalMicros();
  HalDelay(20);
  printf("HalDelay(20) took %u us\n", (unsigned)(HalMicros() - start));
}

void loop(void) {
  static uint32_t seconds = 0;
  printf("Uptime %u s\n", (unsigned)seconds++);
  HalDelay(1000);
}
