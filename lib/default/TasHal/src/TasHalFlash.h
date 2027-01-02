/*
  TasHalFlash.h - macros for data in flash

  SPDX-FileCopyrightText: 2027 Tasmota contributors

  SPDX-License-Identifier: GPL-3.0-only
*/

#ifndef TASHALFLASH_H
#define TASHALFLASH_H

/*********************************************************************************************\
 * ESP8266 needs these macros to access data in flash, so the shared sources keep them.
 * ESP32 reads flash like RAM, they have no effect there. This is what Arduino's pgmspace.h
 * provides, reduced to what is used in Tasmota.
\*********************************************************************************************/

#ifdef ARDUINO
#include <pgmspace.h>
#else  // No ARDUINO

#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define PROGMEM
#define PGM_P                     const char *
#define PGM_VOID_P                const void *
#define PSTR(s)                   (s)

#define pgm_read_byte(addr)       (*(const uint8_t *)(addr))
#define pgm_read_word(addr)       (*(const uint16_t *)(addr))
#define pgm_read_dword(addr)      (*(const uint32_t *)(addr))
#define pgm_read_float(addr)      (*(const float *)(addr))
#define pgm_read_ptr(addr)        (*(const void * const *)(addr))

#ifndef memcpy_P                  // may come from the compiler options
#define memcpy_P                  memcpy
#endif
#ifndef memcmp_P
#define memcmp_P                  memcmp
#endif
#define memchr_P                  memchr
#define memmove_P                 memmove
#define strlen_P                  strlen
#define strnlen_P                 strnlen
#define strcpy_P                  strcpy
#define strncpy_P                 strncpy
#define strlcpy_P                 strlcpy
#define strcat_P                  strcat
#define strncat_P                 strncat
#define strlcat_P                 strlcat
#define strcmp_P                  strcmp
#define strncmp_P                 strncmp
#define strcasecmp_P              strcasecmp
#define strncasecmp_P             strncasecmp
#define strstr_P                  strstr
#define strchr_P                  strchr
#define strrchr_P                 strrchr
#define sprintf_P                 sprintf
#define snprintf_P                snprintf
#define vsnprintf_P               vsnprintf
#define sscanf_P                  sscanf

#endif  // ARDUINO

#endif  // TASHALFLASH_H
