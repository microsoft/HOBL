# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Bundled WebP enables these x64 kernels under _MSC_VER. clang-cl also needs
# the corresponding target features when compiling the intrinsics themselves.
function(hobl_webp_dispatch suffix option)
    file(GLOB kernels "${CMAKE_CURRENT_SOURCE_DIR}/src/dsp/*_${suffix}.c")
    if(kernels)
        set_property(SOURCE ${kernels} APPEND PROPERTY COMPILE_OPTIONS "${option}")
    endif()
endfunction()

hobl_webp_dispatch(sse41 /clang:-msse4.1)
hobl_webp_dispatch(avx2 /clang:-mavx2)
