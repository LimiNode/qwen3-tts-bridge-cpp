cmake_minimum_required(VERSION 3.16)

project(QwenTTSBridge
    VERSION 0.2.0
    DESCRIPTION "C++17 bridge for a persistent Qwen3-TTS worker"
    LANGUAGES CXX
)

include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

option(QWEN_TTS_BRIDGE_BUILD_EXAMPLES "Build QwenTTSBridge examples" ON)
option(QWEN_TTS_BRIDGE_BUILD_TESTS "Build QwenTTSBridge tests" ON)
option(QWEN_TTS_BRIDGE_ENABLE_TEST_HOOKS
    "Include deterministic transport test seams in the bridge library"
    OFF)
option(QWEN_TTS_BRIDGE_BUILD_QWENTTS_WORKER "Build the optional qwentts.cpp process worker" OFF)
option(QWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND
    "Build the opt-in qwentts.cpp/GGML native backend adapter" OFF)
option(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT
    "Build the released tts-front-cpp text preparation adapter" ON)
option(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION
    "Build the optional speech-animation integration adapter" OFF)
option(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK
    "Build the optional Windows WinMM playback module" ${WIN32})

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(QWEN_TTS_BRIDGE_SRC_DIR "${CMAKE_CURRENT_SOURCE_DIR}/src")
set(QWEN_TTS_BRIDGE_WORKER_DIR "${CMAKE_CURRENT_SOURCE_DIR}/worker/src")
set(QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR "${CMAKE_CURRENT_SOURCE_DIR}/external/cpp" CACHE PATH "C++ dependency directory")
set(QWEN_TTS_BRIDGE_EXTERNAL_PYTHON_DIR "${CMAKE_CURRENT_SOURCE_DIR}/external/python" CACHE PATH "Python dependency directory")
set(QWEN_TTS_BRIDGE_QWENTTS_DIR "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp" CACHE PATH "qwentts.cpp reference directory")
set(QWEN_TTS_BRIDGE_SPEECH_ANIMATION_DIR
    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/speech-animation"
    CACHE PATH "speech-animation reference directory")

set(_qwen_tts_bridge_build_shared_libs_defined FALSE)
if(DEFINED BUILD_SHARED_LIBS)
    set(_qwen_tts_bridge_build_shared_libs_defined TRUE)
    set(_qwen_tts_bridge_build_shared_libs_value "${BUILD_SHARED_LIBS}")
endif()

if(QWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND)
    # qwentts.cpp is intentionally opt-in: its GGML graph and model format are
    # a separate runtime path and must not alter the accepted Python worker
    # build. The upstream project exposes the stable C ABI from its shared
    # `qwen` target when QWEN_SHARED is enabled.
    set(QWEN_SHARED ON CACHE BOOL
        "Build qwentts.cpp shared ABI library for the bridge" FORCE)
    add_subdirectory(
        "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp"
        "${CMAKE_CURRENT_BINARY_DIR}/qwentts.cpp"
        EXCLUDE_FROM_ALL
    )
    # qwentts.cpp's standalone CMake assumes its own binary directory is also
    # CMAKE_BINARY_DIR when locating the generated version.h. As a nested
    # subdirectory that assumption no longer holds, so restore the generated
    # include path for the ABI targets we consume.
    foreach(_qwentts_target qwen qwen-core)
        if(TARGET ${_qwentts_target})
            target_include_directories(${_qwentts_target}
                PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/qwentts.cpp")
        endif()
    endforeach()
endif()

# qwentts.cpp/ggml may modify BUILD_SHARED_LIBS while being configured as a
# nested project. Restore the caller's value before configuring bridge-owned
# dependencies and targets, so an opt-in native build cannot leak its policy.
if(_qwen_tts_bridge_build_shared_libs_defined)
    set(BUILD_SHARED_LIBS "${_qwen_tts_bridge_build_shared_libs_value}")
else()
    # ggml's option(BUILD_SHARED_LIBS, ...) creates a cache entry when the
    # caller did not provide one.  Remove both scopes so that this nested
    # project's default cannot leak into the next configure of the same build
    # directory.
    unset(BUILD_SHARED_LIBS)
    unset(BUILD_SHARED_LIBS CACHE)
endif()
add_subdirectory(
    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tiny-process-library"
    "${CMAKE_CURRENT_BINARY_DIR}/tiny-process-library"
    EXCLUDE_FROM_ALL
)
set(JSON_BuildTests OFF CACHE INTERNAL "")
add_subdirectory(
    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/nlohmann-json"
    "${CMAKE_CURRENT_BINARY_DIR}/nlohmann-json"
    EXCLUDE_FROM_ALL
)

if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
    if(NOT EXISTS "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tts-front-cpp/CMakeLists.txt")
        message(FATAL_ERROR
            "Initialize external/cpp/tts-front-cpp before building the text frontend adapter")
    endif()
    set(TTS_FRONT_BUILD_TESTS OFF CACHE BOOL
        "Build tts-front-cpp tests" FORCE)
    set(TTS_FRONT_BUILD_EXAMPLES OFF CACHE BOOL
        "Build tts-front-cpp examples" FORCE)
    set(TTS_FRONT_BUILD_BENCHMARKS OFF CACHE BOOL
        "Build tts-front-cpp benchmarks" FORCE)
    add_subdirectory(
        "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tts-front-cpp"
        "${CMAKE_CURRENT_BINARY_DIR}/tts-front-cpp"
        EXCLUDE_FROM_ALL
    )
endif()

if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
    if(NOT EXISTS "${QWEN_TTS_BRIDGE_SPEECH_ANIMATION_DIR}/CMakeLists.txt")
        message(FATAL_ERROR
            "Initialize external/cpp/speech-animation before building the integration adapter")
    endif()
    set(SPEECH_ANIMATION_BUILD_TESTS OFF CACHE BOOL
        "Build speech-animation tests" FORCE)
    set(SPEECH_ANIMATION_BUILD_BENCHMARKS OFF CACHE BOOL
        "Build speech-animation benchmarks" FORCE)
    add_subdirectory(
        "${QWEN_TTS_BRIDGE_SPEECH_ANIMATION_DIR}"
        "${CMAKE_CURRENT_BINARY_DIR}/speech-animation"
        EXCLUDE_FROM_ALL
    )
endif()

if(QWEN_TTS_BRIDGE_BUILD_EXAMPLES OR QWEN_TTS_BRIDGE_BUILD_TESTS)
    find_package(Python3 COMPONENTS Interpreter QUIET)
endif()

if(WIN32)
    target_compile_definitions(tiny-process-library
        PUBLIC
            UNICODE
            _UNICODE
    )
endif()

add_library(qwen_tts_bridge
    src/qwen_tts_bridge/audio/playout_cursor.cpp
    src/qwen_tts_bridge/audio/post_processor.cpp
    src/qwen_tts_bridge/audio/save_wav_callbacks.cpp
    src/qwen_tts_bridge/audio/terminal_fade_post_processor.cpp
    src/qwen_tts_bridge/audio/wav_writer.cpp
    src/qwen_tts_bridge/client/qwen_tts_client.cpp
    src/qwen_tts_bridge/composition/composer.cpp
    src/qwen_tts_bridge/composition/render.cpp
    src/qwen_tts_bridge/composition/speech_session.cpp
    src/qwen_tts_bridge/playback/playback_receipt.cpp
    src/qwen_tts_bridge/protocol/control/control_codec.cpp
    src/qwen_tts_bridge/protocol/control/control_decode.cpp
    src/qwen_tts_bridge/protocol/control/control_encode.cpp
    src/qwen_tts_bridge/protocol/control/control_json.cpp
    src/qwen_tts_bridge/protocol/control/control_validation.cpp
    src/qwen_tts_bridge/protocol/control/error_codec.cpp
    src/qwen_tts_bridge/protocol/framing/frame_codec.cpp
    src/qwen_tts_bridge/protocol/framing/frame_parser.cpp
    src/qwen_tts_bridge/session/worker_session.cpp
    src/qwen_tts_bridge/transport/stdio/std_io_transport.cpp
)
add_library(QwenTTSBridge::qwen_tts_bridge ALIAS qwen_tts_bridge)

target_compile_features(qwen_tts_bridge PUBLIC cxx_std_17)

if(QWEN_TTS_BRIDGE_ENABLE_TEST_HOOKS)
    target_compile_definitions(qwen_tts_bridge PRIVATE QWEN_TTS_BRIDGE_ENABLE_TEST_HOOKS=1)
endif()

target_include_directories(qwen_tts_bridge
    PUBLIC
        $<BUILD_INTERFACE:${QWEN_TTS_BRIDGE_SRC_DIR}>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
)

target_link_libraries(qwen_tts_bridge
    PRIVATE
        nlohmann_json::nlohmann_json
        tiny-process-library::tiny-process-library
)

if(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
    if(NOT WIN32)
        message(FATAL_ERROR
            "QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK requires Windows")
    endif()
    add_library(qwen_tts_bridge_winmm_playback STATIC
        src/qwen_tts_bridge/playback/winmm_playback.cpp
        src/qwen_tts_bridge/playback/playback_interruption_diagnostics.cpp
    )
    add_library(QwenTTSBridge::qwen_tts_bridge_winmm_playback ALIAS
        qwen_tts_bridge_winmm_playback)
    target_compile_features(qwen_tts_bridge_winmm_playback PUBLIC cxx_std_17)
    target_include_directories(qwen_tts_bridge_winmm_playback
        PUBLIC
            $<BUILD_INTERFACE:${QWEN_TTS_BRIDGE_SRC_DIR}>
            $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
    )
    target_link_libraries(qwen_tts_bridge_winmm_playback
        PUBLIC
            QwenTTSBridge::qwen_tts_bridge
            winmm
    )
endif()

if(QWEN_TTS_BRIDGE_BUILD_QWENTTS_WORKER)
    if(NOT WIN32)
        message(FATAL_ERROR "The qwentts.cpp process worker currently supports Windows only")
    endif()
    if(NOT EXISTS "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src/qwen.h")
        message(FATAL_ERROR
            "Initialize external/cpp/qwentts.cpp before building the native worker")
    endif()

    set(QWEN_TTS_NATIVE_WORKER_SOURCES
        worker/native/qwentts/main.cpp
        worker/native/qwentts/diagnostics.cpp
        worker/native/qwentts/native_engine.cpp
        worker/native/qwentts/prepared_voice_reference.cpp
        worker/native/qwentts/qwen_dll_loader.cpp
        worker/native/qwentts/runtime_manifest.cpp
        worker/native/qwentts/stdio_server.cpp
        worker/native/qwentts/stdout_writer.cpp
        worker/native/qwentts/wav_reader.cpp
    )
    add_executable(qwen_tts_native_worker ${QWEN_TTS_NATIVE_WORKER_SOURCES})
    # Keep the Windows min/max macros out of the native worker.  The worker
    # uses std::numeric_limits<>::max(), which otherwise collides with the
    # legacy max macro from windows.h under MSVC.
    target_compile_definitions(qwen_tts_native_worker
        PRIVATE
            QWEN_STATIC
            NOMINMAX
    )
    target_include_directories(qwen_tts_native_worker
        PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}/worker/native/qwentts"
            "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src"
    )
    target_link_libraries(qwen_tts_native_worker
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
            nlohmann_json::nlohmann_json
            bcrypt
    )
    if(MINGW)
        target_link_options(qwen_tts_native_worker PRIVATE -municode)
    endif()
endif()

if(QWEN_TTS_BRIDGE_BUILD_QWENTTS_WORKER AND QWEN_TTS_BRIDGE_BUILD_TESTS)
    add_executable(native_stdout_write_contract_test
        tests/native/stdout_write_contract_test.cpp
        worker/native/qwentts/stdout_writer.cpp
    )
    target_include_directories(native_stdout_write_contract_test
        PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}/worker/native/qwentts"
    )
    target_compile_definitions(native_stdout_write_contract_test
        PRIVATE
            NOMINMAX
    )
    add_test(
        NAME native_stdout_write_contract_test
        COMMAND native_stdout_write_contract_test)
endif()

if(QWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND)
    add_library(qwen_tts_bridge_native STATIC
        src/qwen_tts_bridge/native/native_qwen_backend.cpp
    )
    add_library(QwenTTSBridge::qwen_tts_bridge_native ALIAS qwen_tts_bridge_native)
    target_compile_features(qwen_tts_bridge_native PUBLIC cxx_std_17)
    target_include_directories(qwen_tts_bridge_native
        PUBLIC
            $<BUILD_INTERFACE:${QWEN_TTS_BRIDGE_SRC_DIR}>
            $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
        PRIVATE
            "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src"
    )
    target_link_libraries(qwen_tts_bridge_native
        PUBLIC
            qwen
    )
endif()

if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
    add_library(qwen_tts_bridge_tts_front STATIC
        src/qwen_tts_bridge/text/tts_front_text_preparer.cpp
    )
    add_library(QwenTTSBridge::qwen_tts_bridge_tts_front ALIAS qwen_tts_bridge_tts_front)
    target_compile_features(qwen_tts_bridge_tts_front PUBLIC cxx_std_17)
    target_include_directories(qwen_tts_bridge_tts_front
        PUBLIC
            $<BUILD_INTERFACE:${QWEN_TTS_BRIDGE_SRC_DIR}>
            $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
    )
    target_link_libraries(qwen_tts_bridge_tts_front
        PUBLIC
            QwenTTSBridge::qwen_tts_bridge
            tts_front
    )
endif()

# Keep the preview link name available for existing CMake consumers.
# All symbols live in the regular SDK, with one copy per linked library.
add_library(qwen_tts_bridge_composition INTERFACE)
add_library(QwenTTSBridge::qwen_tts_bridge_composition ALIAS qwen_tts_bridge_composition)
target_link_libraries(qwen_tts_bridge_composition INTERFACE QwenTTSBridge::qwen_tts_bridge)

if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
    add_library(qwen_tts_bridge_speech_animation STATIC
        src/qwen_tts_bridge/integration/speech_animation/speech_animation_adapter.cpp
        src/qwen_tts_bridge/integration/speech_animation/playback_animation_runtime.cpp
    )
    add_library(QwenTTSBridge::qwen_tts_bridge_speech_animation ALIAS
        qwen_tts_bridge_speech_animation)
    target_compile_features(qwen_tts_bridge_speech_animation PUBLIC cxx_std_17)
    target_include_directories(qwen_tts_bridge_speech_animation
        PUBLIC
            $<BUILD_INTERFACE:${QWEN_TTS_BRIDGE_SRC_DIR}>
            $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
    )
    target_link_libraries(qwen_tts_bridge_speech_animation
        PUBLIC
            QwenTTSBridge::qwen_tts_bridge
            speech_animation::integration
    )
endif()

# Keep the library consumable from a normal CMake install.  The worker and
# model files are deliberately not installed here: they are runtime assets
# selected by the application or release bundle.
set(QWEN_TTS_BRIDGE_INSTALL_CMAKEDIR
    "${CMAKE_INSTALL_LIBDIR}/cmake/QwenTTSBridge")
configure_package_config_file(
    "${CMAKE_CURRENT_SOURCE_DIR}/cmake/QwenTTSBridgeConfig.cmake.in"
    "${CMAKE_CURRENT_BINARY_DIR}/QwenTTSBridgeConfig.cmake"
    INSTALL_DESTINATION "${QWEN_TTS_BRIDGE_INSTALL_CMAKEDIR}"
)
write_basic_package_version_file(
    "${CMAKE_CURRENT_BINARY_DIR}/QwenTTSBridgeConfigVersion.cmake"
    COMPATIBILITY SameMajorVersion
)

install(
    TARGETS qwen_tts_bridge
    EXPORT QwenTTSBridgeTargets
    ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}"
    LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
    RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
)
if(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
    install(
        TARGETS qwen_tts_bridge_winmm_playback
        EXPORT QwenTTSBridgeTargets
        ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
    )
endif()
if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
    install(
        TARGETS qwen_tts_bridge_tts_front tts_front
        EXPORT QwenTTSBridgeTargets
        ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
    )
    install(
        FILES "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tts-front-cpp/src/tts_front.hpp"
        DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}"
    )
endif()
# Export the small private implementation dependencies as well.  They remain
# outside the public headers, but static-library consumers need their targets
# to resolve the generated link interface from an installed package.
install(
    TARGETS tiny-process-library nlohmann_json
    EXPORT QwenTTSBridgeTargets
    ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}"
    LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
    RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
)
install(
    DIRECTORY "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/nlohmann-json/include/"
    DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}"
)
if(MSVC)
    # Match the install interface of the exported nlohmann_json target.
    install(
        FILES "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/nlohmann-json/nlohmann_json.natvis"
        DESTINATION "."
    )
endif()
install(
    DIRECTORY "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tiny-process-library/"
    DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/tiny-process-library"
    FILES_MATCHING PATTERN "*.h" PATTERN "*.hpp"
)
install(TARGETS qwen_tts_bridge_composition EXPORT QwenTTSBridgeTargets)
# Whitelist public leaves only. The core directory installs composition.hpp.
install(
    FILES
        "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/composition/composer.hpp"
        "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/composition/speech_session.hpp"
    DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge/composition"
)
# Install the core public headers, excluding optional backends and private
# implementation headers.  Umbrellas retain their existing include paths;
# optional components add their own headers below when they are supported.
install(
    DIRECTORY "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge"
    DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}"
    FILES_MATCHING
        PATTERN "*.hpp"
        PATTERN "native" EXCLUDE
        PATTERN "native.hpp" EXCLUDE
        PATTERN "text" EXCLUDE
        PATTERN "text.hpp" EXCLUDE
        PATTERN "integration" EXCLUDE
        PATTERN "playback" EXCLUDE
        PATTERN "composition" EXCLUDE
        PATTERN "control_codec_internal.hpp" EXCLUDE
)
if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
    install(
        DIRECTORY "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/text"
        DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge"
        FILES_MATCHING PATTERN "*.hpp"
    )
    install(
        FILES "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/text.hpp"
        DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge"
    )
endif()
install(
    FILES
        "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/playback/playback_cursor.hpp"
        "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/playback/playback_receipt.hpp"
    DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge/playback"
)
if(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
    install(
        FILES
            "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/playback/winmm.hpp"
            "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/playback/winmm_playback.hpp"
        DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge/playback"
    )
    install(
        DIRECTORY "${QWEN_TTS_BRIDGE_SRC_DIR}/qwen_tts_bridge/playback/winmm"
        DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/qwen_tts_bridge/playback"
        FILES_MATCHING PATTERN "*.hpp"
    )
endif()
install(
    EXPORT QwenTTSBridgeTargets
    FILE QwenTTSBridgeTargets.cmake
    NAMESPACE QwenTTSBridge::
    DESTINATION "${QWEN_TTS_BRIDGE_INSTALL_CMAKEDIR}"
)
install(
    FILES
        "${CMAKE_CURRENT_BINARY_DIR}/QwenTTSBridgeConfig.cmake"
        "${CMAKE_CURRENT_BINARY_DIR}/QwenTTSBridgeConfigVersion.cmake"
    DESTINATION "${QWEN_TTS_BRIDGE_INSTALL_CMAKEDIR}"
)

if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION AND
   (QWEN_TTS_BRIDGE_BUILD_EXAMPLES OR QWEN_TTS_BRIDGE_BUILD_TESTS))
    # Build-tree-only acceptance harness; it is intentionally not installed.
    add_executable(qwen_tts_speech_animation_probe
        examples/qwen_tts_speech_animation_probe.cpp
    )
    target_link_libraries(qwen_tts_speech_animation_probe
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge_speech_animation
            nlohmann_json::nlohmann_json
    )
endif()

if(QWEN_TTS_BRIDGE_BUILD_EXAMPLES)
    set(QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE "")
    if(Python3_Interpreter_FOUND)
        file(TO_CMAKE_PATH
            "${Python3_EXECUTABLE}"
            QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE
        )
    endif()
    file(TO_CMAKE_PATH
        "${QWEN_TTS_BRIDGE_WORKER_DIR}"
        QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR
    )

    add_executable(qwen_tts_save_wav
        examples/qwen_tts_save_wav.cpp
        examples/common/atomic_wav_output.cpp
    )

    set(_latency_benchmark_sources
        examples/latency_benchmark_options.cpp
        examples/latency_benchmark_manifest.cpp
        examples/latency_benchmark_evaluation.cpp
        examples/latency_benchmark_report.cpp
    )
    add_executable(qwen_tts_latency_benchmark
        examples/qwen_tts_latency_benchmark.cpp
        ${_latency_benchmark_sources}
    )

    add_executable(basic_synthesis examples/basic_synthesis.cpp)
    add_executable(async_cancel examples/async_cancel.cpp)
    add_executable(post_processing examples/post_processing.cpp)
    add_executable(tagged_synthesis examples/tagged_synthesis.cpp)
    target_link_libraries(tagged_synthesis PRIVATE QwenTTSBridge::qwen_tts_bridge)
    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        target_link_libraries(tagged_synthesis PRIVATE QwenTTSBridge::qwen_tts_bridge_tts_front)
        target_compile_definitions(tagged_synthesis PRIVATE QWEN_TTS_BRIDGE_HAS_TTS_FRONT=1)
        add_executable(tagged_wav examples/tagged_wav.cpp)
        target_link_libraries(tagged_wav PRIVATE QwenTTSBridge::qwen_tts_bridge_tts_front)
        if(MSVC)
            target_compile_options(tagged_wav PRIVATE /utf-8)
        endif()
        if(QWEN_TTS_BRIDGE_BUILD_TESTS)
            add_test(NAME tagged_wav_plan COMMAND tagged_wav --plan)
        endif()
    endif()

    if(WIN32)
        add_executable(qwen_tts_play
            examples/qwen_tts_play.cpp
            examples/play_options.cpp
            examples/play_interactive.cpp
            examples/play_console.cpp
            examples/play_request_state.cpp
            examples/play_lifecycle_self_test.cpp
            examples/common/pcm_capture.cpp
            examples/common/wav_capture.cpp
        )
    endif()

    target_link_libraries(qwen_tts_save_wav
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )
    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        target_link_libraries(qwen_tts_save_wav
            PRIVATE QwenTTSBridge::qwen_tts_bridge_tts_front)
        target_compile_definitions(qwen_tts_save_wav
            PRIVATE QWEN_TTS_BRIDGE_HAS_TTS_FRONT=1)
    endif()

    target_link_libraries(qwen_tts_latency_benchmark
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
            nlohmann_json::nlohmann_json
    )
    target_link_libraries(basic_synthesis PRIVATE QwenTTSBridge::qwen_tts_bridge)
    target_link_libraries(async_cancel PRIVATE QwenTTSBridge::qwen_tts_bridge)
    target_link_libraries(post_processing PRIVATE QwenTTSBridge::qwen_tts_bridge)

    if(WIN32)
        target_link_libraries(qwen_tts_play
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
        )
        if(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
            target_link_libraries(qwen_tts_play
                PRIVATE QwenTTSBridge::qwen_tts_bridge_winmm_playback)
        else()
            message(FATAL_ERROR
                "qwen_tts_play requires QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK")
        endif()
        if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
            target_link_libraries(qwen_tts_play
                PRIVATE
                    QwenTTSBridge::qwen_tts_bridge_speech_animation
            )
            target_compile_definitions(qwen_tts_play
                PRIVATE QWEN_TTS_BRIDGE_HAS_SPEECH_ANIMATION=1)
        endif()
        if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
            target_link_libraries(qwen_tts_play
                PRIVATE QwenTTSBridge::qwen_tts_bridge_tts_front)
            target_compile_definitions(qwen_tts_play
                PRIVATE QWEN_TTS_BRIDGE_HAS_TTS_FRONT=1)
        endif()
        if(MINGW)
            target_link_options(qwen_tts_play PRIVATE -municode)
        endif()
    endif()

    target_compile_definitions(qwen_tts_save_wav
        PRIVATE
            QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE}"
            QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR="${QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR}"
    )
    if(MINGW)
        target_link_options(qwen_tts_save_wav PRIVATE -municode)
    endif()

    target_compile_definitions(qwen_tts_latency_benchmark
        PRIVATE
            QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE}"
            QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR="${QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR}"
    )

    if(WIN32)
        target_compile_definitions(qwen_tts_play
            PRIVATE
                QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_EXAMPLE_PYTHON_EXECUTABLE}"
                QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR="${QWEN_TTS_BRIDGE_EXAMPLE_WORKER_DIR}"
        )
    endif()
endif()

if(QWEN_TTS_BRIDGE_BUILD_TESTS)
    enable_testing()

    add_executable(composition_test tests/composition_test.cpp)
    target_link_libraries(composition_test PRIVATE QwenTTSBridge::qwen_tts_bridge)
    add_test(NAME composition_test COMMAND composition_test)
    set_tests_properties(composition_test PROPERTIES TIMEOUT 30)

    add_executable(speech_session_test tests/speech_session_test.cpp)
    if(MSVC)
        target_compile_options(speech_session_test PRIVATE /utf-8)
    endif()
    target_link_libraries(speech_session_test PRIVATE QwenTTSBridge::qwen_tts_bridge)
    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        target_link_libraries(speech_session_test PRIVATE QwenTTSBridge::qwen_tts_bridge_tts_front)
        target_compile_definitions(speech_session_test PRIVATE QWEN_TTS_BRIDGE_HAS_TTS_FRONT=1)
    endif()
    if(QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
        target_link_libraries(speech_session_test PRIVATE QwenTTSBridge::qwen_tts_bridge_winmm_playback)
        target_compile_definitions(speech_session_test PRIVATE QWEN_TTS_BRIDGE_HAS_WINMM=1)
    endif()
    add_test(NAME speech_session_test COMMAND speech_session_test)
    set_tests_properties(speech_session_test PROPERTIES TIMEOUT 30)

    add_test(
        NAME parent_relative_include_guard
        COMMAND "${CMAKE_COMMAND}"
            "-DQWEN_TTS_BRIDGE_SOURCE_ROOT=${CMAKE_CURRENT_SOURCE_DIR}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/no_parent_relative_includes.cmake")

    add_test(
        NAME first_party_cpp_include_guard
        COMMAND "${CMAKE_COMMAND}"
            "-DQWEN_TTS_BRIDGE_SOURCE_ROOT=${CMAKE_CURRENT_SOURCE_DIR}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/no_first_party_cpp_includes.cmake")

    add_test(
        NAME owning_umbrella_in_cpp
        COMMAND "${CMAKE_COMMAND}"
            "-DQWEN_TTS_BRIDGE_SOURCE_ROOT=${CMAKE_CURRENT_SOURCE_DIR}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/owning_umbrella_in_cpp.cmake")
    add_test(
        NAME owning_umbrella_in_cpp_rejects_similar_path
        COMMAND "${CMAKE_COMMAND}"
            "-DQWEN_TTS_BRIDGE_SOURCE_ROOT=${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/owning_umbrella_bad_include"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/owning_umbrella_in_cpp.cmake")
    set_tests_properties(owning_umbrella_in_cpp_rejects_similar_path
        PROPERTIES WILL_FAIL TRUE)

    foreach(_cpp_include_fixture IN ITEMS
            first_party_cpp_include_in_cpp
            first_party_cpp_include_in_header)
        add_test(
            NAME "first_party_cpp_include_guard_${_cpp_include_fixture}"
            COMMAND "${CMAKE_COMMAND}"
                "-DQWEN_TTS_BRIDGE_SOURCE_ROOT=${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/${_cpp_include_fixture}"
                -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/no_first_party_cpp_includes.cmake")
        set_tests_properties("first_party_cpp_include_guard_${_cpp_include_fixture}"
            PROPERTIES
                WILL_FAIL TRUE)
    endforeach()

    add_executable(example_cli_parsing_test
        tests/example_cli_parsing_test.cpp
    )
    target_include_directories(example_cli_parsing_test
        PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}"
    )
    add_test(NAME example_cli_parsing_test COMMAND example_cli_parsing_test)

    if(QWEN_TTS_BRIDGE_BUILD_EXAMPLES)
        add_executable(latency_benchmark_boundaries_test
            tests/latency_benchmark_boundaries_test.cpp
            ${_latency_benchmark_sources}
        )
        target_include_directories(latency_benchmark_boundaries_test
            PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/examples")
        target_link_libraries(latency_benchmark_boundaries_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge nlohmann_json::nlohmann_json)
        add_test(NAME latency_benchmark_boundaries_test
            COMMAND latency_benchmark_boundaries_test
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/acceptance/matrix-mock.jsonl"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/acceptance/invalid-benchmark-contract.jsonl")
    endif()

    if(WIN32 AND QWEN_TTS_BRIDGE_BUILD_EXAMPLES)
        add_executable(qwen_tts_play_options_test
            tests/qwen_tts_play_options_test.cpp
            examples/play_options.cpp
            examples/play_interactive.cpp
            examples/play_console.cpp
        )
        target_include_directories(qwen_tts_play_options_test
            PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/examples")
        target_link_libraries(qwen_tts_play_options_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge_winmm_playback)
        if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
            # Keep option validation in this parser-only test consistent with
            # the user-facing player target, whose default enables tts-front.
            target_compile_definitions(qwen_tts_play_options_test
                PRIVATE QWEN_TTS_BRIDGE_HAS_TTS_FRONT=1)
        endif()
        if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
            target_compile_definitions(qwen_tts_play_options_test
                PRIVATE QWEN_TTS_BRIDGE_HAS_SPEECH_ANIMATION=1)
        endif()
        add_test(NAME qwen_tts_play_options_test COMMAND qwen_tts_play_options_test)
    endif()

    # Compile each supported public umbrella and documented compatibility entry
    # point as its own translation unit. Keep this list aligned with the public
    # header contract; it is not an include-order workaround for implementations.
    set(_qwen_tts_public_headers
        qwen_tts_bridge/audio.hpp
        qwen_tts_bridge/client.hpp
        qwen_tts_bridge/composition.hpp
        qwen_tts_bridge/data.hpp
        qwen_tts_bridge/native.hpp
        qwen_tts_bridge/playback.hpp
        qwen_tts_bridge/protocol/control.hpp
        qwen_tts_bridge/protocol/framing.hpp
        qwen_tts_bridge/session.hpp
        qwen_tts_bridge/transport.hpp
        qwen_tts_bridge/transport/stdio.hpp
        # Explicit leaf checks for neutral value types whose standalone use is
        # part of the ownership/include contract.
        qwen_tts_bridge/data/audio_types.hpp
        qwen_tts_bridge/playback/playback_cursor.hpp
        qwen_tts_bridge/playback/playback_receipt.hpp
    )
    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        list(APPEND _qwen_tts_public_headers
            qwen_tts_bridge/text.hpp
        )
    endif()
    if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
        # Check the subdomain umbrella and both existing public entry paths.
        list(APPEND _qwen_tts_public_headers
            qwen_tts_bridge/integration/speech_animation.hpp
            qwen_tts_bridge/integration/speech_animation/speech_animation_adapter.hpp
            qwen_tts_bridge/integration/speech_animation/playback_animation_runtime.hpp
        )
    endif()
    if(WIN32 AND QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
        list(APPEND _qwen_tts_public_headers
            qwen_tts_bridge/playback/winmm.hpp
            qwen_tts_bridge/playback/winmm_playback.hpp
        )
    endif()
    # Compile only supported public umbrellas and documented compatibility
    # entry points. Internal leaf headers inherit their owning umbrella's
    # dependency context and are intentionally not standalone targets.
    set(_qwen_tts_header_check_sources)
    # Keep separate checks for the documented public entry points. These make
    # the supported surface explicit and prevent internal transitive includes
    # from masking a broken public entry point.
    foreach(_header IN LISTS _qwen_tts_public_headers)
        string(REPLACE "/" "_" _header_stem "${_header}")
        set(_header_source
            "${CMAKE_CURRENT_BINARY_DIR}/header-check/entry_${_header_stem}.cpp")
        file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/header-check")
        file(WRITE "${_header_source}" "#include <${_header}>\n")
        list(APPEND _qwen_tts_header_check_sources "${_header_source}")
    endforeach()
    # Also compile all entry points together in both orders. Public umbrellas
    # must not make definitions depend on a previous include.
    foreach(_order forward reverse)
        set(_ordered_headers ${_qwen_tts_public_headers})
        if(_order STREQUAL "reverse")
            list(REVERSE _ordered_headers)
        endif()
        set(_header_source "${CMAKE_CURRENT_BINARY_DIR}/header-check/${_order}.cpp")
        file(WRITE "${_header_source}" "")
        foreach(_header IN LISTS _ordered_headers)
            file(APPEND "${_header_source}" "#include <${_header}>\n")
        endforeach()
        list(APPEND _qwen_tts_header_check_sources "${_header_source}")
    endforeach()
    add_library(public_header_contract OBJECT ${_qwen_tts_header_check_sources})
    target_include_directories(public_header_contract PRIVATE
        "${QWEN_TTS_BRIDGE_SRC_DIR}"
        "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/nlohmann-json/include"
        "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src")
    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        target_include_directories(public_header_contract PRIVATE
            "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/tts-front-cpp/src")
    endif()
    if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
        target_include_directories(public_header_contract PRIVATE
            "${QWEN_TTS_BRIDGE_SPEECH_ANIMATION_DIR}/core/include"
            "${QWEN_TTS_BRIDGE_SPEECH_ANIMATION_DIR}/integration/include")
    endif()

    if(WIN32 AND QWEN_TTS_BRIDGE_BUILD_WINMM_PLAYBACK)
        add_executable(winmm_playback_test
            tests/winmm_playback_test.cpp
        )
        target_link_libraries(winmm_playback_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge_winmm_playback)
        add_test(NAME winmm_playback_test COMMAND winmm_playback_test)

        add_executable(playback_interruption_diagnostics_test
            tests/playback_interruption_diagnostics_test.cpp
        )
        target_link_libraries(playback_interruption_diagnostics_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge_winmm_playback)
        add_test(
            NAME playback_interruption_diagnostics_test
            COMMAND playback_interruption_diagnostics_test)
    endif()

    if(WIN32)
        add_executable(pcm_capture_test
            tests/pcm_capture_test.cpp
            examples/common/pcm_capture.cpp
        )
        target_include_directories(pcm_capture_test
            PRIVATE
                "${CMAKE_CURRENT_SOURCE_DIR}"
        )
        target_link_libraries(pcm_capture_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge)
        add_test(NAME pcm_capture_test COMMAND pcm_capture_test)

        add_executable(wav_capture_test
            tests/wav_capture_test.cpp
            examples/common/wav_capture.cpp
        )
        target_include_directories(wav_capture_test
            PRIVATE
                "${CMAKE_CURRENT_SOURCE_DIR}"
        )
        target_link_libraries(wav_capture_test
            PRIVATE QwenTTSBridge::qwen_tts_bridge)
        add_test(NAME wav_capture_test COMMAND wav_capture_test)
    endif()

    add_executable(playback_receipt_probe_test
        tests/playback_receipt_probe_test.cpp
    )
    target_link_libraries(playback_receipt_probe_test
        PRIVATE QwenTTSBridge::qwen_tts_bridge)
    add_test(NAME playback_receipt_probe_test COMMAND playback_receipt_probe_test)

    if(QWEN_TTS_BRIDGE_BUILD_TTS_FRONT)
        add_executable(tts_front_bridge_adapter_test
            tests/tts_front_bridge_adapter_test.cpp
        )
        target_link_libraries(tts_front_bridge_adapter_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge_tts_front
        )
        add_test(NAME tts_front_bridge_adapter_test COMMAND tts_front_bridge_adapter_test)

        add_executable(tts_front_effective_text_corpus
            tests/tts_front_effective_text_corpus.cpp
        )
        target_link_libraries(tts_front_effective_text_corpus
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge_tts_front
        )
        add_test(NAME tts_front_effective_text_corpus COMMAND tts_front_effective_text_corpus)
    endif()

    if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
        add_executable(speech_animation_adapter_test
            tests/speech_animation_adapter_test.cpp
        )
        target_link_libraries(speech_animation_adapter_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge_speech_animation
        )
        add_test(NAME speech_animation_adapter_test COMMAND speech_animation_adapter_test)

        add_executable(playback_animation_runtime_test
            tests/playback_animation_runtime_test.cpp
        )
        target_link_libraries(playback_animation_runtime_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge_speech_animation
        )
        add_test(NAME playback_animation_runtime_test COMMAND playback_animation_runtime_test)
    endif()

    if(QWEN_TTS_BRIDGE_BUILD_QWENTTS_WORKER)
        add_test(NAME native_worker_help_test
            COMMAND ${CMAKE_COMMAND}
                "-DWORKER=$<TARGET_FILE:qwen_tts_native_worker>"
                -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/native/worker_help.cmake"
        )

        # Fault injection belongs to a separate test executable.  The
        # distributable qwen_tts_native_worker remains production-only even
        # when a Release build also enables the repository test suite.
        add_executable(qwen_tts_native_worker_instrumented
            ${QWEN_TTS_NATIVE_WORKER_SOURCES}
        )
        target_compile_definitions(qwen_tts_native_worker_instrumented
            PRIVATE
                QWEN_STATIC
                NOMINMAX
                QTB_NATIVE_WORKER_TEST_HOOKS
        )
        target_include_directories(qwen_tts_native_worker_instrumented
            PRIVATE
                "${CMAKE_CURRENT_SOURCE_DIR}/worker/native/qwentts"
                "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src"
        )
        target_link_libraries(qwen_tts_native_worker_instrumented
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
                nlohmann_json::nlohmann_json
                bcrypt
        )
        if(MINGW)
            target_link_options(qwen_tts_native_worker_instrumented PRIVATE -municode)
        endif()

        # Keep the test double out of the main configuration output directory.
        # The real qwentts runtime is also named qwen.dll; sharing the default
        # directory lets the fake library overwrite the production DLL and
        # makes native_qwen_backend_abi_test order-dependent.
        set(QWEN_TTS_FAKE_RUNTIME_DIR "${CMAKE_CURRENT_BINARY_DIR}/native-fake-runtime")
        add_library(qwen_tts_fake_qwen SHARED
            tests/native/fake_qwen_dll.cpp
        )
        target_compile_definitions(qwen_tts_fake_qwen PRIVATE QWEN_BUILD)
        target_include_directories(qwen_tts_fake_qwen
            PRIVATE
                "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src"
        )
        set_target_properties(qwen_tts_fake_qwen PROPERTIES
            OUTPUT_NAME qwen
            PREFIX ""
            RUNTIME_OUTPUT_DIRECTORY "${QWEN_TTS_FAKE_RUNTIME_DIR}"
            LIBRARY_OUTPUT_DIRECTORY "${QWEN_TTS_FAKE_RUNTIME_DIR}"
            ARCHIVE_OUTPUT_DIRECTORY "${QWEN_TTS_FAKE_RUNTIME_DIR}"
        )

        add_custom_command(TARGET qwen_tts_fake_qwen POST_BUILD
            COMMAND "${CMAKE_COMMAND}"
                -DQWEN_DLL=$<TARGET_FILE:qwen_tts_fake_qwen>
                -DOUTPUT_DIR=${QWEN_TTS_FAKE_RUNTIME_DIR}
                -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/native/write_fake_manifest.cmake"
            VERBATIM
        )

        add_executable(qwen_tts_native_worker_test
            tests/native/qwen_tts_native_worker_test.cpp
            worker/native/qwentts/prepared_voice_reference.cpp
            worker/native/qwentts/runtime_manifest.cpp
            worker/native/qwentts/wav_reader.cpp
        )
        target_include_directories(qwen_tts_native_worker_test
            PRIVATE
                "${CMAKE_CURRENT_SOURCE_DIR}/worker/native/qwentts"
                "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src"
        )
        target_link_libraries(qwen_tts_native_worker_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
                nlohmann_json::nlohmann_json
                bcrypt
        )
        target_compile_definitions(qwen_tts_native_worker_test
            PRIVATE
                NOMINMAX
                QTB_NATIVE_WORKER_TEST_HOOKS
                QWEN_TTS_NATIVE_WORKER_EXE="$<TARGET_FILE:qwen_tts_native_worker_instrumented>"
                QWEN_TTS_FAKE_RUNTIME_DIR="${QWEN_TTS_FAKE_RUNTIME_DIR}"
        )
        add_dependencies(qwen_tts_native_worker_test
            qwen_tts_native_worker_instrumented
            qwen_tts_fake_qwen
        )
        add_test(NAME qwen_tts_native_worker_test COMMAND qwen_tts_native_worker_test)
        set_tests_properties(qwen_tts_native_worker_test PROPERTIES TIMEOUT 120)

        add_executable(native_engine_callback_test
            tests/native/native_engine_callback_test.cpp
            worker/native/qwentts/diagnostics.cpp
            worker/native/qwentts/native_engine.cpp
            worker/native/qwentts/prepared_voice_reference.cpp
            worker/native/qwentts/qwen_dll_loader.cpp
            worker/native/qwentts/runtime_manifest.cpp
            worker/native/qwentts/wav_reader.cpp
        )
        target_include_directories(native_engine_callback_test
            PRIVATE
                "${CMAKE_CURRENT_SOURCE_DIR}/worker/native/qwentts"
                "${QWEN_TTS_BRIDGE_QWENTTS_DIR}/src"
        )
        target_link_libraries(native_engine_callback_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
                nlohmann_json::nlohmann_json
                bcrypt
        )
        target_compile_definitions(native_engine_callback_test
            PRIVATE
                NOMINMAX
                QTB_NATIVE_WORKER_TEST_HOOKS
                QWEN_TTS_FAKE_RUNTIME_DIR="${QWEN_TTS_FAKE_RUNTIME_DIR}"
        )
        add_dependencies(native_engine_callback_test qwen_tts_fake_qwen)
        add_test(NAME native_engine_callback_test COMMAND native_engine_callback_test)
        set_tests_properties(native_engine_callback_test PROPERTIES TIMEOUT 30)

        add_executable(native_stdout_pipe_integrity_test
            tests/native/native_stdout_pipe_integrity_test.cpp
        )
        target_link_libraries(native_stdout_pipe_integrity_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
        )
        target_compile_definitions(native_stdout_pipe_integrity_test
            PRIVATE
                NOMINMAX
                QWEN_TTS_NATIVE_WORKER_EXE="$<TARGET_FILE:qwen_tts_native_worker_instrumented>"
                QWEN_TTS_FAKE_RUNTIME_DIR="${QWEN_TTS_FAKE_RUNTIME_DIR}"
        )
        add_dependencies(native_stdout_pipe_integrity_test
            qwen_tts_native_worker_instrumented
            qwen_tts_fake_qwen
        )
        add_test(
            NAME native_stdout_pipe_integrity_test
            COMMAND native_stdout_pipe_integrity_test)
        set_tests_properties(native_stdout_pipe_integrity_test PROPERTIES TIMEOUT 30)
    endif()

    if(QWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND)
        add_executable(native_qwen_backend_abi_test
            tests/native_qwen_backend_abi_test.cpp
        )
        target_link_libraries(native_qwen_backend_abi_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge_native
        )
        # The nested qwentts project registers its sampling-contract test, but
        # that target is not part of the bridge's default build graph.  Make
        # the native ABI smoke target pull it in so a normal CTest build cannot
        # leave the registered test as NOT_RUN.
        if(TARGET test-sampling-contract)
            # qwentts.cpp uses CMAKE_SOURCE_DIR in this test's include path;
            # when embedded below the bridge that resolves to the parent
            # project, so restore the nested source directory explicitly.
            target_include_directories(test-sampling-contract
                PRIVATE
                    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src"
            )
            add_dependencies(native_qwen_backend_abi_test test-sampling-contract)
        endif()
        # The nested qwentts project registers these contract tests with CTest,
        # but they are not pulled into the default build graph.  Make the
        # bridge's native ABI test depend on them so a normal build followed by
        # CTest cannot report NOT_RUN for a registered native contract.
        if(TARGET test-sampling-graph-contract)
            target_include_directories(test-sampling-graph-contract
                PRIVATE
                    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src"
            )
            if(NOT MSVC)
                target_compile_options(test-sampling-graph-contract PRIVATE -Wno-shadow)
            endif()
            add_dependencies(native_qwen_backend_abi_test test-sampling-graph-contract)
        endif()
        if(TARGET test-eos-guard-contract)
            target_include_directories(test-eos-guard-contract
                PRIVATE
                    "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src"
            )
            add_dependencies(native_qwen_backend_abi_test test-eos-guard-contract)
        endif()
        add_test(NAME native_qwen_backend_abi_test COMMAND native_qwen_backend_abi_test)

        add_executable(native_qwen_backend_finish_test
            src/qwen_tts_bridge/native/native_qwen_backend.cpp
            tests/native_qwen_backend_finish_test.cpp
        )
        target_compile_definitions(native_qwen_backend_finish_test PRIVATE QWEN_STATIC)
        target_include_directories(native_qwen_backend_finish_test
            PRIVATE
                "${QWEN_TTS_BRIDGE_SRC_DIR}"
                "${QWEN_TTS_BRIDGE_EXTERNAL_CPP_DIR}/qwentts.cpp/src"
        )
        add_test(NAME native_qwen_backend_finish_test COMMAND native_qwen_backend_finish_test)

        # Keep the pinned qwentts.cpp step-zero EOS contract in the bridge's
        # native CI as well as in the upstream project.  The target is owned by
        # the nested qwentts project; this wrapper gives it a stable bridge
        # test name for the native ABI job.
        if(TARGET test-sampling-contract)
            add_test(
                NAME native_qwentts_sampling_contract
                COMMAND $<TARGET_FILE:test-sampling-contract>
            )
        endif()
    endif()

    add_executable(protocol_frame_test
        tests/protocol_frame_test.cpp
    )

    target_link_libraries(protocol_frame_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    add_test(NAME protocol_frame_test COMMAND protocol_frame_test)

    add_executable(control_codec_test
        tests/control_codec_test.cpp
    )

    target_link_libraries(control_codec_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    add_test(NAME control_codec_test COMMAND control_codec_test)

    add_executable(audio_post_processor_test
        tests/audio_post_processor_test.cpp
    )

    target_link_libraries(audio_post_processor_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    add_test(NAME audio_post_processor_test COMMAND audio_post_processor_test)

    add_executable(playout_cursor_test
        tests/playout_cursor_test.cpp
    )

    target_link_libraries(playout_cursor_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    add_test(NAME playout_cursor_test COMMAND playout_cursor_test)

    add_executable(qwen_tts_play_completion_policy_test
        tests/qwen_tts_play_completion_policy_test.cpp
    )

    target_include_directories(qwen_tts_play_completion_policy_test
        PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}/examples"
    )

    target_link_libraries(qwen_tts_play_completion_policy_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    add_test(
        NAME qwen_tts_play_completion_policy_test
        COMMAND qwen_tts_play_completion_policy_test
    )

    add_executable(qwen_tts_save_wav_callbacks_test
        tests/qwen_tts_save_wav_callbacks_test.cpp
    )

    target_link_libraries(qwen_tts_save_wav_callbacks_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )

    target_compile_definitions(qwen_tts_save_wav_callbacks_test
        PRIVATE
            QWEN_TTS_BRIDGE_TEST_OUTPUT_DIR="${CMAKE_CURRENT_BINARY_DIR}"
    )

    add_test(
        NAME qwen_tts_save_wav_callbacks_test
        COMMAND qwen_tts_save_wav_callbacks_test
    )

    add_executable(atomic_wav_output_test
        tests/atomic_wav_output_test.cpp
        examples/common/atomic_wav_output.cpp
    )
    target_include_directories(atomic_wav_output_test
        PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}"
    )
    target_link_libraries(atomic_wav_output_test
        PRIVATE
            QwenTTSBridge::qwen_tts_bridge
    )
    add_test(NAME atomic_wav_output_test COMMAND atomic_wav_output_test)

    if(Python3_Interpreter_FOUND)
        file(TO_CMAKE_PATH
            "${Python3_EXECUTABLE}"
            QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE
        )
        file(TO_CMAKE_PATH
            "${QWEN_TTS_BRIDGE_WORKER_DIR}"
            QWEN_TTS_BRIDGE_TEST_WORKER_DIR
        )
        add_executable(stdio_transport_test
            tests/stdio_transport_test.cpp
        )

        target_link_libraries(stdio_transport_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
        )

        target_compile_definitions(stdio_transport_test
            PRIVATE
                QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE}"
                QWEN_TTS_BRIDGE_TEST_WORKER_DIR="${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )
        if(QWEN_TTS_BRIDGE_ENABLE_TEST_HOOKS)
            target_compile_definitions(stdio_transport_test
                PRIVATE QWEN_TTS_BRIDGE_ENABLE_TEST_HOOKS=1)
        endif()

        add_test(NAME stdio_transport_test COMMAND stdio_transport_test)
        set_tests_properties(
            stdio_transport_test
            PROPERTIES
                TIMEOUT 60
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )

        add_executable(worker_session_test
            tests/worker_session_test.cpp
        )

        target_link_libraries(worker_session_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
        )

        target_compile_definitions(worker_session_test
            PRIVATE
                QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE}"
                QWEN_TTS_BRIDGE_TEST_WORKER_DIR="${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )

        add_test(NAME worker_session_test COMMAND worker_session_test)
        set_tests_properties(
            worker_session_test
            PROPERTIES
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )

        add_executable(qwen_tts_client_test
            tests/qwen_tts_client_test.cpp
        )

        target_link_libraries(qwen_tts_client_test
            PRIVATE
                QwenTTSBridge::qwen_tts_bridge
        )

        target_compile_definitions(qwen_tts_client_test
            PRIVATE
                QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE="${QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE}"
                QWEN_TTS_BRIDGE_TEST_WORKER_DIR="${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )

        add_test(NAME qwen_tts_client_test COMMAND qwen_tts_client_test)
        set_tests_properties(
            qwen_tts_client_test
            PROPERTIES
                TIMEOUT 180
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
        )

        if(TARGET qwen_tts_speech_animation_probe)
            add_test(
                NAME qwen_tts_speech_animation_probe_mock
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_speech_animation_probe.py"
                    --probe "$<TARGET_FILE:qwen_tts_speech_animation_probe>"
                    --python "${Python3_EXECUTABLE}"
                    --worker-dir "${QWEN_TTS_BRIDGE_WORKER_DIR}"
            )
            set_tests_properties(qwen_tts_speech_animation_probe_mock
                PROPERTIES TIMEOUT 60)
        endif()

        if(QWEN_TTS_BRIDGE_BUILD_EXAMPLES)
            add_test(
                NAME async_cancel_outcomes
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_async_cancel.py"
                    "$<TARGET_FILE:async_cancel>"
            )
            set_tests_properties(async_cancel_outcomes PROPERTIES
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
                TIMEOUT 60)

            if(WIN32 AND TARGET tagged_wav AND TARGET qwen_tts_fake_qwen)
                add_test(
                    NAME tagged_wav_native_fixture
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_tagged_wav.py"
                        "${CMAKE_CURRENT_SOURCE_DIR}"
                        "$<TARGET_FILE:qwen_tts_native_worker>"
                        "${QWEN_TTS_FAKE_RUNTIME_DIR}"
                        "$<TARGET_FILE:tagged_wav>"
                        "${CMAKE_CURRENT_SOURCE_DIR}/examples/run-tagged-wav.ps1"
                )
                set_tests_properties(tagged_wav_native_fixture PROPERTIES TIMEOUT 120)
            endif()

            add_test(
                NAME basic_synthesis_mock
                COMMAND basic_synthesis "${Python3_EXECUTABLE}"
                    --worker-arg -m --worker-arg qwen_tts_bridge_worker
                    --worker-arg --mock --worker-arg --mock-chunks --worker-arg 3
                    --voice-id approved_voice --text "Registered voice example."
            )
            set_tests_properties(basic_synthesis_mock PROPERTIES
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
                TIMEOUT 30)

            add_test(
                NAME qwen_tts_save_wav_mock_cleanup
                COMMAND "${CMAKE_COMMAND}" -E rm -f
                    "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_save_wav_mock.wav"
            )
            add_test(
                NAME qwen_tts_save_wav_mock_example
                COMMAND qwen_tts_save_wav
                    --mock
                    --output "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_save_wav_mock.wav"
                    --text "Example synthesis request"
                    --mock-chunks 2
                    --request-timeout-ms 10000
            )
            set_tests_properties(qwen_tts_save_wav_mock_example
                PROPERTIES
                    DEPENDS qwen_tts_save_wav_mock_cleanup
            )
            add_test(
                NAME qwen_tts_save_wav_mock_verify
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_wav.py"
                    "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_save_wav_mock.wav"
                    --sample-rate 24000
                    --channels 1
                    --bits-per-sample 16
                    --min-data-bytes 1
            )
            set_tests_properties(qwen_tts_save_wav_mock_verify
                PROPERTIES
                    DEPENDS qwen_tts_save_wav_mock_example
            )
            add_test(
                NAME qwen_tts_save_wav_generation_trace_receipts
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_generation_trace_receipts.py"
                    --save-wav "$<TARGET_FILE:qwen_tts_save_wav>"
                    --python "${Python3_EXECUTABLE}"
                    --worker
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/acceptance/generation_trace_worker.py"
            )
            set_tests_properties(qwen_tts_save_wav_generation_trace_receipts
                PROPERTIES TIMEOUT 60)
            add_test(
                NAME qwen_tts_save_wav_output_safety
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_save_wav_output_safety.py"
                    --save-wav "$<TARGET_FILE:qwen_tts_save_wav>"
            )
            set_tests_properties(qwen_tts_save_wav_output_safety
                PROPERTIES TIMEOUT 120)
            if(WIN32)
                add_test(
                    NAME qwen_tts_voice_design_wrapper_mock
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_voice_design_wrapper.py"
                        --wrapper
                        "${CMAKE_CURRENT_SOURCE_DIR}/scripts/start-voice-design-save-wav.ps1"
                        --save-wav
                        "$<TARGET_FILE:qwen_tts_save_wav>"
                        --python
                        "${Python3_EXECUTABLE}"
                        --worker-dir
                        "${QWEN_TTS_BRIDGE_WORKER_DIR}"
                        --capture-worker
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/acceptance/utf8_capture_worker.py"
                )
                set_tests_properties(qwen_tts_voice_design_wrapper_mock
                    PROPERTIES TIMEOUT 60)
            endif()
            add_test(
                NAME tagged_synthesis_mock
                COMMAND tagged_synthesis "${Python3_EXECUTABLE}"
                    --worker-arg -m --worker-arg qwen_tts_bridge_worker
                    --worker-arg --mock --worker-arg --mock-chunks --worker-arg 3
                    --text "Hello.[pause:400ms]Again."
            )
            set_tests_properties(tagged_synthesis_mock PROPERTIES
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
                PASS_REGULAR_EXPRESSION "frames=24000 speech_frames=14400 pause_frames=9600 clip_frames=0"
                TIMEOUT 30)

            add_test(
                NAME tagged_effect_seed_mock
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_tagged_effect_seed.py"
                    "$<TARGET_FILE:tagged_synthesis>"
            )
            set_tests_properties(tagged_effect_seed_mock PROPERTIES
                ENVIRONMENT "PYTHONPATH=${QWEN_TTS_BRIDGE_TEST_WORKER_DIR}"
                TIMEOUT 120)

            add_test(
                NAME qwen_tts_latency_benchmark_mock_example
                COMMAND qwen_tts_latency_benchmark
                    --mock
                    --text "Benchmark synthesis request"
                    --mock-chunks 2
                    --warmups 1
                    --requests 2
                    --request-timeout-ms 10000
            )
            add_test(
                NAME qwen_tts_latency_benchmark_manifest_mock
                COMMAND qwen_tts_latency_benchmark
                    --mock
                    --request-manifest
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/acceptance/matrix-mock.jsonl"
                    --seed 4242
                    --warmups 0
                    --requests 2
                    --cancel-every 2
                    --mock-chunk-delay 0.02
                    --request-timeout-ms 10000
                    --result-json
                    "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_latency_benchmark_manifest_mock.json"
            )
            add_test(
                NAME qwen_tts_latency_benchmark_eos_contract
                COMMAND qwen_tts_latency_benchmark --self-test-eos-contract
            )
            add_test(
                NAME qwen_tts_latency_benchmark_reference_warmup_mock
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_benchmark_reference_warmup.py"
                    --benchmark "$<TARGET_FILE:qwen_tts_latency_benchmark>"
            )
            if(WIN32)
                add_test(
                    NAME qwen_tts_play_mock_utf8_example
                    COMMAND qwen_tts_play
                        --mock
                        --no-playback
                        --text "Я твой робот, я твой работник."
                        --speaker serena
                )
                add_test(
                    NAME qwen_tts_play_mock_playback_metrics
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_playback_metrics.py"
                        --player "$<TARGET_FILE:qwen_tts_play>"
                        --output "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_play_mock_metrics.json"
                )
                add_test(
                    NAME qwen_tts_play_mock_pcm_capture
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_pcm_capture.py"
                        --player "$<TARGET_FILE:qwen_tts_play>"
                        --output "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_play_mock_capture.pcm"
                )
                add_test(
                    NAME qwen_tts_play_mock_playback_failure
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_playback_failure.py"
                        --player "$<TARGET_FILE:qwen_tts_play>"
                )
                add_test(
                    NAME qwen_tts_play_mock_wav_capture_failure
                    COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_wav_capture_failure.py"
                        --player "$<TARGET_FILE:qwen_tts_play>"
                        --output "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_play_mock_failed_capture.wav"
                )
                add_test(
                    NAME qwen_tts_playback_lifecycle_self_test
                    COMMAND qwen_tts_play --self-test-playback-lifecycle
                )
                if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
                    add_test(
                        NAME qwen_tts_play_mock_animation_receipts
                        COMMAND "${Python3_EXECUTABLE}"
                            "${CMAKE_CURRENT_SOURCE_DIR}/tests/python/verify_playback_animation_receipts.py"
                            --player "$<TARGET_FILE:qwen_tts_play>"
                            --output "${CMAKE_CURRENT_BINARY_DIR}/qwen_tts_play_mock_animation.jsonl"
                    )
                endif()
                set_tests_properties(
                    qwen_tts_play_mock_utf8_example
                    qwen_tts_play_mock_playback_metrics
                    qwen_tts_play_mock_pcm_capture
                    qwen_tts_play_mock_playback_failure
                    qwen_tts_play_mock_wav_capture_failure
                    qwen_tts_playback_lifecycle_self_test
                    PROPERTIES RESOURCE_LOCK default_audio_playback
                )
                if(QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION)
                    set_tests_properties(
                        qwen_tts_play_mock_animation_receipts
                        PROPERTIES RESOURCE_LOCK default_audio_playback
                    )
                endif()
            endif()
        endif()
    else()
        message(WARNING "Python3 interpreter not found; stdio/worker session tests will not be built")
    endif()
endif()
