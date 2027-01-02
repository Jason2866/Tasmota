/*
  TasHalConfig.h - select the backend of each HAL module

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#ifndef TASHALCONFIG_H
#define TASHALCONFIG_H

/*********************************************************************************************\
 * Every HAL module has two backends:
 *   0 = Arduino   inline functions which call the Arduino function of the same purpose
 *   1 = ESP-IDF   ESP32 only, no Arduino code involved
 *
 * ESP8266 always uses Arduino. A build without Arduino always uses ESP-IDF.
 * ESP32 with Arduino (PlatformIO) uses Arduino by default. Switch a module to ESP-IDF, here or with
 * e.g. -DHAL_GPIO_IDF=1, when no code in the firmware calls the Arduino functions of this module
 * any longer. Mixing both does not work: Arduino's digitalWrite() for example silently ignores
 * pins which were not configured with Arduino's pinMode().
\*********************************************************************************************/

#if defined(ESP8266)
  #undef  HAL_TIME_IDF
  #define HAL_TIME_IDF 0
  #undef  HAL_GPIO_IDF
  #define HAL_GPIO_IDF 0
#elif !defined(ARDUINO)
  #undef  HAL_TIME_IDF
  #define HAL_TIME_IDF 1
  #undef  HAL_GPIO_IDF
  #define HAL_GPIO_IDF 1
#else
  #ifndef HAL_TIME_IDF
  #define HAL_TIME_IDF 0
  #endif
  #ifndef HAL_GPIO_IDF
  #define HAL_GPIO_IDF 0
  #endif
#endif

#endif  // TASHALCONFIG_H
