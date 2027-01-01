#include <qwen_tts_bridge/audio.hpp>

#include <deque>
#include <exception>
#include <functional>
#include <iterator>
#include <string>
#include <stdexcept>
#include <utility>

namespace qwen_tts_bridge::audio {
namespace {

void emit_chunks(TtsCallbacks& callbacks, std::vector<PcmChunk> chunks) {
    if (!callbacks.on_audio) {
        if (!callbacks.on_timing) {
            return;
        }
    }
    for (const PcmChunk& chunk : chunks) {
        if (callbacks.on_audio) {
            callbacks.on_audio(chunk);
        }
        if (callbacks.on_timing && chunk.sample_count != 0) {
            SpeechTimingChunk timing;
            timing.request_id = chunk.request_id;
            timing.first_sample = chunk.first_sample;
            timing.sample_count = chunk.sample_count;
            timing.sample_rate = chunk.format.sample_rate;
            callbacks.on_timing(timing);
        }
    }
}

struct AdapterState {
    std::mutex mutex;
    std::deque<std::function<void()>> events;
    bool dispatching = false;
    bool terminal = false;
    RequestId request_id = 0;
};

void dispatch_event(
    const std::shared_ptr<AdapterState>& state,
    std::function<void()> event) {
    {
        std::lock_guard<std::mutex> lock(state->mutex);
        state->events.push_back(std::move(event));
        if (state->dispatching) {
            return;
        }
        state->dispatching = true;
    }

    std::exception_ptr first_exception;
    for (;;) {
        std::function<void()> next;
        {
            std::lock_guard<std::mutex> lock(state->mutex);
            if (state->events.empty()) {
                state->dispatching = false;
                break;
            }
            next = std::move(state->events.front());
            state->events.pop_front();
        }
        try {
            next();
        }
        catch (...) {
            if (!first_exception) {
                first_exception = std::current_exception();
            }
        }
    }
    if (first_exception) {
        std::rethrow_exception(first_exception);
    }
}

std::string exception_message(std::exception_ptr exception) {
    try {
        if (exception) {
            std::rethrow_exception(exception);
        }
    }
    catch (const std::exception& error) {
        return error.what();
    }
    catch (...) {
        return "unknown exception";
    }
    return "unknown exception";
}

TtsError make_post_processing_error(
    const AdapterState& state,
    std::exception_ptr exception,
    RequestId fallback_request_id) {
    TtsError error;
    error.request_id = state.request_id != 0
        ? state.request_id
        : fallback_request_id;
    error.category = "client_error";
    error.code = "audio_post_processing_failed";
    error.message = "audio post-processing failed: " +
        exception_message(std::move(exception));
    return error;
}

void emit_post_processing_error(
    TtsCallbacks& callbacks,
    TtsError error) {
    if (callbacks.on_error) {
        callbacks.on_error(error);
    }
}

} // namespace

void AudioPostProcessorChain::add(
    std::unique_ptr<IAudioPostProcessor> processor) {
    if (!processor) {
        throw std::invalid_argument("audio post-processor is null");
    }
    std::lock_guard<std::mutex> lock(mutex_);
    if (started_) {
        throw std::logic_error(
            "audio post-processors cannot be added after streaming starts");
    }
    processors_.push_back(std::move(processor));
}

std::vector<PcmChunk> AudioPostProcessorChain::process(PcmChunk chunk) {
    std::lock_guard<std::mutex> lock(mutex_);
    started_ = true;
    if (finished_) {
        return {};
    }
    std::vector<PcmChunk> chunks;
    chunks.push_back(std::move(chunk));
    return process_range(processors_, 0, std::move(chunks));
}

std::vector<PcmChunk> AudioPostProcessorChain::finish(
    AudioTerminalReason reason) {
    std::lock_guard<std::mutex> lock(mutex_);
    started_ = true;
    if (finished_) {
        return {};
    }
    finished_ = true;

    std::vector<PcmChunk> output;
    for (std::size_t index = 0; index < processors_.size(); ++index) {
        std::vector<PcmChunk> chunks = processors_[index]->finish(reason);
        chunks = process_range(processors_, index + 1, std::move(chunks));
        output.insert(
            output.end(),
            std::make_move_iterator(chunks.begin()),
            std::make_move_iterator(chunks.end()));
    }
    return output;
}

void AudioPostProcessorChain::reset() {
    std::lock_guard<std::mutex> lock(mutex_);
    for (const std::unique_ptr<IAudioPostProcessor>& processor : processors_) {
        processor->reset();
    }
    started_ = false;
    finished_ = false;
}

bool AudioPostProcessorChain::empty() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return processors_.empty();
}

std::vector<PcmChunk> AudioPostProcessorChain::process_range(
    std::vector<std::unique_ptr<IAudioPostProcessor>>& processors,
    std::size_t first,
    std::vector<PcmChunk> chunks) {
    for (std::size_t index = first; index < processors.size(); ++index) {
        std::vector<PcmChunk> next;
        for (PcmChunk& chunk : chunks) {
            std::vector<PcmChunk> emitted =
                processors[index]->process(std::move(chunk));
            next.insert(
                next.end(),
                std::make_move_iterator(emitted.begin()),
                std::make_move_iterator(emitted.end()));
        }
        chunks = std::move(next);
    }
    return chunks;
}

TtsCallbacks with_audio_post_processing(
    std::shared_ptr<AudioPostProcessorChain> processors,
    TtsCallbacks downstream) {
    if (!processors) {
        throw std::invalid_argument("audio post-processor chain is null");
    }

    auto callbacks = std::make_shared<TtsCallbacks>(std::move(downstream));
    auto state = std::make_shared<AdapterState>();
    TtsCallbacks wrapped;
    wrapped.on_text_prepared = [callbacks, state](const PreparedText& prepared) {
        dispatch_event(state, [callbacks, state, prepared]() {
            if (!state->terminal && callbacks->on_text_prepared) {
                callbacks->on_text_prepared(prepared);
            }
        });
    };
    wrapped.on_audio = [processors, callbacks, state](const PcmChunk& chunk) {
        dispatch_event(state, [processors, callbacks, state, chunk]() {
            if (state->terminal) {
                return;
            }
            if (state->request_id == 0) {
                state->request_id = chunk.request_id;
            }
            std::vector<PcmChunk> output;
            try {
                output = processors->process(chunk);
            }
            catch (...) {
                const TtsError error = make_post_processing_error(
                    *state,
                    std::current_exception(),
                    chunk.request_id);
                state->terminal = true;
                emit_post_processing_error(*callbacks, error);
                return;
            }
            emit_chunks(*callbacks, std::move(output));
        });
    };
    const auto finish = [processors, callbacks, state](
                            AudioTerminalReason reason, TtsError error = {}) {
        dispatch_event(state, [processors, callbacks, state, reason, error = std::move(error)]() {
            if (state->terminal) {
                return;
            }
            state->terminal = true;
            std::vector<PcmChunk> output;
            try {
                output = processors->finish(reason);
            }
            catch (...) {
                emit_post_processing_error(*callbacks, make_post_processing_error(
                    *state, std::current_exception(), error.request_id));
                return;
            }

            // The dispatcher drains queued events before rethrowing the first
            // exception. Queue the notification before entering the tail sink.
            dispatch_event(state, [callbacks, reason, error]() {
                if (reason == AudioTerminalReason::Error) {
                    if (callbacks->on_error) callbacks->on_error(error);
                }
                else if (reason == AudioTerminalReason::Cancelled) {
                    if (callbacks->on_cancelled) callbacks->on_cancelled();
                }
                else if (callbacks->on_completed) {
                    callbacks->on_completed();
                }
            });
            emit_chunks(*callbacks, std::move(output));
        });
    };
    wrapped.on_completed = [finish]() { finish(AudioTerminalReason::Completed); };
    wrapped.on_completion_metadata = [callbacks, state](const TtsCompletion& completion) {
        dispatch_event(state, [callbacks, state, completion]() {
            if (!state->terminal && callbacks->on_completion_metadata) {
                callbacks->on_completion_metadata(completion);
            }
        });
    };
    wrapped.on_cancelled = [finish]() { finish(AudioTerminalReason::Cancelled); };
    wrapped.on_error = [finish](const TtsError& error) {
        finish(AudioTerminalReason::Error, error);
    };
    return wrapped;
}

} // namespace qwen_tts_bridge::audio
