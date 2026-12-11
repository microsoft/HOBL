# Only loaded in the separate Make/Ninja diagnostic tree.
function(hobl_observe_rule property arguments)
    get_property(existing GLOBAL PROPERTY "${property}")
    set(launcher "\"${HOBL_PART_PYTHON}\" \"${CMAKE_CURRENT_FUNCTION_LIST_DIR}/part_build.py\" action")
    set_property(GLOBAL PROPERTY "${property}" "${launcher} ${arguments} -- ${existing}")
endfunction()
# Let the project select its usual launchers (including any compiler cache) first.
cmake_language(DEFER CALL hobl_observe_rule RULE_LAUNCH_COMPILE "compile <TARGET_NAME> <SOURCE>")
cmake_language(DEFER CALL hobl_observe_rule RULE_LAUNCH_LINK "link <TARGET_NAME> <TARGET_TYPE>")
cmake_language(DEFER CALL hobl_observe_rule RULE_LAUNCH_CUSTOM "custom - -")
