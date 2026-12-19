# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Keep package builds outside the measured OpenCV tree, including its clean target.
function(hobl_prepare_openexr output)
    file(STRINGS "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/openexr-vcpkg-revision.txt" revision)
    set(root "${WORK_ROOT}/deps/vcpkg-${revision}")
    if(CMAKE_HOST_WIN32 AND ARCH MATCHES "^(arm64|x64)$")
        set(triplet "${ARCH}-windows-static-md")
        set(tool "${root}/vcpkg.exe")
        set(bootstrap "${root}/bootstrap-vcpkg.bat")
    elseif(CMAKE_HOST_APPLE AND ARCH MATCHES "^(arm64|x86_64)$")
        string(REPLACE "x86_64" "x64" cpu "${ARCH}")
        set(triplet "${cpu}-osx")
        set(tool "${root}/vcpkg")
        set(bootstrap "${root}/bootstrap-vcpkg.sh")
    else()
        message(FATAL_ERROR "Unsupported OpenEXR package target: ${CMAKE_HOST_SYSTEM_NAME}/${ARCH}")
    endif()
    file(MAKE_DIRECTORY "${WORK_ROOT}/deps")
    file(LOCK "${WORK_ROOT}/deps/openexr.lock" GUARD FUNCTION TIMEOUT 1800)
    if(NOT EXISTS "${root}/.git")
        execute_process(COMMAND "${GIT_EXECUTABLE}" -c core.longpaths=true clone --quiet --depth=1
            --branch 2026.10.16 https://github.com/microsoft/vcpkg.git "${root}" COMMAND_ERROR_IS_FATAL ANY)
    endif()
    execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${root}" rev-parse HEAD OUTPUT_VARIABLE head
        OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    if(NOT head STREQUAL revision)
        message(FATAL_ERROR "Expected vcpkg ${revision} at ${root}, found ${head}")
    endif()
    if(CMAKE_HOST_WIN32 AND WORKSPACE_VOLUME AND NOT WORKSPACE_VOLUME STREQUAL "default")
        # Classic install uses these subdirectories of --vcpkg-root. They can
        # be empty on a cache hit; never create them before cloning the root.
        file(MAKE_DIRECTORY "${root}/buildtrees" "${root}/packages")
    endif()
    if(NOT EXISTS "${tool}")
        execute_process(COMMAND "${bootstrap}" -disableMetrics WORKING_DIRECTORY "${root}" COMMAND_ERROR_IS_FATAL ANY)
    endif()
    execute_process(COMMAND "${CMAKE_COMMAND}" -E env VCPKG_DISABLE_METRICS=1
        "${tool}" install "openexr:${triplet}" "--vcpkg-root=${root}" --classic
        WORKING_DIRECTORY "${root}" COMMAND_ERROR_IS_FATAL ANY)
    set(prefix "${root}/installed/${triplet}")
    if(NOT EXISTS "${prefix}/share/openexr/OpenEXRConfig.cmake")
        message(FATAL_ERROR "Missing OpenEXR CMake package in ${prefix}")
    endif()
    set(${output} "${prefix}" PARENT_SCOPE)
endfunction()
