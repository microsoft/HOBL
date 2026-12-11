# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Resolve on the Windows DUT. Only the concrete interpreter may cross RPCs or
# become a Ninja rule launcher; a pyenv-win shim is not a Windows executable.
cmake_minimum_required(VERSION 3.24)

function(hobl_parts_python output)
    find_package(Python3 3.8 QUIET COMPONENTS Interpreter)
    set(runner "${Python3_EXECUTABLE}")
    if(NOT Python3_Interpreter_FOUND OR NOT runner MATCHES "\\.[Ee][Xx][Ee]$")
        set(hints "$ENV{USERPROFILE}/.pyenv/pyenv-win/bin")
        if(DEFINED ENV{PYENV_ROOT})
            list(PREPEND hints "$ENV{PYENV_ROOT}/bin")
        endif()
        find_program(pyenv_win NAMES pyenv.bat pyenv.cmd HINTS ${hints} NO_CACHE)
        if(pyenv_win)
            execute_process(COMMAND "${pyenv_win}" which python RESULT_VARIABLE rc OUTPUT_VARIABLE selected
                OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_VARIABLE reason TIMEOUT 20)
            string(REPLACE "\\" "/" runner "${selected}")
            if(NOT rc STREQUAL "0" OR NOT IS_ABSOLUTE "${runner}" OR
               NOT runner MATCHES "\\.[Ee][Xx][Ee]$" OR NOT EXISTS "${runner}" OR IS_DIRECTORY "${runner}")
                message(FATAL_ERROR "OpenCV attribution needs Python 3.8+ in the Windows DUT account. "
                    "'${pyenv_win} which python' did not return an installed python.exe: ${selected} ${reason} (exit ${rc})")
            endif()
        elseif(NOT Python3_Interpreter_FOUND)
            message(FATAL_ERROR "OpenCV attribution needs a runnable Python 3.8+ in the Windows DUT account. "
                "Make an installed python.exe visible there, or verify 'pyenv which python' in that account.")
        endif()
    endif()
    execute_process(COMMAND "${runner}" -I -c
        "import sys\nif sys.version_info < (3, 8): sys.exit('Python 3.8+ required; found ' + sys.version)\nprint(sys.executable)"
        RESULT_VARIABLE rc OUTPUT_VARIABLE exe OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_VARIABLE reason TIMEOUT 20)
    string(REPLACE "\\" "/" exe "${exe}")
    if(NOT rc STREQUAL "0" OR NOT IS_ABSOLUTE "${exe}" OR NOT exe MATCHES "\\.[Ee][Xx][Ee]$" OR
       NOT EXISTS "${exe}" OR IS_DIRECTORY "${exe}")
        message(FATAL_ERROR "OpenCV attribution cannot run Python 3.8+ from '${runner}' in the Windows DUT account: "
            "${reason} (exit ${rc}, sys.executable='${exe}')")
    endif()
    set(${output} "${exe}" PARENT_SCOPE)
endfunction()

hobl_parts_python(Python3_EXECUTABLE)
if(CMAKE_SCRIPT_MODE_FILE STREQUAL CMAKE_CURRENT_LIST_FILE)
    if(BUILD_TOOL STREQUAL "msbuild")
        find_program(parts_msbuild MSBuild REQUIRED)
        execute_process(COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_LIST_DIR}/part_build.py" check-msbuild "${parts_msbuild}"
            COMMAND_ERROR_IS_FATAL ANY)
    endif()
    execute_process(COMMAND "${CMAKE_COMMAND}" -E echo "HOBL_OPENCV_PART_PYTHON=${Python3_EXECUTABLE}"
        COMMAND_ERROR_IS_FATAL ANY)
endif()
