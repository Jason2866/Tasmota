/*
  TasHalTime.h - time and delays

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#ifndef TASHALTIME_H
#define TASHALTIME_H

#include <stdint.h>
#include "TasHalConfig.h"

#if HAL_TIME_IDF

uint32_t HalMillis(void);                 // Time since boot in ms, overflows after 49.7 days
uint32_t HalMicros(void);                 // Time since boot in us, overflows after 71.6 minutes
void HalDelay(uint32_t ms);               // Other tasks run meanwhile. Resets the watchdog of the calling task
void HalDelayMicroseconds(uint32_t us);   // Busy waiting, can be used in an ISR
void HalYield(void);                      // Let tasks of the same priority run. Resets the watchdog

#else   // Arduino

#include <Arduino.h>

inline uint32_t HalMillis(void) { return millis(); }
inline uint32_t HalMicros(void) { return micros(); }
inline void HalDelay(uint32_t ms) { delay(ms); }
inline void HalDelayMicroseconds(uint32_t us) { delayMicroseconds(us); }
inline void HalYield(void) { yield(); }

#endif  // HAL_TIME_IDF

#endif  // TASHALTIME_H
