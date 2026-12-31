#pragma once

/// \file speech_session.hpp
/// \brief One asynchronous entry point for direct and composed utterances.

#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>

namespace qwen_tts_bridge::composition {

/// Per-utterance controls. The effect seed never changes the model seed.
struct SpeechOptions {
    bool literal = false;
    std::uint32_t effect_seed = 0;
    StreamRenderOptions stream;
    /// Absolute deadline for composite plans, including time queued.
    std::chrono::steady_clock::time_point deadline = std::chrono::steady_clock::time_point::max();
    /// Optional per-block marker for Silence and Clip, never speech. Runs on
    /// the session thread before on_audio. Copy the borrowed parent range if
    /// needed; it does not imply playback. Cancelling here suppresses the block.
    std::function<void(Kind, const SpeechTimingChunk&)> on_local_audio;
};

/// \brief Routes ordinary speech directly and runs compound plans in submission order.
///
/// Borrows a started client. Keep it alive and do not restart it until after
/// stop(). Direct requests retain the client's callbacks, IDs and lifetime.
/// Compound callbacks run on one lazy session thread; do not block or destroy
/// the session from callbacks. Serialize shared sinks across independent IDs.
class SpeechSession final {
public:
    explicit SpeechSession(QwenTtsClient& client, const ComposerOptions& tags = {});
    ~SpeechSession();
    SpeechSession(const SpeechSession&) = delete;
    SpeechSession& operator=(const SpeechSession&) = delete;

    /// Validate and load a new immutable catalog. May do file I/O. Only
    /// subsequent submissions see this change. Throws on invalid configuration.
    void set_tags(const ComposerOptions& tags);

    /// Thread-safe; never waits for a plan. Invalid markup reports on_error
    /// synchronously. A zero return means not admitted; never wait for it.
    [[nodiscard]] RequestId synthesize_async(
        TtsRequest request, TtsCallbacks callbacks, SpeechOptions options = {});
    [[nodiscard]] RequestId synthesize_async(
        std::string text, TtsCallbacks callbacks, SpeechOptions options = {});

    /// Non-blocking, callable from callbacks. Pass only IDs returned here.
    bool cancel(RequestId id);

    /// Owner thread only. Close admission, cancel compound work and join.
    /// Direct requests belong to the client; stop it afterwards to join them.
    void stop();

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace qwen_tts_bridge::composition
