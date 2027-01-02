/*
  TasHalGpio.h - digital input and output

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#ifndef TASHALGPIO_H
#define TASHALGPIO_H

#include <stdint.h>
#include "TasHalConfig.h"

typedef void (*HalPinIsr)(void *arg);

#if HAL_GPIO_IDF

enum HalPinModes : uint8_t {
  HAL_PIN_INPUT,
  HAL_PIN_INPUT_PULLUP,
  HAL_PIN_INPUT_PULLDOWN,
  HAL_PIN_OUTPUT,                         // can be read back, as with Arduino on ESP32
  HAL_PIN_OUTPUT_OPEN_DRAIN
};

enum HalPinEdges : uint8_t { HAL_PIN_RISING, HAL_PIN_FALLING, HAL_PIN_CHANGE };

// All functions ignore pins which do not exist on the chip

// Configure a pin as GPIO. A former use of the pin by a peripheral ends. An attached interrupt is kept
bool HalPinMode(uint32_t pin, HalPinModes mode);
void HalPinWrite(uint32_t pin, uint32_t level);
uint32_t HalPinRead(uint32_t pin);

// The ISR does not run while the flash is written or erased, so edges can be missed meanwhile
bool HalPinAttachInterrupt(uint32_t pin, HalPinIsr isr, void *arg, HalPinEdges edge);
void HalPinDetachInterrupt(uint32_t pin);

#else   // Arduino

#include <Arduino.h>

enum HalPinModes : uint8_t {
  HAL_PIN_INPUT = INPUT,
  HAL_PIN_INPUT_PULLUP = INPUT_PULLUP,
#ifdef ESP8266
  HAL_PIN_INPUT_PULLDOWN = INPUT_PULLDOWN_16,   // GPIO16 only
#else
  HAL_PIN_INPUT_PULLDOWN = INPUT_PULLDOWN,
#endif
  HAL_PIN_OUTPUT = OUTPUT,
  HAL_PIN_OUTPUT_OPEN_DRAIN = OUTPUT_OPEN_DRAIN
};

enum HalPinEdges : uint8_t { HAL_PIN_RISING = RISING, HAL_PIN_FALLING = FALLING, HAL_PIN_CHANGE = CHANGE };

inline bool HalPinMode(uint32_t pin, HalPinModes mode) { pinMode(pin, mode); return true; }
inline void HalPinWrite(uint32_t pin, uint32_t level) { digitalWrite(pin, level); }
inline uint32_t HalPinRead(uint32_t pin) { return digitalRead(pin); }
inline bool HalPinAttachInterrupt(uint32_t pin, HalPinIsr isr, void *arg, HalPinEdges edge) {
  attachInterruptArg(pin, isr, arg, edge);
  return true;
}
inline void HalPinDetachInterrupt(uint32_t pin) { detachInterrupt(pin); }

#endif  // HAL_GPIO_IDF

#endif  // TASHALGPIO_H
