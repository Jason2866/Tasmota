# The sources are in lib/default/TasHal, PlatformIO uses them as well
idf_build_get_property(tasmota_root TASMOTA_ROOT)
set(hal "${tasmota_root}/lib/default/TasHal/src")

idf_component_register(
  SRCS "${hal}/TasHalTime_idf.cpp" "${hal}/TasHalGpio_idf.cpp"
  INCLUDE_DIRS "${hal}"
  REQUIRES tas_config
  PRIV_REQUIRES esp_driver_gpio esp_timer esp_system)
