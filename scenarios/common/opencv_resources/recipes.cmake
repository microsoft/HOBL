# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

set(options -DCMAKE_BUILD_TYPE=Release -DWITH_PYTHON=OFF -DBUILD_opencv_python2=OFF
    -DBUILD_opencv_python3=OFF -DBUILD_opencv_python_bindings_generator=OFF -DBUILD_opencv_python_tests=OFF
    -DOPENCV_SKIP_PYTHON_LOADER=ON -DOPENCV_PYTHON_SKIP_DETECTION=ON -DBUILD_PERF_TESTS=OFF -DBUILD_TESTS=OFF
    -DPYTHON_EXECUTABLE= -DPYTHON3_EXECUTABLE= -DPYTHON2_EXECUTABLE=)
if(BUILD_CONFIG STREQUAL "aligned_workload")
    # Build the selected modules into opencv_world, with the version app and available examples.
    list(APPEND options
        -DBUILD_LIST=calib,calib3d,core,dnn,features,features2d,flann,geometry,highgui,imgcodecs,imgproc,ml,objdetect,photo,ptcloud,stereo,stitching,video,videoio
        -DBUILD_SHARED_LIBS=ON -DBUILD_opencv_world=ON -DBUILD_EXAMPLES=ON -DBUILD_opencv_apps=ON
        -DBUILD_JAVA=OFF -DBUILD_OBJC=OFF -DBUILD_DOCS=OFF
        -DOPENCV_FORCE_3RDPARTY_BUILD=ON -DWITH_IPP=OFF -DWITH_ITT=OFF -DWITH_ADE=OFF -DWITH_CAROTENE=OFF
        -DWITH_KLEIDICV=OFF -DWITH_OPENCL=OFF -DCMAKE_DISABLE_FIND_PACKAGE_OpenCL=ON
        -DWITH_FFMPEG=OFF -DWITH_GSTREAMER=OFF -DWITH_AVFOUNDATION=OFF
        -DWITH_MSMF=OFF -DWITH_DSHOW=OFF -DWITH_DIRECTX=OFF -DWITH_LAPACK=OFF
        -DWITH_OPENEXR=ON -DBUILD_OPENEXR=OFF -DWITH_OBSENSOR=ON
        "-DOPENCV_CMAKE_HOOKS_DIR:PATH=${CMAKE_CURRENT_LIST_DIR}/aligned-hooks")
    if(CMAKE_HOST_WIN32)
        list(APPEND options -DBUILD_APPS_LIST:STRING= -DOBSENSOR_USE_ORBBEC_SDK=OFF)
    else()
        list(APPEND options -DBUILD_APPS_LIST=version -DOBSENSOR_USE_ORBBEC_SDK=ON)
    endif()
    if(CMAKE_HOST_WIN32 AND ARCH STREQUAL "arm64" AND BUILD_TOOL STREQUAL "ninja")
        list(APPEND options "-DCMAKE_PROJECT_opencv_world_INCLUDE:FILEPATH=${CMAKE_CURRENT_LIST_DIR}/aligned-arm64-world.cmake")
    endif()
elseif(BUILD_CONFIG STREQUAL "legacy" AND CMAKE_HOST_WIN32)
    list(APPEND options -DBUILD_opencv_world=ON -DWITH_ITT=OFF -DWITH_OPENCL=OFF -DWITH_OPENCLAMDBLAS=OFF
        -DWITH_OPENCLAMDFFT=OFF -DWITH_OPENCL_D3D11_NV=OFF -DWITH_DIRECTML=OFF -DWITH_DIRECTX=OFF
        -DWITH_ADE=OFF -DWITH_CAROTENE=OFF)
elseif(BUILD_CONFIG STREQUAL "legacy" AND CMAKE_HOST_APPLE)
    list(APPEND options -DBUILD_EXAMPLES=ON)
else()
    message(FATAL_ERROR "Unsupported OpenCV build_config: ${BUILD_CONFIG}")
endif()
