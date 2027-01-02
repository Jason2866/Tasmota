# Tasmota for ESP8266 with CMake, using the Tasmota Arduino core. Use idf/tasbuild.py to configure and
# build, it writes variant.cmake.
#
# The options are those of tools/platformio-build.py in the Arduino core, in the same order.
# Those of platformio.ini are in variants.toml.
cmake_minimum_required(VERSION 3.22)

set(variant_file "${CMAKE_BINARY_DIR}/variant.cmake")
if(NOT EXISTS "${variant_file}")
  message(FATAL_ERROR "No variant selected. Build with: idf/tasbuild.py build tasmota")
endif()
include("${variant_file}")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${variant_file}")

set(CMAKE_TOOLCHAIN_FILE "${CMAKE_CURRENT_LIST_DIR}/toolchain.cmake")
set(CMAKE_USER_MAKE_RULES_OVERRIDE "${CMAKE_CURRENT_LIST_DIR}/object_names.cmake")
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
project(${TASMOTA_VARIANT} LANGUAGES C CXX ASM)

get_filename_component(root "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
set(core "${ARDUINO_CORE}/cores/esp8266")
set(sdk "${ARDUINO_CORE}/tools/sdk")
get_filename_component(compiler_bin "${CMAKE_C_COMPILER}" DIRECTORY)
get_filename_component(compiler_dir "${compiler_bin}" DIRECTORY)

# Selects little endian and the instruction set of ESP8266
set(dynconfig "-mdynconfig=${compiler_dir}/lib/xtensa_esp8266.so")
# No threads on ESP8266, but the headers of this compiler expect them
file(GLOB gthr_single "${compiler_dir}/xtensa-esp-elf/include/c++/*/xtensa-esp-elf/bits/gthr-single.h")
if(NOT EXISTS "${compiler_dir}/lib/xtensa_esp8266.so" OR NOT gthr_single)
  message(FATAL_ERROR "The compiler in ${compiler_dir} does not support ESP8266")
endif()

# ------------------------------------------------------------------------------------------------
# Options for all code
# ------------------------------------------------------------------------------------------------

set(no_builtin -fno-builtin-memcpy -fno-builtin-memset -fno-builtin-bzero)

add_library(options INTERFACE)
target_compile_definitions(options INTERFACE
  ${TASMOTA_DEFINES}
  F_CPU=${BOARD_F_CPU} __ets__ ICACHE_FLASH ARDUINO=10805 FLASHMODE_${BOARD_FLASH_MODE} LWIP_OPEN_SRC
  NONOSDK22x_190703=1 TCP_MSS=1460 LWIP_FEATURES=0 LWIP_IPV6=0)
target_compile_options(options INTERFACE
  "$<$<COMPILE_LANGUAGE:CXX>:SHELL:-fno-rtti -Wno-register -fno-sized-deallocation -std=gnu++17 -fno-exceptions -Wno-self-move -Wno-dangling-reference>"
  "$<$<COMPILE_LANGUAGE:CXX>:SHELL:-D_GLIBCXX_GCC_GTHR_POSIX_H -include ${gthr_single}>"
  "$<$<COMPILE_LANGUAGE:C>:SHELL:-std=gnu17 -Wpointer-arith -Wno-implicit-function-declaration -fno-inline-functions>"
  "$<$<COMPILE_LANGUAGE:C>:SHELL:-Wno-old-style-declaration -fzero-init-padding-bits=all -fno-malloc-dce -Wno-enum-int-mismatch>"
  ${TASMOTA_FLAGS}
  -Os ${dynconfig} -mlongcalls -mtext-section-literals -falign-functions=4 -U__STRICT_ANSI__
  -ffunction-sections -fdata-sections -fno-exceptions -Werror=return-type -free -fipa-pta
  -Wno-frame-address ${no_builtin}
  -Wno-error=unused-function -Wno-error=unused-variable -Wno-error=unused-but-set-variable
  -Wno-error=deprecated-declarations -Wno-error=extra -Wno-unused-parameter -Wno-sign-compare
  -Wno-enum-conversion -gdwarf-4 -ggdb -freorder-blocks -mno-target-align -Wno-address
  -Wno-use-after-free -Wno-xor-used-as-pow -Wno-calloc-transposed-args -fstrict-volatile-bitfields
  -fno-jump-tables -fno-tree-switch-conversion)

add_library(core_includes INTERFACE)
target_include_directories(core_includes INTERFACE
  "${sdk}/include" "${sdk}/libc/xtensa-lx106-elf/include" "${core}" "${sdk}/lwip2/include"
  "${ARDUINO_CORE}/variants/${BOARD_VARIANT}")

# ------------------------------------------------------------------------------------------------
# Arduino core and libraries
# ------------------------------------------------------------------------------------------------

file(GLOB_RECURSE core_sources CONFIGURE_DEPENDS "${core}/*.c" "${core}/*.cpp" "${core}/*.S")
add_library(arduino_core STATIC ${core_sources})
target_link_libraries(arduino_core PRIVATE options core_includes)
# The core has __FILE__ in error messages. Keep the installation directory out of the firmware
target_compile_options(arduino_core PRIVATE "-fmacro-prefix-map=${ARDUINO_CORE}/=")

# A library sees its own headers first, then those of all others
add_library(library_includes INTERFACE)
set(libraries "")
foreach(name IN LISTS TASMOTA_LIBRARIES)
  target_include_directories(library_includes INTERFACE ${LIB_${name}_INCLUDES})
  if(LIB_${name}_SOURCES)
    add_library(${name} STATIC ${LIB_${name}_SOURCES})
    target_include_directories(${name} PRIVATE ${LIB_${name}_INCLUDES})
    target_compile_options(${name} PRIVATE ${LIB_${name}_FLAGS})
    target_link_libraries(${name} PRIVATE options library_includes core_includes)
    list(APPEND libraries ${name})
  endif()
endforeach()

# ------------------------------------------------------------------------------------------------
# Tasmota
# ------------------------------------------------------------------------------------------------

set(ino_cpp "${CMAKE_BINARY_DIR}/tasmota.ino.cpp")
file(GLOB ino_files CONFIGURE_DEPENDS "${root}/tasmota/*.ino" "${root}/tasmota/tasmota_*/*.ino")
add_custom_command(
  OUTPUT "${ino_cpp}"
  COMMAND "${PYTHON}" "${root}/idf/tools/ino2cpp.py" --arduino "${root}/tasmota" "${ino_cpp}"
  DEPENDS ${ino_files} "${root}/idf/tools/ino2cpp.py"
  COMMENT "Merging ino files" VERBATIM)

set(app_ld "${CMAKE_BINARY_DIR}/ld/local.eagle.app.v6.common.ld")
file(MAKE_DIRECTORY "${CMAKE_BINARY_DIR}/ld")
add_custom_command(
  OUTPUT "${app_ld}"
  COMMAND "${CMAKE_C_COMPILER}" -CC -E -P -DVTABLES_IN_FLASH -DFP_IN_IROM "${sdk}/ld/eagle.app.v6.common.ld.h" -o "${app_ld}"
  DEPENDS "${sdk}/ld/eagle.app.v6.common.ld.h"
  COMMENT "Generating linker script" VERBATIM)
add_custom_target(linker_script DEPENDS "${app_ld}")

# The files in pio-tools replace functions of the C library and the SDK by smaller ones
add_executable(firmware
  "${root}/pio-tools/printf_stubs.cpp" "${root}/pio-tools/aes_encrypt.cpp" "${root}/pio-tools/aes_rom.cpp"
  "${ino_cpp}")
add_dependencies(firmware linker_script)
set_target_properties(firmware PROPERTIES OUTPUT_NAME "${TASMOTA_VARIANT}" SUFFIX .elf LINK_DEPENDS "${app_ld}")
target_include_directories(firmware PRIVATE "${root}/tasmota" "${root}/tasmota/include")
target_link_libraries(firmware PRIVATE options library_includes core_includes)
target_link_directories(firmware PRIVATE
  "${sdk}/libc/xtensa-lx106-elf/lib" "${CMAKE_BINARY_DIR}/ld" "${sdk}/lib" "${sdk}/ld" "${sdk}/lib/NONOSDK22x_190703")
target_link_options(firmware PRIVATE
  -T "${BOARD_LDSCRIPT}"
  -Wl,--wrap=vprintf -Wl,--wrap=printf -Wl,--wrap=fprintf
  -Wl,--wrap=rijndaelKeySetupEnc -Wl,--wrap=aes_encrypt
  "-Wl,-Map,${CMAKE_BINARY_DIR}/${TASMOTA_VARIANT}.map" ${TASMOTA_LINK_FLAGS}
  -Os -Wl,--strip-debug ${dynconfig} -nostdlib -mlongcalls ${no_builtin} -nostartfiles
  -Wl,-no-warn-rwx-segments -Wl,--no-check-sections -Wl,-static -Wl,--gc-sections
  -Wl,-wrap,system_restart_local -Wl,-wrap,spi_flash_read
  "SHELL:-u app_entry" "SHELL:-u _DebugExceptionVector" "SHELL:-u _DoubleExceptionVector"
  "SHELL:-u _KernelExceptionVector" "SHELL:-u _NMIExceptionVector" "SHELL:-u _UserExceptionVector")
target_link_libraries(firmware PRIVATE
  -Wl,--start-group ${libraries} arduino_core
  -lhal -lphy -lpp -lnet80211 -lwpa -lcrypto -lmain -lwps -lbearssl -lespnow -lsmartconfig -lairkiss -lwpa2
  -lstdc++ -lm -lc -lgcc -llwip2-1460 -Wl,--end-group)

set(bin "${CMAKE_BINARY_DIR}/${TASMOTA_VARIANT}.bin")
string(TOLOWER "${BOARD_FLASH_MODE}" flash_mode)
add_custom_command(
  OUTPUT "${bin}"
  COMMAND "${PYTHON}" "${ARDUINO_CORE}/tools/elf2bin.py" --eboot "${ARDUINO_CORE}/bootloaders/eboot/eboot.elf"
          --app "$<TARGET_FILE:firmware>" --flash_mode ${flash_mode} --flash_freq ${BOARD_FLASH_MHZ}
          --flash_size ${BOARD_FLASH_SIZE} --path "${compiler_bin}" --out "${bin}"
  DEPENDS firmware
  COMMENT "Generating ${TASMOTA_VARIANT}.bin" VERBATIM)
add_custom_target(image ALL DEPENDS "${bin}")
