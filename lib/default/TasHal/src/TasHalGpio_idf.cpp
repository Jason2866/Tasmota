/*
  TasHalGpio_idf.cpp - digital input and output with ESP-IDF

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#include "TasHalGpio.h"

#if HAL_GPIO_IDF

#include "driver/gpio.h"
#include "soc/soc_caps.h"

// Kept here because gpio_config() also sets the interrupt type and the IDF offers no way to read it
static uint8_t hal_pin_intr_type[SOC_GPIO_PIN_COUNT] = { GPIO_INTR_DISABLE };

bool HalPinMode(uint32_t pin, HalPinModes mode) {
  if ((pin >= SOC_GPIO_PIN_COUNT) || !GPIO_IS_VALID_GPIO(pin)) { return false; }

  gpio_config_t conf = {};
  conf.pin_bit_mask = 1ULL << pin;
  conf.mode = GPIO_MODE_INPUT;
  conf.intr_type = (gpio_int_type_t)hal_pin_intr_type[pin];
  switch (mode) {
    case HAL_PIN_INPUT:
      break;
    case HAL_PIN_INPUT_PULLUP:
      conf.pull_up_en = GPIO_PULLUP_ENABLE;
      break;
    case HAL_PIN_INPUT_PULLDOWN:
      conf.pull_down_en = GPIO_PULLDOWN_ENABLE;
      break;
    case HAL_PIN_OUTPUT:
      conf.mode = GPIO_MODE_INPUT_OUTPUT;
      break;
    case HAL_PIN_OUTPUT_OPEN_DRAIN:
      conf.mode = GPIO_MODE_INPUT_OUTPUT_OD;
      break;
  }
  return (ESP_OK == gpio_config(&conf));
}

void HalPinWrite(uint32_t pin, uint32_t level) {
  if (pin < SOC_GPIO_PIN_COUNT) { gpio_set_level((gpio_num_t)pin, level); }
}

uint32_t HalPinRead(uint32_t pin) {
  return (pin < SOC_GPIO_PIN_COUNT) ? gpio_get_level((gpio_num_t)pin) : 0;
}

bool HalPinAttachInterrupt(uint32_t pin, HalPinIsr isr, void *arg, HalPinEdges edge) {
  if ((pin >= SOC_GPIO_PIN_COUNT) || !GPIO_IS_VALID_GPIO(pin)) { return false; }

  // No ESP_INTR_FLAG_IRAM: the GPIO functions of the IDF are in flash (CONFIG_GPIO_CTRL_FUNC_IN_IRAM
  // is not set), so an ISR must not run while the flash is written. Arduino does the same.
  // ESP_ERR_INVALID_STATE: the service is already installed, e.g. by another driver
  esp_err_t err = gpio_install_isr_service(0);
  if ((err != ESP_OK) && (err != ESP_ERR_INVALID_STATE)) { return false; }

  gpio_int_type_t type = (HAL_PIN_RISING == edge) ? GPIO_INTR_POSEDGE :
                         (HAL_PIN_FALLING == edge) ? GPIO_INTR_NEGEDGE : GPIO_INTR_ANYEDGE;
  if (gpio_set_intr_type((gpio_num_t)pin, type) != ESP_OK) { return false; }
  hal_pin_intr_type[pin] = type;
  gpio_input_enable((gpio_num_t)pin);     // also for pins used as output by a peripheral
  return (ESP_OK == gpio_isr_handler_add((gpio_num_t)pin, isr, arg));
}

void HalPinDetachInterrupt(uint32_t pin) {
  if ((pin >= SOC_GPIO_PIN_COUNT) || (GPIO_INTR_DISABLE == hal_pin_intr_type[pin])) { return; }

  gpio_isr_handler_remove((gpio_num_t)pin);
  gpio_set_intr_type((gpio_num_t)pin, GPIO_INTR_DISABLE);
  hal_pin_intr_type[pin] = GPIO_INTR_DISABLE;
}

#endif  // HAL_GPIO_IDF
