# Defines and compiler options for all Tasmota code: application, HAL and libraries.
# A component gets them with "REQUIRES tas_config". The components of ESP-IDF do not see them.
idf_build_get_property(tasmota_root TASMOTA_ROOT)
idf_build_get_property(tasmota_defines TASMOTA_DEFINES)
idf_build_get_property(arch IDF_TARGET_ARCH)

idf_component_register(INCLUDE_DIRS "${tasmota_root}/include")

target_compile_definitions(${COMPONENT_LIB} INTERFACE ${tasmota_defines})

# esp32x_fixes.h makes int32_t an "int" on RISC-V too. This changes the mangled names of C++ functions,
# so it has to be the same in every file with Tasmota code.
target_compile_options(${COMPONENT_LIB} INTERFACE
  "SHELL:-include sdkconfig.h" "SHELL:-include esp32x_fixes.h"
  -free -fipa-pta -Wreturn-type
  # These GCC passes increase the code size despite -Os
  -fno-tree-dominator-opts -fno-move-loop-invariants -fno-early-inlining -fno-tree-tail-merge -fno-ssa-phiopt
  -Wno-switch-unreachable -Wno-stringop-overflow -Wno-deprecated-declarations
  $<$<COMPILE_LANGUAGE:CXX>:-Wno-volatile>
  $<$<COMPILE_LANGUAGE:C>:-Wno-discarded-qualifiers>
  $<$<COMPILE_LANGUAGE:C>:-Wno-implicit-function-declaration>
  $<$<COMPILE_LANGUAGE:C>:-Wno-incompatible-pointer-types>)

if(arch STREQUAL "xtensa")
  target_compile_options(${COMPONENT_LIB} INTERFACE -mno-target-align -fno-tree-loop-im)
  target_link_options(${COMPONENT_LIB} INTERFACE "-Wl,--size-opt")
endif()
