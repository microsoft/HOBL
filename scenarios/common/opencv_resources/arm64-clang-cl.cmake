# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Set source properties in the directory that owns the target, including
# opencv_world when the core sources are built into that library.
function(hobl_arm64_clang_sources)
    foreach(target IN ITEMS opencv_core opencv_world)
        if(TARGET ${target})
            set_property(SOURCE "${CMAKE_SOURCE_DIR}/modules/core/src/softfloat.cpp"
                TARGET_DIRECTORY ${target} APPEND PROPERTY COMPILE_OPTIONS /clang:-fno-delayed-template-parsing)
        endif()
    endforeach()
    set(selected_24 FALSE)
    if(HOBL_SELECTED_LLVM AND CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "24.0.0")
        set(selected_24 TRUE)
    endif()
    if(selected_24 AND TARGET libharfbuzz)
        # HarfBuzz promotes -Wunused to an error in its own header. Keep the
        # compiler's warnings but not the bundled library's promotion policy.
        target_compile_definitions(libharfbuzz PRIVATE HB_NO_PRAGMA_GCC_DIAGNOSTIC_ERROR)
    endif()
    if(CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "23.1.6" OR selected_24)
        # LLVM can select byte-sized jump table entries before the final
        # block layout exceeds their range. Keep /O2 and the exception model.
        if(CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "23.1.6")
            set(jump_table_options /clang:-mllvm /clang:-aarch64-enable-compress-jump-tables=false)
        else()
            # Use a public driver option common to both development snapshots.
            set(jump_table_options /clang:-fno-jump-tables)
        endif()
        if(TARGET libprotobuf)
            foreach(unit IN ITEMS descriptor generated_message_reflection wire_format)
                set_property(SOURCE "${CMAKE_SOURCE_DIR}/3rdparty/protobuf/src/google/protobuf/${unit}.cc"
                    TARGET_DIRECTORY libprotobuf APPEND PROPERTY COMPILE_OPTIONS ${jump_table_options})
            endforeach()
        endif()
        foreach(target IN ITEMS opencv_dnn opencv_world)
            if(TARGET ${target})
                set_property(SOURCE
                    "${CMAKE_SOURCE_DIR}/modules/dnn/misc/onnx/opencv-onnx.pb.cc"
                    "${CMAKE_SOURCE_DIR}/modules/dnn/misc/tensorflow/op_def.pb.cc"
                    "${CMAKE_SOURCE_DIR}/modules/dnn/src/layers/clip_layer.cpp"
                    "${CMAKE_SOURCE_DIR}/modules/dnn/src/tokenizer/core_bpe.cpp"
                    TARGET_DIRECTORY ${target} APPEND PROPERTY COMPILE_OPTIONS ${jump_table_options})
            endif()
        endforeach()
    endif()
endfunction()

cmake_language(DEFER CALL hobl_arm64_clang_sources)
