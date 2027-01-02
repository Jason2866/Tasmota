# Tasmota32 with ESP-IDF. Use idf/tasbuild.py to configure and build, it writes variant.cmake.
cmake_minimum_required(VERSION 3.22)

set(TASMOTA_VARIANT_FILE "${CMAKE_BINARY_DIR}/variant.cmake")
if(NOT EXISTS "${TASMOTA_VARIANT_FILE}")
  message(FATAL_ERROR "No variant selected. Build with: idf/tasbuild.py build tasmota32")
endif()
include("${TASMOTA_VARIANT_FILE}")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${TASMOTA_VARIANT_FILE}")

get_filename_component(TASMOTA_ROOT "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)

# Visible in the component CMakeLists.txt
idf_build_set_property(TASMOTA_ROOT "${TASMOTA_ROOT}")
idf_build_set_property(TASMOTA_DEFINES "${TASMOTA_DEFINES}")
idf_build_set_property(TASMOTA_SOURCES "${TASMOTA_SOURCES}")

project(${TASMOTA_VARIANT})
