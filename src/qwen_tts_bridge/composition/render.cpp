#include <qwen_tts_bridge/composition.hpp>

#include "limits.hpp"

#include <algorithm>
#include <array>
#include <condition_variable>
#include <mutex>
#include <utility>

namespace qwen_tts_bridge::composition {
namespace {
using namespace detail;

bool valid_plan(const Plan& plan) {
    if (plan.empty() || plan.size() > kMaxSteps) return false;
    std::size_t text_bytes = 0;
    std::uint64_t inserted = 0;
    for (const auto& step : plan) {
        if (const auto* speech = std::get_if<Speech>(&step)) {
            if (speech->text.empty() || speech->text.size() > kMaxTextBytes - text_bytes ||
                speech->text.find('\0') != std::string::npos) return false;
            text_bytes += speech->text.size();
        } else if (const auto* gap = std::get_if<Silence>(&step)) {
            if (gap->frames == 0 || gap->frames > kFramesPerMs * kMaxPauseMs) return false;
            inserted += gap->frames;
        } else {
            const auto* clip = std::get_if<Clip>(&step);
            if (!clip || !clip->pcm || clip->pcm->empty() ||
                clip->pcm->size() % kBytesPerFrame ||
                clip->pcm->size() / kBytesPerFrame > kMaxInsertedFrames) return false;
            inserted += clip->pcm->size() / kBytesPerFrame;
        }
        if (inserted > kMaxInsertedFrames) return false;
    }
    return true;
}

bool compatible(const AudioFormat& format) {
    return format.sample_rate == kFramesPerMs * 1000 && format.channels == 1 &&
           format.sample_format == "s16le";
}

// Only data owned by this state crosses the async callback boundary. A worker
// may finish after timeout, so callbacks must not refer to an application sink,
// a stack-local plan or the caller's cancellation function.
struct ChildOutput {
    explicit ChildOutput(std::size_t byte_limit) : limit(byte_limit) {}
    std::mutex mutex;
    std::condition_variable changed;
    PcmBytes pcm;
    const std::size_t limit;
    bool invalid = false;
    bool terminal = false;
    RenderStatus status = RenderStatus::Failed;
    TtsError error;

    void finish(RenderStatus outcome, const TtsError* failure = nullptr) {
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (terminal) return;
            status = outcome;
            if (failure) {
                try { error = *failure; }
                catch (...) {} // Terminal delivery does not depend on diagnostic allocation.
            }
            terminal = true;
        }
        changed.notify_one();
    }

    void append(const PcmChunk& chunk) {
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (terminal || invalid) return;
            const auto size = chunk.bytes.size();
            invalid = !compatible(chunk.format) || !size || size % kBytesPerFrame ||
                chunk.first_sample != pcm.size() / kBytesPerFrame ||
                chunk.sample_count != size / kBytesPerFrame || size > limit - pcm.size();
            if (!invalid) {
                try {
                    pcm.insert(pcm.end(), chunk.bytes.begin(), chunk.bytes.end());
                } catch (...) {
                    invalid = true;
                }
            }
        }
        changed.notify_one();
    }
};

struct CancelChild {
    QwenTtsClient& client;
    ChildOutput& child;
    RequestId id;

    ~CancelChild() {
        if (id) {
            try {
                {
                    std::lock_guard<std::mutex> lock(child.mutex);
                    child.terminal = true;
                    PcmBytes{}.swap(child.pcm);
                }
                client.cancel(id);
            }
            catch (...) {} // Best effort; preserve unrelated client requests.
        }
    }
};
} // namespace

bool render(const Plan& plan, const Provider& speak, const Sink& sink,
            const std::function<bool()>& cancelled) {
    if (!valid_plan(plan) || !sink ||
        (!speak && std::any_of(plan.begin(), plan.end(), [](const Step& step) {
            return std::holds_alternative<Speech>(step);
        }))) return false;

    std::uint64_t first = 0;
    bool emitting = true;
    const std::array<std::byte, kChunkFrames * kBytesPerFrame> silence{};
    const auto stopped = [&]() { return cancelled && cancelled(); };
    const auto push = [&](Kind kind, const std::byte* data, std::size_t bytes) {
        if (!data || !bytes || bytes % kBytesPerFrame ||
            bytes / kBytesPerFrame > kMaxOutputFrames - first) emitting = false;
        while (emitting && bytes) {
            const auto part = std::min(bytes, silence.size());
            if (stopped() || !sink(kind, first, data, part)) {
                emitting = false;
                break;
            }
            first += part / kBytesPerFrame;
            bytes -= part;
            data += part;
        }
        return emitting;
    };
    for (const auto& step : plan) {
        if (stopped()) return false;
        if (const auto* speech = std::get_if<Speech>(&step)) {
            const auto before = first;
            if (!speak(*speech, [&](const std::byte* data, std::size_t bytes) {
                    return push(Kind::Speech, data, bytes);
                }) || !emitting || before == first) return false;
        } else if (const auto* gap = std::get_if<Silence>(&step)) {
            for (auto left = gap->frames; left;) {
                const auto frames = std::min(left, kChunkFrames);
                if (!push(Kind::Silence, silence.data(), frames * kBytesPerFrame)) return false;
                left -= frames;
            }
        } else {
            const auto& clip = std::get<Clip>(step);
            if (!push(Kind::Clip, clip.pcm->data(), clip.pcm->size())) return false;
        }
    }
    return !stopped();
}

RenderResult render_with_client(
    const Plan& plan, QwenTtsClient& client, const TtsRequest& defaults, const Sink& sink,
    std::chrono::steady_clock::time_point deadline,
    const std::function<bool()>& cancelled) {
    using Clock = std::chrono::steady_clock;
    if (!valid_plan(plan) || !sink || defaults.id != 0 || !compatible(defaults.output)) {
        return {RenderStatus::InvalidPlan, 0, {}};
    }

    RenderResult result{RenderStatus::Completed, 0, {}};
    const auto interrupted = [&]() {
        if (cancelled && cancelled()) result.status = RenderStatus::Cancelled;
        else if (Clock::now() >= deadline) result.status = RenderStatus::TimedOut;
        else return false;
        return true;
    };
    if (interrupted()) return result;

    const auto voices = client.available_voice_ids();
    std::vector<PreparedTtsRequest> requests;
    for (const auto& step : plan) {
        if (const auto* speech = std::get_if<Speech>(&step)) {
            if (interrupted()) return result;
            auto request = defaults;
            request.text = speech->text;
            request.voice_id = speech->voice_id;
            if (!request.voice_id.empty() &&
                (!request.speaker.empty() || !request.reference_audio_path.empty() ||
                 std::find(voices.begin(), voices.end(), request.voice_id) == voices.end())) {
                return {RenderStatus::InvalidPlan, 0, {}};
            }
            PreparedTtsRequest prepared;
            if (!client.prepare_text(request, prepared.text, result.error)) {
                result.status = RenderStatus::Rejected;
                return result;
            }
            prepared.request = std::move(request);
            requests.push_back(std::move(prepared));
        }
    }

    auto next = requests.begin();
    const bool completed = render(plan,
        [&](const Speech&, const Emit& emit) {
            const auto child = std::make_shared<ChildOutput>(
                static_cast<std::size_t>(kMaxOutputFrames - result.frames) * kBytesPerFrame);
            TtsCallbacks callbacks;
            callbacks.on_audio = [child](const PcmChunk& chunk) { child->append(chunk); };
            callbacks.on_completed = [child] { child->finish(RenderStatus::Completed); };
            callbacks.on_cancelled = [child] { child->finish(RenderStatus::Cancelled); };
            callbacks.on_error = [child](const TtsError& error) { child->finish(RenderStatus::Failed, &error); };
            CancelChild admission{
                client, *child, client.synthesize_async(std::move(*next++), std::move(callbacks))};
            if (!admission.id) {
                result.status = RenderStatus::Rejected;
                result.error = std::move(child->error);
                return false;
            }

            for (;;) {
                if (interrupted()) return false;
                std::unique_lock<std::mutex> lock(child->mutex);
                if (child->invalid) {
                    result.status = RenderStatus::Failed;
                    return false;
                }
                if (child->terminal) {
                    admission.id = 0;
                    result.status = child->status;
                    result.error = std::move(child->error);
                    lock.unlock();
                    return result.status == RenderStatus::Completed &&
                        emit(child->pcm.data(), child->pcm.size());
                }
                child->changed.wait_until(lock, std::min(deadline, Clock::now() + std::chrono::milliseconds(20)));
            }
        },
        [&](Kind kind, std::uint64_t first, const std::byte* data, std::size_t size) {
            if (!sink(kind, first, data, size)) {
                result.status = RenderStatus::SinkStopped;
                return false;
            }
            result.frames += size / kBytesPerFrame;
            return true;
        }, interrupted);
    if (!completed && result.status == RenderStatus::Completed) result.status = RenderStatus::Failed;
    return result;
}

} // namespace qwen_tts_bridge::composition
