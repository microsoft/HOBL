# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

add_definitions(-D__OPENCV_BUILD=1 -D__OPENCV_APPS=1)
link_libraries(${OPENCV_LINKER_LIBS})
ocv_add_application(opencv_version MODULES opencv_core SRCS "${OpenCV_SOURCE_DIR}/apps/version/opencv_version.cpp")
