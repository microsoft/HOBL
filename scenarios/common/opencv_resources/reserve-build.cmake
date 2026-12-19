# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Prefer the stable configuration path, but never reconfigure an existing tree:
# it may belong to a failed, retained or still-running attempt.
function(hobl_reserve_build base)
    file(LOCK "${WORK_ROOT}/.build-allocation.lock" GUARD FUNCTION TIMEOUT 30)
    set(slot "${base}")
    set(index 0)
    while(EXISTS "${WORK_ROOT}/b-${slot}" OR IS_SYMLINK "${WORK_ROOT}/b-${slot}")
        math(EXPR index "${index}+1")
        string(SHA256 alternate "${base}:${index}")
        string(SUBSTRING "${alternate}" 0 16 slot)
    endwhile()
    set(dir "${WORK_ROOT}/b-${slot}")
    file(MAKE_DIRECTORY "${dir}")
    string(RANDOM LENGTH 32 ALPHABET 0123456789abcdef nonce)
    string(TIMESTAMP now "%s%f" UTC)
    string(SHA256 digest "${now}:${slot}:${nonce}")
    string(SUBSTRING "${digest}" 0 32 owner)
    file(WRITE "${dir}/.hobl-opencv-owner" "${owner}")
    set(key "${slot}" PARENT_SCOPE)
    set(build_owner "${owner}" PARENT_SCOPE)
endfunction()
