#include <qwen_tts_bridge/composition.hpp>

#include <atomic>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <utility>

namespace qwen_tts_bridge::composition {
namespace {
struct Utterance {
    RequestId id = 0;
    TtsRequest request;
    Plan plan;
    TtsCallbacks callbacks;
    SpeechOptions options;
    std::atomic<bool> cancelled{false};

    RenderResult run(QwenTtsClient& client) {
        auto& stream = options.stream;
        if (callbacks.on_text_prepared) {
            stream.on_step = [this, observe = std::move(stream.on_step)](const SpeechStepEvent& event) {
                if (event.state == SpeechStepState::Admitted) callbacks.on_text_prepared(event.text);
                if (observe && !cancelled) observe(event);
            };
        }
        return stream_with_client(plan, client, request,
            [&](Kind kind, std::uint64_t first, const std::byte* data, std::size_t count) {
                const auto frames = static_cast<std::uint32_t>(count / 2);
                const SpeechTimingChunk timing{id, first, frames, request.output.sample_rate};
                if (kind != Kind::Speech && options.on_local_audio) {
                    options.on_local_audio(kind, timing);
                    if (cancelled) return false;
                }
                if (callbacks.on_audio) {
                    callbacks.on_audio({id, request.output, {data, data + count}, first, frames});
                }
                if (!cancelled && callbacks.on_timing) {
                    callbacks.on_timing(timing);
                }
                return true;
            }, options.deadline, [&] { return cancelled.load(); }, std::move(stream));
    }

    void finish(RenderResult result) {
        if (cancelled || result.status == RenderStatus::Cancelled) {
            if (callbacks.on_cancelled) callbacks.on_cancelled();
        } else if (result.status == RenderStatus::Completed) {
            if (callbacks.on_completed) callbacks.on_completed();
        } else if (callbacks.on_error) {
            auto& error = result.error;
            if (error.code.empty()) {
                if (result.status == RenderStatus::TimedOut) {
                    error = {id, "timeout", "composition_timeout", "composition deadline expired"};
                } else if (result.status == RenderStatus::InvalidPlan) {
                    error = {id, "request_error", "invalid_plan", "invalid plan, format or queue limit"};
                } else {
                    error = {id, "client_error", "composition_failed", "speech step failed or rejected"};
                }
            }
            error.request_id = id;
            callbacks.on_error(error);
        }
    }
};

RequestId reject(const TtsCallbacks& callbacks, const char* message) {
    if (callbacks.on_error) {
        try { callbacks.on_error({0, "request_error", "invalid_composition", message}); }
        catch (...) {} // Same synchronous rejection contract as QwenTtsClient.
    }
    return 0;
}
} // namespace

struct SpeechSession::Impl {
    explicit Impl(QwenTtsClient& client) : client(client) {}

    QwenTtsClient& client;
    std::mutex mutex;
    std::condition_variable changed;
    std::shared_ptr<const SpeechComposer> composer;
    // The front remains cancellable until its terminal decision is committed.
    std::deque<std::shared_ptr<Utterance>> queue;
    std::thread worker;
    bool closed = false;

    void dispatch() {
        for (;;) {
            std::shared_ptr<Utterance> job;
            {
                std::unique_lock<std::mutex> lock(mutex);
                changed.wait(lock, [&] { return closed || !queue.empty(); });
                if (queue.empty()) return;
                job = queue.front();
            }
            RenderResult result;
            try {
                if (!job->cancelled) result = job->run(client);
            } catch (...) {
                result.status = RenderStatus::Failed;
                result.error = {job->id, "client_error", "composition_exception",
                                "composition or application callback threw"};
            }
            {
                std::lock_guard<std::mutex> lock(mutex);
                queue.pop_front();
            }
            try { job->finish(std::move(result)); }
            catch (...) {} // One terminal attempt; keep servicing the next utterance.
        }
    }

    RequestId enqueue(std::shared_ptr<Utterance> job) {
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (closed || queue.size() >= 64) return 0;
            job->id = client.reserve_local_id(std::exchange(job->request.id, 0));
            if (!job->id) return 0;
            if (!worker.joinable()) worker = std::thread(&Impl::dispatch, this);
            queue.push_back(job);
        }
        changed.notify_one();
        return job->id;
    }
};

SpeechSession::SpeechSession(QwenTtsClient& client, const ComposerOptions& tags)
    : impl_(std::make_unique<Impl>(client)) {
    set_tags(tags);
}

SpeechSession::~SpeechSession() { stop(); }

void SpeechSession::set_tags(const ComposerOptions& tags) {
    auto voices = impl_->client.available_voice_ids();
    auto composer = std::make_shared<const SpeechComposer>(
        tags, std::set<std::string>(voices.begin(), voices.end()));
    std::lock_guard<std::mutex> lock(impl_->mutex);
    impl_->composer.swap(composer);
}

RequestId SpeechSession::synthesize_async(
    std::string text, TtsCallbacks callbacks, SpeechOptions options) {
    TtsRequest request;
    request.text = std::move(text);
    return synthesize_async(std::move(request), std::move(callbacks), std::move(options));
}

RequestId SpeechSession::synthesize_async(
    TtsRequest request, TtsCallbacks callbacks, SpeechOptions options) {
    std::shared_ptr<const SpeechComposer> composer;
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        if (impl_->closed) return 0;
        composer = impl_->composer;
    }
    if (!options.literal && composer->needs_parsing(request.text)) {
        Plan plan;
        try {
            plan = composer->compile(request.text, request.voice_id, options.effect_seed);
        } catch (const std::invalid_argument& error) {
            return reject(callbacks, error.what());
        }
        if (plan.size() != 1 || !std::holds_alternative<Speech>(plan.front())) {
            auto job = std::make_shared<Utterance>();
            job->request = std::move(request);
            job->plan = std::move(plan);
            job->callbacks = std::move(callbacks);
            job->options = std::move(options);
            return impl_->enqueue(std::move(job));
        }

        auto& step = std::get<Speech>(plan.front());
        if (!step.voice_id.empty() && (!request.speaker.empty() ||
                !request.reference_audio_path.empty() || !request.reference_text.empty() ||
                request.x_vector_only)) {
            return reject(callbacks, "voice cannot be combined with speaker/reference fields");
        }
        request.text = std::move(step.text);
        request.voice_id = std::move(step.voice_id);
    }
    return impl_->client.synthesize_async(std::move(request), std::move(callbacks));
}

bool SpeechSession::cancel(RequestId id) {
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        for (const auto& job : impl_->queue) {
            if (job->id == id) return !job->cancelled.exchange(true);
        }
    }
    return impl_->client.cancel(id);
}

void SpeechSession::stop() {
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        impl_->closed = true;
        for (const auto& job : impl_->queue) job->cancelled = true;
    }
    impl_->changed.notify_one();
    if (impl_->worker.joinable()) impl_->worker.join();
}

} // namespace qwen_tts_bridge::composition
