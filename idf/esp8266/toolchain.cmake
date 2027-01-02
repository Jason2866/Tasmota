# The Xtensa compiler of ESP-IDF builds for ESP8266 as well, see "-mdynconfig" in CMakeLists.txt
set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_PROCESSOR xtensa)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
set(CMAKE_C_COMPILER xtensa-esp-elf-gcc)
set(CMAKE_CXX_COMPILER xtensa-esp-elf-g++)
set(CMAKE_ASM_COMPILER xtensa-esp-elf-gcc)
set(CMAKE_AR xtensa-esp-elf-gcc-ar)
set(CMAKE_RANLIB xtensa-esp-elf-gcc-ranlib)
