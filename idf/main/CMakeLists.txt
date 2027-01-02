idf_build_get_property(tasmota_root TASMOTA_ROOT)
idf_build_get_property(tasmota_sources TASMOTA_SOURCES)
idf_build_get_property(python PYTHON)

# Every component has to be listed here or in the component which uses it. Arduino is none of them.
set(requires tas_config tas_hal app_update esp_app_format esp_partition esp_psram esp_system esp_timer nvs_flash)

if(tasmota_sources STREQUAL "tasmota")
  # The real firmware. This fails until all sources and libraries are ported, see idf/docs/MIGRATION.md
  set(ino_cpp "${CMAKE_CURRENT_BINARY_DIR}/tasmota.ino.cpp")
  set(sources app_main.cpp "${ino_cpp}")
  set(includes "${tasmota_root}/tasmota" "${tasmota_root}/tasmota/include")
else()
  set(sources app_main.cpp scaffold.cpp)
  set(includes "")
endif()

idf_component_register(SRCS ${sources} INCLUDE_DIRS "." ${includes} PRIV_REQUIRES ${requires})

if(tasmota_sources STREQUAL "tasmota")
  file(GLOB ino_files CONFIGURE_DEPENDS "${tasmota_root}/tasmota/*.ino" "${tasmota_root}/tasmota/tasmota_*/*.ino")
  add_custom_command(
    OUTPUT "${ino_cpp}"
    COMMAND "${python}" "${CMAKE_CURRENT_LIST_DIR}/../tools/ino2cpp.py" "${tasmota_root}/tasmota" "${ino_cpp}"
    DEPENDS ${ino_files} "${CMAKE_CURRENT_LIST_DIR}/../tools/ino2cpp.py"
    COMMENT "Merging ino files" VERBATIM)
endif()
