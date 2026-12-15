# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

if((NOT HOBL_SCOPED_MODULES OR HAVE_opencv_imgcodecs) AND (NOT HAVE_OPENEXR OR NOT TARGET OpenEXR::OpenEXR))
    message(FATAL_ERROR "aligned_workload requires the prepared OpenEXR 3 codec")
endif()
if(NOT HOBL_SCOPED_MODULES OR HAVE_opencv_videoio)
    if(NOT TARGET ocv.3rdparty.obsensor)
        message(FATAL_ERROR "aligned_workload requires the Orbbec video backend")
    endif()
    get_target_property(camera_defs ocv.3rdparty.obsensor INTERFACE_COMPILE_DEFINITIONS)
    if(WIN32)
        set(transport HAVE_OBSENSOR_MSMF)
    else()
        set(transport HAVE_OBSENSOR_ORBBEC_SDK)
    endif()
    if(NOT "HAVE_OBSENSOR" IN_LIST camera_defs OR NOT transport IN_LIST camera_defs)
        message(FATAL_ERROR "aligned_workload requires the Orbbec transport ${transport}; found ${camera_defs}")
    endif()
endif()
if(WIN32)
    # BUILD_APPS_LIST selects directories, not individual executables in apps/version.
    # Reuse the app helper for just the portable executable.
    add_subdirectory("${CMAKE_CURRENT_LIST_DIR}/version" "${CMAKE_BINARY_DIR}/apps/hobl-version")
endif()
