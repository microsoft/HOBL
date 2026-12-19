# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

if(NOT OPENCV_VERSION_MAJOR EQUAL 5)
    return()
endif()

# Ask OpenCV to use the same dispatch object libraries as its VS generator.
set(OPENCV_CMAKE_CPU_OPTIMIZATIONS_FORCE_TARGETS ON)

function(hobl_link_arm64_mlas)
    if(NOT OPENCV_DNN_MLAS OR TARGET opencv_dnn_mlas OR NOT CV_CLANG_CL OR
       NOT OPENCV_DNN_MLAS_SKIP_REASON STREQUAL "Windows kernels are only available for MSVC ARM64")
        return()
    endif()

    # OpenCV recognizes the Windows ARM64 kernels with cl.exe only. Compile the
    # same vendored C++ and Windows assembly with clang-cl and the VS assembler.
    set(mlas "${OpenCV_SOURCE_DIR}/3rdparty/mlas")
    get_directory_property(common_sources DIRECTORY "${mlas}" DEFINITION mlas_common_srcs)
    if(NOT common_sources)
        message(FATAL_ERROR "Cannot find the vendored MLAS source list for Windows ARM64")
    endif()
    find_program(MLAS_ARMASM64 armasm64 REQUIRED)
    set(MLAS_HAS_ASM TRUE CACHE INTERNAL "" FORCE)
    set(objects "")
    foreach(kernel IN ITEMS SgemmKernelNeon SgemvKernelNeon)
        set(asm "${mlas}/lib/arm64/${kernel}.asm")
        set(obj "${CMAKE_BINARY_DIR}/3rdparty/mlas/${kernel}.obj")
        set(pp "${CMAKE_BINARY_DIR}/3rdparty/mlas/${kernel}.i")
        add_custom_command(OUTPUT "${obj}" BYPRODUCTS "${pp}"
            COMMAND "${CMAKE_CXX_COMPILER}" "--target=${CMAKE_CXX_COMPILER_TARGET}" /nologo /TC /P /clang:-P "/Fi${pp}" "${asm}"
            COMMAND "${MLAS_ARMASM64}" "${pp}" "${obj}"
            DEPENDS "${asm}" VERBATIM)
        list(APPEND objects "${obj}")
    endforeach()
    add_library(opencv_dnn_mlas OBJECT ${common_sources} ${objects})
    target_include_directories(opencv_dnn_mlas PRIVATE "${mlas}/inc" "${mlas}/lib" "${OpenCV_SOURCE_DIR}/modules/core/include")
    target_compile_definitions(opencv_dnn_mlas PRIVATE BUILD_MLAS_NO_ONNXRUNTIME=1 MLAS_OPENCV_THREADING=1 MLAS_GEMM_ONLY=1)
    # mlasi.h tests for macros; Clang provides these ACLE intrinsics as inline
    # functions. Keep the real functions instead of selecting MSVC-only aliases.
    target_compile_definitions(opencv_dnn_mlas PRIVATE vmaxvq_f32=vmaxvq_f32 vminvq_f32=vminvq_f32)
    target_sources(opencv_world PRIVATE $<TARGET_OBJECTS:opencv_dnn_mlas> ${objects})
    target_include_directories(opencv_world PRIVATE "${mlas}/inc")
    add_compile_definitions(HAVE_MLAS=1)
    set(OPENCV_DNN_MLAS_ENABLED 1 CACHE INTERNAL "" FORCE)
    set(OPENCV_DNN_MLAS_EXTERNAL_OBJECTS "${objects}" CACHE INTERNAL "" FORCE)
    set(OPENCV_DNN_MLAS_SKIP_REASON "" CACHE INTERNAL "" FORCE)
    message(STATUS "DNN: linking vendored Windows ARM64 MLAS kernels into opencv_world with clang-cl")
endfunction()

cmake_language(DEFER CALL hobl_link_arm64_mlas)
