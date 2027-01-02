# The linker script of the Arduino core selects the code for flash by file name, e.g. "*.cpp.o".
# By default CMake would use ".obj" for this target, and everything would end up in IRAM.
foreach(lang C CXX ASM)
  set(CMAKE_${lang}_OUTPUT_EXTENSION .o)
endforeach()
