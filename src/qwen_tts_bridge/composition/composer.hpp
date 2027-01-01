#pragma once

/// \file composer.hpp
/// \brief Model-neutral speech composition planner with runtime tag policy.

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <variant>
#include <vector>

namespace qwen_tts_bridge::composition {

using PcmBytes = std::vector<std::byte>;

/// Exactly one source is allowed for each sound tag.
struct SoundSource {
    std::vector<std::filesystem::path> files;
    std::filesystem::path directory;
};

/// Trusted, application-owned composition configuration.
struct ComposerOptions {
    /// False keeps text literal and skips all voice and WAV catalog loading.
    bool enabled = true;
    std::uint32_t default_pause_ms = 300;
    std::map<std::string, std::string> voice_tags;
    std::map<std::string, SoundSource> sound_tags;
};

struct Speech {
    std::string text;
    std::string voice_id;
    std::size_t source_offset = 0; ///< First byte of speech in the submitted text.
    std::size_t source_length = 0; ///< Enclosing UTF-8 bytes, not a byte-for-byte map.
};
struct Silence { std::uint32_t frames = 0; };
struct Clip {
    std::string tag;
    std::size_t slot = 0; // one-based slot in the immutable catalog
    std::filesystem::path file;
    std::shared_ptr<const PcmBytes> pcm;
};
using Step = std::variant<Speech, Silence, Clip>;
using Plan = std::vector<Step>;

/// Builds plans without invoking a worker. Files are read only at construction.
/// The immutable compiler is safe for concurrent calls to compile().
class SpeechComposer final {
public:
    /// Validate trusted configuration against a snapshot of ready voice IDs.
    /// Throws on invalid configuration or unreadable WAV assets.
    SpeechComposer(const ComposerOptions& options, std::set<std::string> ready_voice_ids);

    /// False permits the application to use its original streaming request.
    /// This is a routing hint. It does not validate text or voice IDs.
    [[nodiscard]]
    bool needs_parsing(const std::string& text) const noexcept;

    /// Compiles registered tags or throws std::invalid_argument on invalid markup.
    /// Reusing the seed reproduces random clip choices for the same catalog.
    /// Disabled mode returns one literal speech step, without parsing.
    [[nodiscard]]
    Plan compile(const std::string& text, const std::string& base_voice,
                 std::uint32_t effect_seed) const;

private:
    bool enabled_ = false;
    std::uint32_t default_pause_ms_ = 300;
    std::map<std::string, std::string> voice_tags_;
    std::map<std::string, std::vector<Clip>> sound_tags_;
    std::set<std::string> ready_voice_ids_;
};

enum class Kind { Speech, Silence, Clip };
using Emit = std::function<bool(const std::byte*, std::size_t)>;
using Sink = std::function<bool(Kind, std::uint64_t, const std::byte*, std::size_t)>;
using Provider = std::function<bool(const Speech&, const Emit&)>;

/// Synchronously render mono PCM16 at 24 kHz; the sink receives one absolute
/// sample clock. The provider must call Emit only synchronously, on this thread,
/// and not retain it. The sink must consume or copy borrowed bytes before returning.
/// Cancellation is optional. False stops later output; exceptions propagate.
[[nodiscard]]
bool render(const Plan& plan, const Provider& speak, const Sink& sink,
            const std::function<bool()>& cancelled = {});

/// Outcome of an application-owned composition run.
enum class RenderStatus { Completed, InvalidPlan, Rejected, Failed, Cancelled, TimedOut, SinkStopped };

struct RenderResult {
    RenderStatus status = RenderStatus::InvalidPlan;
    std::uint64_t frames = 0; ///< Number of accepted frames before the result.
    TtsError error; ///< Worker/preparation error when one is available.
};

/// Execute a plan on an already-started client, on an application-owned thread.
///
/// Do not call from a client callback. The caller owns client lifetime and
/// serializes start/stop/restart for the duration. Sinks and cancellation
/// predicates run on the calling thread. At most one child request is in
/// flight for this composition; audio is bounded and buffered per child.
/// The caller controls playback and prevents unrelated output interleaving.
/// On timeout/cancel requests cancellation of its own child, never stops the
/// client, and doesn't wait for the worker to acknowledge cancellation.
/// The plan and its PCM buffers must remain immutable for the duration.
[[nodiscard]]
RenderResult render_with_client(
    const Plan& plan, QwenTtsClient& client, const TtsRequest& defaults, const Sink& sink,
    std::chrono::steady_clock::time_point deadline,
    const std::function<bool()>& cancelled = {});

/// A local admission or an observed child terminal, not a plan-level EOS.
/// A local abort (e.g. timeout) need not observe a worker terminal.
enum class SpeechStepState { Admitted, Completed, Failed, Cancelled };

/// All references and pointers are borrowed for this callback only.
struct SpeechStepEvent {
    RequestId child_id;
    const Speech& source;
    const PreparedText& text;
    SpeechStepState state;
    const TtsCompletion* completion = nullptr; ///< Real completion, including an empty one.
    const TtsError* error = nullptr; ///< Real child error before parent ID mapping.
};

/// Maximum unread mono frames for one streaming speech step.
/// Valid range: 1 to 14,400,000 frames. A worker chunk must fit in full.
struct StreamRenderOptions {
    std::uint32_t max_queued_frames = 240000; ///< 10 seconds at 24 kHz. No prefill.
    /// Optional per-speech observer on the rendering thread, not the dispatcher.
    std::function<void(const SpeechStepEvent&)> on_step;
};

/// Stream PCM from an already-started client through a bounded per-step queue.
///
/// As with render_with_client(), run on an application-owned thread. This call
/// blocks until the plan finishes or stops. The sink runs on the calling thread
/// and may receive audio before a worker terminal event. On failure, frames
/// counts the accepted prefix, which cannot be retracted. A slow sink can cause
/// Failed with error.code == "composition_queue_full". Cancellation and the
/// deadline are cooperative. The sink must return to observe either one.
/// Keep the plan and its PCM immutable and serialize client lifecycle operations.
[[nodiscard]]
RenderResult stream_with_client(
    const Plan& plan, QwenTtsClient& client, const TtsRequest& defaults, const Sink& sink,
    std::chrono::steady_clock::time_point deadline,
    const std::function<bool()>& cancelled = {}, StreamRenderOptions options = {});

} // namespace qwen_tts_bridge::composition
