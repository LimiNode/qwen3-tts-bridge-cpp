# Help exits before worker startup. It must leave the QTB stdout pipe empty
# and deliver the complete diagnostic, including the last option, on stderr.
foreach(option IN ITEMS --help -h)
    execute_process(
        COMMAND "${WORKER}" "${option}"
        RESULT_VARIABLE status
        OUTPUT_VARIABLE protocol
        ERROR_VARIABLE help
        TIMEOUT 15
    )
    if(NOT status STREQUAL "0" OR NOT protocol STREQUAL ""
       OR NOT help MATCHES "^qwen_tts_native_worker --runtime-dir"
       OR NOT help MATCHES "--warmup-voice-id ID")
        message(FATAL_ERROR "Invalid ${option} response: status=${status}, stdout=${protocol}, stderr=${help}")
    endif()
endforeach()
