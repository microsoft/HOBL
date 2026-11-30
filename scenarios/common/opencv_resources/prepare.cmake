# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

cmake_minimum_required(VERSION 3.24)
string(LENGTH "${VERSION_LABEL}" length)
if(VERSION_LABEL MATCHES "^[45]\\.x$")
    set(ref "refs/heads/${VERSION_LABEL}")
elseif(VERSION_LABEL MATCHES "^[0-9]+\\.[0-9]+\\.[0-9]+(-[A-Za-z0-9]+)?$")
    set(ref "refs/tags/${VERSION_LABEL}")
elseif(length EQUAL 40 AND VERSION_LABEL MATCHES "^[0-9a-f]+$")
    set(ref "${VERSION_LABEL}")
else()
    message(FATAL_ERROR "Invalid OpenCV version: ${VERSION_LABEL}")
endif()

get_filename_component(bin "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(work "${bin}/opencv_build_work/${VERSION_LABEL}")
set(src "${work}/src")
set(build "${work}/build")
find_package(Git REQUIRED)
function(git output)
    execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${src}" ${ARGN}
        OUTPUT_VARIABLE value OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    set(${output} "${value}" PARENT_SCOPE)
endfunction()

if(NOT EXISTS "${src}")
    file(MAKE_DIRECTORY "${src}")
    git(unused init)
elseif(NOT IS_DIRECTORY "${src}/.git")
    message(FATAL_ERROR "Not a scenario checkout: ${src}")
endif()
git(changes status --porcelain)
if(NOT changes STREQUAL "")
    message(FATAL_ERROR "OpenCV checkout has local changes: ${src}")
endif()
# An explicit tag refspec preserves annotated tags and refuses to replace a cached tag.
if(ref MATCHES "^refs/tags/")
    set(refspec "${ref}:${ref}")
else()
    set(refspec "${ref}")
endif()
git(unused fetch --depth=1 --no-tags https://github.com/opencv/opencv.git "${refspec}")
git(commit rev-parse --verify "FETCH_HEAD^{commit}")
git(unused checkout --quiet --detach "${commit}")

# Reuse a build only for the same revision. Never clear a legacy or unmarked directory.
set(marker "${build}/.hobl-opencv-commit")
if(EXISTS "${build}")
    if(IS_SYMLINK "${build}" OR NOT EXISTS "${marker}")
        message(FATAL_ERROR "Not a managed OpenCV build directory: ${build}")
    endif()
    file(READ "${marker}" previous)
    if(NOT previous STREQUAL commit)
        file(REMOVE_RECURSE "${build}")
    endif()
endif()
file(MAKE_DIRECTORY "${build}")
file(WRITE "${marker}" "${commit}")

if(CMAKE_HOST_WIN32)
    set(platform_options -G "Visual Studio 17 2022" -DBUILD_opencv_world=ON
        -DWITH_ITT=OFF -DWITH_OPENCL=OFF -DWITH_OPENCLAMDBLAS=OFF -DWITH_OPENCLAMDFFT=OFF
        -DWITH_OPENCL_D3D11_NV=OFF -DWITH_DIRECTML=OFF -DWITH_DIRECTX=OFF -DWITH_ADE=OFF -DWITH_CAROTENE=OFF)
else()
    set(platform_options -DBUILD_EXAMPLES=ON)
endif()
execute_process(COMMAND "${CMAKE_COMMAND}" --fresh -S "${src}" -B "${build}" ${platform_options}
    -DCMAKE_BUILD_TYPE=Release -DWITH_PYTHON=OFF -DBUILD_opencv_python2=OFF -DBUILD_opencv_python3=OFF
    -DBUILD_opencv_python_bindings_generator=OFF -DBUILD_opencv_python_tests=OFF
    -DOPENCV_SKIP_PYTHON_LOADER=ON -DOPENCV_PYTHON_SKIP_DETECTION=ON -DBUILD_PERF_TESTS=OFF -DBUILD_TESTS=OFF
    -DPYTHON_EXECUTABLE= -DPYTHON3_EXECUTABLE= -DPYTHON2_EXECUTABLE= COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CMAKE_COMMAND}" -E echo "HOBL_OPENCV_COMMIT=${commit}" COMMAND_ERROR_IS_FATAL ANY)
