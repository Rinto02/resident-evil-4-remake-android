# The DLSS stand-in shaders compiled at build time with the NDK's glslc (vka_dlss.c): GSR2's convert and upscale and
# FSR 1's prep / RCAS, whose push constants carry the tonemap decision (vka_dlss_tm.h) and so change with it; convert
# and upscale also share the YCoCg range header (gsr2_ycocg.h, [re4-gsr2-range-v1]), so neither is precompiled any
# more (upscale's words used to sit in gsr2/vka_gsr2_spv.h, where a source edit could silently not ship). GSR2's
# activate stays precompiled there; EASU and the scaling copy in vka_dlss_fsr.h. Each header is the word list of one
# module (-mfmt=c), included as an array
set(GSR2_CONVERT ${GFX}/vk_android/gsr2/gsr2_convert.comp)
set(GSR2_CONVERT_HEADER ${GEN}/gsr2_convert_words.h)
set(GSR2_UPSCALE ${GFX}/vk_android/gsr2/gsr2_upscale.comp)
set(GSR2_UPSCALE_HEADER ${GEN}/gsr2_upscale_words.h)
set(DLSS_PREP ${GFX}/vk_android/fsr/dlss_prep.comp)
set(DLSS_PREP_HEADER ${GEN}/dlss_prep_words.h)
set(DLSS_RCAS ${GFX}/vk_android/fsr/dlss_rcas.comp)
set(DLSS_RCAS_HEADER ${GEN}/dlss_rcas_words.h)
add_custom_command(OUTPUT ${GSR2_CONVERT_HEADER}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${GEN}
  COMMAND ${NX_GLSLC} -O --target-env=vulkan1.1 -I${GFX}/vk_android/gsr2 -DGSR2_GLSL=1 -mfmt=c ${GSR2_CONVERT} -o ${GSR2_CONVERT_HEADER}
  DEPENDS ${GSR2_CONVERT} ${GFX}/vk_android/gsr2/gsr2_ycocg.h VERBATIM)
add_custom_command(OUTPUT ${GSR2_UPSCALE_HEADER}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${GEN}
  COMMAND ${NX_GLSLC} -O --target-env=vulkan1.1 -I${GFX}/vk_android/gsr2 -DGSR2_GLSL=1 -mfmt=c ${GSR2_UPSCALE} -o ${GSR2_UPSCALE_HEADER}
  DEPENDS ${GSR2_UPSCALE} ${GFX}/vk_android/gsr2/gsr2_ycocg.h VERBATIM)
add_custom_command(OUTPUT ${DLSS_PREP_HEADER}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${GEN}
  COMMAND ${NX_GLSLC} -O --target-env=vulkan1.1 -mfmt=c ${DLSS_PREP} -o ${DLSS_PREP_HEADER}
  DEPENDS ${DLSS_PREP} VERBATIM)
add_custom_command(OUTPUT ${DLSS_RCAS_HEADER}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${GEN}
  COMMAND ${NX_GLSLC} -O --target-env=vulkan1.1 -I${GFX}/vk_android/fsr -mfmt=c ${DLSS_RCAS} -o ${DLSS_RCAS_HEADER}
  DEPENDS ${DLSS_RCAS} ${GFX}/vk_android/fsr/dlss_srgb.h VERBATIM)
add_custom_target(nx_gsr2_convert DEPENDS ${GSR2_CONVERT_HEADER} ${GSR2_UPSCALE_HEADER} ${DLSS_PREP_HEADER} ${DLSS_RCAS_HEADER})
