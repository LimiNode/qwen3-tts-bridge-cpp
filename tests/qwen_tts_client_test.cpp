#include <qwen_tts_bridge/client.hpp>
#include <qwen_tts_bridge/protocol/framing.hpp>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstddef>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            std::cerr << "CHECK failed: " #expr << " at " << __FILE__ << ':'  \
                      << __LINE__ << '\n';                                     \
            std::exit(EXIT_FAILURE);                                           \
        }                                                                      \
    } while (false)

namespace {

using namespace qwen_tts_bridge;

struct RequestProbe {
    std::mutex mutex;
    std::condition_variable condition;
    std::size_t audio_chunks = 0;
    std::size_t audio_bytes = 0;
    std::size_t completed_count = 0;
    std::size_t cancelled_count = 0;
    bool completed = false;
    bool cancelled = false;
    std::vector<TtsError> errors;
    std::vector<RequestId> audio_request_ids;
    std::vector<std::uint64_t> audio_first_samples;
    std::vector<std::uint32_t> audio_sample_counts;
    std::vector<SpeechTimingChunk> timing_chunks;
    std::vector<PreparedText> prepared_texts;
    std::vector<std::string> callback_events;
};

class TestBarrier final {
public:
    void arrive() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            arrived_ = true;
        }
        condition_.notify_all();
    }

    bool wait_until_arrived() {
        std::unique_lock<std::mutex> lock(mutex_);
        return condition_.wait_for(
            lock,
            std::chrono::seconds(5),
            [this]() { return arrived_; });
    }

private:
    std::mutex mutex_;
    std::condition_variable condition_;
    bool arrived_ = false;
};

std::vector<std::byte> bytes_from_string(const std::string& value) {
    std::vector<std::byte> bytes;
    bytes.reserve(value.size());
    for (const char ch : value) {
        bytes.push_back(static_cast<std::byte>(static_cast<unsigned char>(ch)));
    }
    return bytes;
}

std::vector<std::byte> frame_bytes(
    FrameType frame_type,
    RequestId request_id,
    const std::vector<std::byte>& payload) {
    const EncodeResult encoded = encode_frame(frame_type, request_id, payload);
    CHECK(encoded);
    return encoded.bytes;
}

std::vector<std::byte> control_frame_bytes(
    RequestId request_id,
    const std::string& json) {
    return frame_bytes(FrameType::ControlJson, request_id, bytes_from_string(json));
}

std::vector<std::byte> ready_frame_bytes() {
    return control_frame_bytes(
        0,
        "{\"message_type\":\"ready\","
        "\"worker_version\":\"0.2.0\","
        "\"session_id\":\"scripted-client-test\","
        "\"warmed_up\":true,"
        "\"capabilities\":{"
        "\"streaming\":true,"
        "\"cancellation\":true,"
        "\"instructions\":true,"
        "\"voice_clone\":false},"
        "\"voice_ids\":[\"ephi\",\"kraftwerk\"]"
        "}");
}

class BlockingTransport final : public ITransport {
public:
    bool block_after_hello = false;
    bool block_stop = false;
    bool throw_on_stop = false;
    SendResult send_after_hello_result = SendResult::Accepted;

    bool start(
        ReceiveHandler receive_handler,
        ErrorHandler error_handler,
        ExitHandler exit_handler) override {
        receive_handler_ = std::move(receive_handler);
        error_handler_ = std::move(error_handler);
        exit_handler_ = std::move(exit_handler);
        running_ = true;
        return true;
    }

    SendResult send(const std::byte* data, std::size_t size) override {
        if (!running_ || (data == nullptr && size != 0)) {
            return SendResult::Closed;
        }

        const int current_send = ++send_count_;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            last_send_.assign(data, data + size);
        }
        condition_.notify_all();
        if (current_send == 1) {
            receive_handler_(ready_frame_bytes());
            return SendResult::Accepted;
        }

        if (send_after_hello_result != SendResult::Accepted) {
            return send_after_hello_result;
        }

        if (block_after_hello) {
            std::unique_lock<std::mutex> lock(mutex_);
            blocked_ = true;
            condition_.notify_all();
            condition_.wait(lock, [this]() {
                return release_block_ || !running_;
            });
        }

        return running_ ? SendResult::Accepted : SendResult::Closed;
    }

    bool is_running() const override {
        return running_;
    }

    void stop() override {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            ++stop_calls_;
            running_ = false;
            release_block_ = true;
            stop_entered_ = true;
        }
        condition_.notify_all();
        if (block_stop) {
            std::unique_lock<std::mutex> lock(mutex_);
            condition_.wait(lock, [this]() {
                return release_stop_;
            });
        }
        if (throw_on_stop) {
            throw std::runtime_error("injected transport stop failure");
        }
    }

    bool wait_until_blocked() {
        std::unique_lock<std::mutex> lock(mutex_);
        return condition_.wait_for(
            lock,
            std::chrono::seconds(5),
            [this]() {
                return blocked_;
            });
    }

    void release() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            release_block_ = true;
        }
        condition_.notify_all();
    }

    bool wait_until_stop_entered() {
        std::unique_lock<std::mutex> lock(mutex_);
        return condition_.wait_for(
            lock,
            std::chrono::seconds(5),
            [this]() {
                return stop_entered_;
            });
    }

    bool wait_until_stop_calls(int expected) {
        std::unique_lock<std::mutex> lock(mutex_);
        return condition_.wait_for(
            lock,
            std::chrono::seconds(5),
            [this, expected]() {
                return stop_calls_ >= expected;
            });
    }

    int stop_calls() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return stop_calls_;
    }

    void release_stop() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            release_stop_ = true;
        }
        condition_.notify_all();
    }

    std::vector<std::byte> last_send() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return last_send_;
    }

    int send_count() const noexcept {
        return send_count_.load();
    }

    bool wait_until_send_count(int expected) {
        std::unique_lock<std::mutex> lock(mutex_);
        return condition_.wait_for(
            lock,
            std::chrono::seconds(5),
            [this, expected]() {
                return send_count_.load() >= expected;
            });
    }

    void emit(Bytes bytes) {
        receive_handler_(std::move(bytes));
    }

private:
    ReceiveHandler receive_handler_;
    ErrorHandler error_handler_;
    ExitHandler exit_handler_;
    mutable std::mutex mutex_;
    std::condition_variable condition_;
    std::atomic<int> send_count_{0};
    std::atomic<bool> running_{false};
    bool blocked_ = false;
    bool release_block_ = false;
    bool stop_entered_ = false;
    bool release_stop_ = false;
    int stop_calls_ = 0;
    std::vector<std::byte> last_send_;
};

std::vector<std::byte> started_frame_bytes(
    RequestId request_id,
    const std::string& sample_format) {
    return control_frame_bytes(
        request_id,
        "{\"message_type\":\"started\","
        "\"audio_format\":{\"sample_format\":\"" + sample_format +
        "\",\"sample_rate\":24000,\"channels\":1}}");
}

std::vector<std::byte> audio_frame_bytes(RequestId request_id) {
    return frame_bytes(
        FrameType::AudioPcm,
        request_id,
        std::vector<std::byte>{std::byte{0}, std::byte{0}});
}

StdIoTransportOptions make_worker_options(
    int mock_chunks,
    double chunk_delay_seconds = 0.0) {
    StdIoTransportOptions options;
    options.arguments = {
        QWEN_TTS_BRIDGE_TEST_PYTHON_EXECUTABLE,
        "-m",
        "qwen_tts_bridge_worker.main",
        "--mock",
        "--mock-chunks",
        std::to_string(mock_chunks),
        "--mock-chunk-delay",
        std::to_string(chunk_delay_seconds)
    };
    options.working_directory = QWEN_TTS_BRIDGE_TEST_WORKER_DIR;
    options.shutdown_timeout = std::chrono::seconds(5);
    return options;
}

QwenTtsClientOptions make_client_options() {
    QwenTtsClientOptions options;
    options.session.client_name = "qwen-tts-client-test";
    options.session.client_version = "0.2.0";
    options.session.startup_timeout = std::chrono::seconds(5);
    return options;
}

struct ThrowingCopyCallback {
    std::shared_ptr<std::atomic<bool>> throw_on_copy;

    ThrowingCopyCallback(
        std::shared_ptr<std::atomic<bool>> throw_on_copy_value)
        : throw_on_copy(std::move(throw_on_copy_value)) {}

    ThrowingCopyCallback(const ThrowingCopyCallback& other)
        : throw_on_copy(other.throw_on_copy) {
        if (throw_on_copy && throw_on_copy->load()) {
            throw std::runtime_error("callback diagnostic copy failed");
        }
    }

    ThrowingCopyCallback(ThrowingCopyCallback&&) noexcept = default;
    ThrowingCopyCallback& operator=(const ThrowingCopyCallback&) = default;
    ThrowingCopyCallback& operator=(ThrowingCopyCallback&&) noexcept = default;

    void operator()(std::exception_ptr) const {}
};

TtsCallbacks make_callbacks(RequestProbe& probe) {
    TtsCallbacks callbacks;
    callbacks.on_audio = [&probe](const PcmChunk& chunk) {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("audio");
        ++probe.audio_chunks;
        probe.audio_bytes += chunk.bytes.size();
        probe.audio_request_ids.push_back(chunk.request_id);
        probe.audio_first_samples.push_back(chunk.first_sample);
        probe.audio_sample_counts.push_back(chunk.sample_count);
        probe.condition.notify_all();
    };
    callbacks.on_timing = [&probe](const SpeechTimingChunk& timing) {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("timing");
        probe.timing_chunks.push_back(timing);
        probe.condition.notify_all();
    };
    callbacks.on_text_prepared = [&probe](const PreparedText& prepared) {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("prepared");
        probe.prepared_texts.push_back(prepared);
        probe.condition.notify_all();
    };
    callbacks.on_completed = [&probe]() {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("completed");
        ++probe.completed_count;
        probe.completed = true;
        probe.condition.notify_all();
    };
    callbacks.on_cancelled = [&probe]() {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("cancelled");
        ++probe.cancelled_count;
        probe.cancelled = true;
        probe.condition.notify_all();
    };
    callbacks.on_error = [&probe](const TtsError& error) {
        std::lock_guard<std::mutex> lock(probe.mutex);
        probe.callback_events.push_back("error");
        probe.errors.push_back(error);
        probe.condition.notify_all();
    };
    return callbacks;
}

template <class Predicate>
bool wait_for_probe(RequestProbe& probe, Predicate predicate) {
    std::unique_lock<std::mutex> lock(probe.mutex);
    return probe.condition.wait_for(
        lock,
        std::chrono::seconds(5),
        [&probe, &predicate]() {
            return predicate(probe);
        });
}

TtsRequest make_request(const std::string& text) {
    TtsRequest request;
    request.text = text;
    request.language = "English";
    request.instruction = "Speak calmly.";
    return request;
}

void test_synthesize_async_delivers_audio_and_completed() {
    QwenTtsClient client;
    CHECK(client.start(make_worker_options(2), make_client_options()));
    CHECK(client.is_running());

    RequestProbe probe;
    const RequestId request_id = client.synthesize_async(
        "Hello from QwenTtsClient.",
        make_callbacks(probe));

    CHECK(request_id != 0);
    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.empty());
        CHECK(probe.completed);
        CHECK(probe.completed_count == 1);
        CHECK(!probe.cancelled);
        CHECK(probe.cancelled_count == 0);
        CHECK(probe.audio_chunks > 0);
        CHECK(probe.audio_bytes > 0);
        CHECK(probe.audio_first_samples.size() == probe.audio_chunks);
        CHECK(probe.audio_sample_counts.size() == probe.audio_chunks);
        CHECK(probe.timing_chunks.size() == probe.audio_chunks);
        std::uint64_t expected_first_sample = 0;
        for (std::size_t index = 0; index < probe.audio_chunks; ++index) {
            CHECK(probe.audio_first_samples[index] == expected_first_sample);
            CHECK(probe.audio_sample_counts[index] > 0);
            CHECK(probe.timing_chunks[index].first_sample == expected_first_sample);
            CHECK(probe.timing_chunks[index].sample_count == probe.audio_sample_counts[index]);
            CHECK(probe.timing_chunks[index].sample_rate == 24000);
            expected_first_sample += probe.audio_sample_counts[index];
        }
        for (const RequestId audio_request_id : probe.audio_request_ids) {
            CHECK(audio_request_id == request_id);
        }
    }

    client.stop();
    CHECK(!client.is_running());
}

void test_transport_callback_failure_terminates_active_request_once() {
    auto options = make_worker_options(1000, 0.01);
    std::string diagnostics;
    std::atomic<bool> callback_failed{false};
    options.stderr_handler = [&](std::string message) {
        diagnostics += message;
        if (diagnostics.find("request_queued") != std::string::npos) {
            callback_failed = true;
            throw std::runtime_error("transport stderr callback failed");
        }
    };

    QwenTtsClient client;
    CHECK(client.start(std::move(options), make_client_options()));
    RequestProbe probe;
    CHECK(client.synthesize_async("Fail this active request.", make_callbacks(probe)) != 0);
    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return !state.errors.empty() || state.completed || state.cancelled;
    }));
    client.stop();

    CHECK(callback_failed.load());
    std::lock_guard<std::mutex> lock(probe.mutex);
    CHECK(probe.errors.size() == 1);
    CHECK(probe.completed_count == 0);
    CHECK(probe.cancelled_count == 0);
}

void test_available_voice_ids_snapshot() {
    QwenTtsClient client;
    CHECK(client.available_voice_ids().empty());
    CHECK(client.start(
        std::make_unique<BlockingTransport>(),
        make_client_options()));
    const auto voice_ids = client.available_voice_ids();
    CHECK(voice_ids.size() == 2);
    CHECK(voice_ids[0] == "ephi");
    CHECK(voice_ids[1] == "kraftwerk");
    client.stop();
    CHECK(client.available_voice_ids().empty());
    ReadyMessage ready;
    CHECK(!client.ready_message(ready));
    CHECK(client.start(std::make_unique<BlockingTransport>(), make_client_options()));
    CHECK(client.ready_message(ready));
    CHECK(ready.voice_ids == voice_ids);
    CHECK(client.available_voice_ids() == voice_ids);
    client.stop();
}

void test_multiple_async_requests_complete() {
    QwenTtsClient client;
    CHECK(client.start(make_worker_options(1), make_client_options()));

    RequestProbe first;
    RequestProbe second;

    const RequestId first_id = client.synthesize_async(
        make_request("First queued request."),
        make_callbacks(first));
    const RequestId second_id = client.synthesize_async(
        make_request("Second queued request."),
        make_callbacks(second));

    CHECK(first_id != 0);
    CHECK(second_id != 0);
    CHECK(first_id != second_id);

    CHECK(wait_for_probe(first, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));
    CHECK(wait_for_probe(second, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(first.mutex);
        CHECK(first.errors.empty());
        CHECK(first.completed);
        CHECK(first.completed_count == 1);
        CHECK(first.audio_chunks > 0);
    }
    {
        std::lock_guard<std::mutex> lock(second.mutex);
        CHECK(second.errors.empty());
        CHECK(second.completed);
        CHECK(second.completed_count == 1);
        CHECK(second.audio_chunks > 0);
    }

    client.stop();
}

void test_cancel_queued_request() {
    QwenTtsClient client;
    CHECK(client.start(make_worker_options(5, 0.05), make_client_options()));

    RequestProbe first;
    RequestProbe second;

    const RequestId first_id = client.synthesize_async(
        make_request("Long first request."),
        make_callbacks(first));
    const RequestId second_id = client.synthesize_async(
        make_request("Queued request to cancel."),
        make_callbacks(second));

    CHECK(first_id != 0);
    CHECK(second_id != 0);
    CHECK(client.cancel(second_id));

    CHECK(wait_for_probe(second, [](const RequestProbe& state) {
        return state.cancelled || !state.errors.empty();
    }));
    CHECK(wait_for_probe(first, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(second.mutex);
        CHECK(second.errors.empty());
        CHECK(second.cancelled);
        CHECK(second.cancelled_count == 1);
        CHECK(!second.completed);
        CHECK(second.completed_count == 0);
    }
    {
        std::lock_guard<std::mutex> lock(first.mutex);
        CHECK(first.errors.empty());
        CHECK(first.completed);
        CHECK(first.completed_count == 1);
    }

    client.stop();
}

void test_request_error_routes_to_callback() {
    QwenTtsClient client;
    CHECK(client.start(make_worker_options(1), make_client_options()));

    RequestProbe probe;
    TtsRequest request = make_request("Unsupported format request.");
    request.output.sample_rate = 48000;

    const RequestId request_id = client.synthesize_async(
        std::move(request),
        make_callbacks(probe));

    CHECK(request_id != 0);
    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(!probe.completed);
        CHECK(!probe.cancelled);
        CHECK(probe.errors.size() == 1);
        CHECK(probe.errors.front().request_id == request_id);
        CHECK(probe.errors.front().category == "request_error");
        CHECK(probe.errors.front().code == "unsupported_audio_format");
    }

    client.stop();
}

void test_stop_from_audio_callback_allows_restart() {
    QwenTtsClient client;
    CHECK(client.start(make_worker_options(3, 0.01), make_client_options()));

    std::mutex mutex;
    std::condition_variable condition;
    bool audio_callback_returned = false;

    TtsCallbacks callbacks;
    callbacks.on_audio = [&](const PcmChunk&) {
        client.stop();
        {
            std::lock_guard<std::mutex> lock(mutex);
            audio_callback_returned = true;
        }
        condition.notify_all();
    };

    CHECK(client.synthesize_async(
        "Stop from audio callback.",
        std::move(callbacks)) != 0);

    {
        std::unique_lock<std::mutex> lock(mutex);
        CHECK(condition.wait_for(lock, std::chrono::seconds(5), [&]() {
            return audio_callback_returned;
        }));
    }

    CHECK(!client.is_running());
    CHECK(client.start(make_worker_options(1), make_client_options()));
    client.stop();
}

void test_stop_from_completed_callback_then_destruct_outside() {
    std::mutex mutex;
    std::condition_variable condition;
    bool completed_callback_returned = false;

    {
        QwenTtsClient client;
        CHECK(client.start(make_worker_options(1), make_client_options()));

        TtsCallbacks callbacks;
        callbacks.on_completed = [&]() {
            client.stop();
            {
                std::lock_guard<std::mutex> lock(mutex);
                completed_callback_returned = true;
            }
            condition.notify_all();
        };

        CHECK(client.synthesize_async(
            "Stop from completed callback.",
            std::move(callbacks)) != 0);

        std::unique_lock<std::mutex> lock(mutex);
        CHECK(condition.wait_for(lock, std::chrono::seconds(5), [&]() {
            return completed_callback_returned;
        }));
    }
}

void test_concurrent_external_stop_has_single_join_owner() {
    auto transport = std::make_unique<BlockingTransport>();
    transport->block_stop = true;
    auto* raw_transport = transport.get();

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    std::atomic<int> completed_stops{0};
    std::mutex second_mutex;
    std::condition_variable second_condition;
    bool second_started = false;
    std::thread first([&]() {
        client.stop();
        ++completed_stops;
    });
    CHECK(raw_transport->wait_until_stop_entered());

    std::thread second([&]() {
        {
            std::lock_guard<std::mutex> lock(second_mutex);
            second_started = true;
        }
        second_condition.notify_all();
        client.stop();
        ++completed_stops;
    });
    {
        std::unique_lock<std::mutex> lock(second_mutex);
        CHECK(second_condition.wait_for(lock, std::chrono::seconds(5), [&]() {
            return second_started;
        }));
    }
    CHECK(completed_stops.load() == 0);

    raw_transport->release_stop();
    first.join();
    second.join();
    CHECK(completed_stops.load() == 2);
    CHECK(!client.is_running());

    CHECK(client.start(std::make_unique<BlockingTransport>(), make_client_options()));
    client.stop();
}

void test_throwing_transport_stop_releases_shutdown_owner() {
    auto transport = std::make_unique<BlockingTransport>();
    transport->block_stop = true;
    transport->throw_on_stop = true;
    auto* raw_transport = transport.get();

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    std::atomic<int> completed_stops{0};
    std::thread first([&]() {
        client.stop();
        ++completed_stops;
    });
    CHECK(raw_transport->wait_until_stop_entered());

    std::thread second([&]() {
        client.stop();
        ++completed_stops;
    });
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    CHECK(completed_stops.load() == 0);

    raw_transport->release_stop();
    first.join();
    second.join();
    CHECK(completed_stops.load() == 2);
    CHECK(!client.is_running());
    CHECK(!client.start(std::make_unique<BlockingTransport>(), make_client_options()));
}

void run_ordered_external_callback_stop(bool external_owns_first) {
    auto transport = std::make_unique<BlockingTransport>();
    transport->block_stop = true;
    auto* raw_transport = transport.get();

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    std::mutex callback_mutex;
    std::condition_variable callback_condition;
    bool callback_entered = false;
    bool release_callback = false;
    bool callback_returned = false;
    TestBarrier terminal_callback;
    std::atomic<int> terminal_callbacks{0};

    TtsCallbacks callbacks;
    callbacks.on_audio = [&](const PcmChunk&) {
        {
            std::unique_lock<std::mutex> lock(callback_mutex);
            callback_entered = true;
            callback_condition.notify_all();
            callback_condition.wait(lock, [&]() {
                return release_callback;
            });
        }
        client.stop();
        {
            std::lock_guard<std::mutex> lock(callback_mutex);
            callback_returned = true;
        }
        callback_condition.notify_all();
    };
    callbacks.on_completed = [&]() {
        ++terminal_callbacks;
        terminal_callback.arrive();
    };
    callbacks.on_cancelled = [&]() {
        ++terminal_callbacks;
        terminal_callback.arrive();
    };
    callbacks.on_error = [&](const TtsError&) {
        ++terminal_callbacks;
        terminal_callback.arrive();
    };

    const RequestId request_id = client.synthesize_async(
        "Deterministic concurrent callback stop.",
        std::move(callbacks));
    CHECK(request_id != 0);
    CHECK(raw_transport->wait_until_send_count(2));
    raw_transport->emit(started_frame_bytes(request_id, "s16le"));
    raw_transport->emit(audio_frame_bytes(request_id));

    {
        std::unique_lock<std::mutex> lock(callback_mutex);
        CHECK(callback_condition.wait_for(
            lock,
            std::chrono::seconds(5),
            [&]() { return callback_entered; }));
    }

    std::thread external;
    if (external_owns_first) {
        external = std::thread([&]() { client.stop(); });
        CHECK(raw_transport->wait_until_stop_calls(1));
        {
            std::lock_guard<std::mutex> lock(callback_mutex);
            release_callback = true;
        }
        callback_condition.notify_all();
        {
            std::unique_lock<std::mutex> lock(callback_mutex);
            CHECK(callback_condition.wait_for(
                lock,
                std::chrono::seconds(5),
                [&]() { return callback_returned; }));
        }
        CHECK(raw_transport->stop_calls() == 1);
        raw_transport->release_stop();
        external.join();
    }
    else {
        {
            std::lock_guard<std::mutex> lock(callback_mutex);
            release_callback = true;
        }
        callback_condition.notify_all();
        CHECK(raw_transport->wait_until_stop_calls(1));
        TestBarrier external_started;
        TestBarrier external_returned;
        external = std::thread([&]() {
            external_started.arrive();
            client.stop();
            external_returned.arrive();
        });
        CHECK(external_started.wait_until_arrived());
        CHECK(raw_transport->stop_calls() == 1);
        raw_transport->release_stop();
        CHECK(external_returned.wait_until_arrived());
        external.join();
        {
            std::unique_lock<std::mutex> lock(callback_mutex);
            CHECK(callback_condition.wait_for(
                lock,
                std::chrono::seconds(5),
                [&]() { return callback_returned; }));
        }
    }

    CHECK(terminal_callback.wait_until_arrived());
    CHECK(terminal_callbacks.load() == 1);
    CHECK(!client.is_running());
    CHECK(client.start(std::make_unique<BlockingTransport>(), make_client_options()));
    client.stop();
}

void test_external_and_callback_stop_overlap() {
    run_ordered_external_callback_stop(true);
    run_ordered_external_callback_stop(false);
}

void test_worker_failure_racing_with_stop() {
    auto transport = std::make_unique<BlockingTransport>();
    transport->send_after_hello_result = SendResult::Failed;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    std::mutex callback_mutex;
    std::condition_variable callback_condition;
    bool error_entered = false;
    bool release_error = false;
    TtsCallbacks callbacks;
    callbacks.on_error = [&](const TtsError&) {
        {
            std::unique_lock<std::mutex> lock(callback_mutex);
            error_entered = true;
            callback_condition.notify_all();
            callback_condition.wait(lock, [&]() {
                return release_error;
            });
        }
        client.stop();
    };

    CHECK(client.synthesize_async(
        make_request("Worker failure racing with stop."),
        std::move(callbacks)) != 0);
    {
        std::unique_lock<std::mutex> lock(callback_mutex);
        CHECK(callback_condition.wait_for(
            lock,
            std::chrono::seconds(5),
            [&]() { return error_entered; }));
    }

    std::thread external([&]() { client.stop(); });
    {
        std::lock_guard<std::mutex> lock(callback_mutex);
        release_error = true;
    }
    callback_condition.notify_all();
    external.join();
    CHECK(!client.is_running());
}

void test_callback_exception_is_reported_and_swallowed() {
    QwenTtsClient client;
    QwenTtsClientOptions options = make_client_options();
    std::atomic<int> exception_count{0};
    options.on_callback_exception = [&](std::exception_ptr exception) {
        CHECK(exception != nullptr);
        ++exception_count;
    };
    CHECK(client.start(make_worker_options(1), options));

    RequestProbe probe;
    TtsCallbacks callbacks = make_callbacks(probe);
    callbacks.on_audio = [](const PcmChunk&) {
        throw std::runtime_error("audio callback failed");
    };

    CHECK(client.synthesize_async(
        "Throw from audio callback.",
        std::move(callbacks)) != 0);

    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));
    CHECK(exception_count == 1);

    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.completed);
        CHECK(probe.completed_count == 1);
        CHECK(probe.errors.empty());
    }

    client.stop();
}

void test_callback_exception_diagnostic_copy_failure_is_swallowed() {
    QwenTtsClient client;
    QwenTtsClientOptions options = make_client_options();
    const auto throw_on_copy = std::make_shared<std::atomic<bool>>(false);
    options.on_callback_exception = ThrowingCopyCallback{throw_on_copy};
    throw_on_copy->store(true);

    CHECK(client.start(make_worker_options(1), std::move(options)));

    RequestProbe probe;
    TtsCallbacks callbacks = make_callbacks(probe);
    callbacks.on_audio = [](const PcmChunk&) {
        throw std::runtime_error("audio callback failed before diagnostic copy");
    };

    CHECK(client.synthesize_async(
        "Swallow a diagnostic callback copy failure.",
        std::move(callbacks)) != 0);
    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));
    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.completed);
        CHECK(probe.errors.empty());
    }
    client.stop();
}

void test_error_callback_exception_is_reported_once() {
    QwenTtsClient client;
    QwenTtsClientOptions options = make_client_options();
    std::atomic<int> exception_count{0};
    options.on_callback_exception = [&](std::exception_ptr exception) {
        CHECK(exception != nullptr);
        ++exception_count;
    };
    CHECK(client.start(make_worker_options(1), options));

    TtsRequest request = make_request("Throw from error callback.");
    request.output.sample_rate = 48000;

    RequestProbe probe;
    TtsCallbacks callbacks = make_callbacks(probe);
    callbacks.on_error = [&](const TtsError&) {
        {
            std::lock_guard<std::mutex> lock(probe.mutex);
            probe.errors.push_back(TtsError{});
            probe.condition.notify_all();
        }
        throw std::runtime_error("error callback failed");
    };

    CHECK(client.synthesize_async(
        std::move(request),
        std::move(callbacks)) != 0);

    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return !state.errors.empty();
    }));
    for (int attempt = 0; attempt < 50 && exception_count != 1; ++attempt) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    CHECK(exception_count == 1);

    client.stop();
}

void test_outbound_count_overflow_is_rejected() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;

    QwenTtsClientOptions options = make_client_options();
    options.max_outbound_commands = 1;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));

    RequestProbe first;
    RequestProbe second;
    RequestProbe third;

    CHECK(client.synthesize_async(
        make_request("Blocked request."),
        make_callbacks(first)) != 0);
    CHECK(raw_transport->wait_until_blocked());

    CHECK(client.synthesize_async(
        make_request("Queued request."),
        make_callbacks(second)) != 0);
    auto overflow = make_request("Overflow request.");
    overflow.id = std::numeric_limits<RequestId>::max();
    CHECK(client.synthesize_async(std::move(overflow), make_callbacks(third)) == 0);

    raw_transport->release();
    CHECK(raw_transport->wait_until_send_count(3));
    CHECK(client.synthesize_async(make_request("Retry."), {}) == 3);
    client.stop();
    CHECK(third.errors.empty());
}

void test_outbound_byte_overflow_is_rejected() {
    auto transport = std::make_unique<BlockingTransport>();

    QwenTtsClientOptions options = make_client_options();
    options.max_outbound_command_bytes = 128;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));

    TtsRequest request = make_request(std::string(512, 'x'));
    RequestProbe probe;
    CHECK(client.synthesize_async(
        std::move(request),
        make_callbacks(probe)) == 0);

    client.stop();
}

void test_rejected_request_does_not_consume_id() {
    for (RequestId id : {RequestId{0}, RequestId{999},
                         std::numeric_limits<RequestId>::max()}) {
        auto options = make_client_options();
        options.max_outbound_command_bytes = 1024;
        QwenTtsClient client;
        CHECK(client.start(std::make_unique<BlockingTransport>(), options));
        TtsRequest too_big = make_request(std::string(4096, 'a'));
        too_big.id = id;
        CHECK(client.synthesize_async(std::move(too_big), {}) == 0);
        CHECK(client.synthesize_async(make_request("ok"), {}) == 1);
        client.stop();
    }
}

void test_external_stop_drains_late_worker_reply() {
    RequestProbe probe;
    auto transport = std::make_unique<BlockingTransport>();
    transport->block_stop = true;
    auto* peer = transport.get();
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));
    const auto id = client.synthesize_async(make_request("ok"), make_callbacks(probe));
    CHECK(id && peer->wait_until_send_count(2));
    peer->emit(started_frame_bytes(id, "s16le"));

    std::thread owner([&] { client.stop(); });
    CHECK(peer->wait_until_stop_entered());
    // Outlast a dispatcher poll while the transport still drains its reader.
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    peer->emit(audio_frame_bytes(id));
    peer->emit(control_frame_bytes(id, R"({"message_type":"cancelled"})"));
    peer->emit(control_frame_bytes(0, R"({"message_type":"shutdown_ack"})"));
    peer->release_stop();
    owner.join();
    CHECK(probe.cancelled_count == 1 && probe.errors.empty());
    CHECK(probe.audio_chunks == 1 && probe.timing_chunks.size() == 1);
    CHECK(probe.callback_events.back() == "cancelled");
}

void test_no_chunk_callbacks_after_reentrant_stop() {
    for (bool send_started : {true, false}) {
        for (bool stop_in_text : {true, false}) {
            TestBarrier sent;
            TestBarrier stopped;
            std::string events;
            auto transport = std::make_unique<BlockingTransport>();
            auto* raw = transport.get();
            QwenTtsClient client;
            CHECK(client.start(std::move(transport), make_client_options()));
            const auto stop_here = [&]() {
                // Let the test transport finish emitting before it can be freed.
                CHECK(sent.wait_until_arrived());
                client.stop();
                stopped.arrive();
            };
            TtsCallbacks callbacks;
            callbacks.on_text_prepared = [&](const PreparedText&) {
                events += "prepared ";
                if (stop_in_text) {
                    stop_here();
                }
            };
            callbacks.on_audio = [&](const PcmChunk&) {
                events += "audio ";
                if (!stop_in_text) {
                    stop_here();
                }
            };
            callbacks.on_timing = [&](const SpeechTimingChunk&) {
                events += "timing ";
            };
            callbacks.on_error = [&](const TtsError& error) {
                events += error.code;
            };
            const auto id = client.synthesize_async(make_request("ok"), std::move(callbacks));
            CHECK(id != 0 && raw->wait_until_send_count(2));
            if (send_started) {
                raw->emit(started_frame_bytes(id, "s16le"));
            }
            raw->emit(audio_frame_bytes(id));
            sent.arrive();
            CHECK(stopped.wait_until_arrived());
            client.stop(); // Join dispatcher before observing the trace.
            CHECK(events == (stop_in_text ? "prepared client_stopped"
                                          : "prepared audio client_stopped"));
        }
    }
}

void test_dispatch_never_copies_admitted_callable() {
    TestBarrier received;
    auto fail_copy = std::make_shared<std::atomic<bool>>(false);
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw = transport.get();
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));
    TtsCallbacks callbacks;
    callbacks.on_audio = [target = ThrowingCopyCallback(fail_copy), &received,
                          count = 0](const PcmChunk&) mutable {
        target(nullptr);
        if (++count == 2) {
            received.arrive();
        }
    };
    const auto id = client.synthesize_async(make_request("ok"), std::move(callbacks));
    CHECK(id != 0 && raw->wait_until_send_count(2));
    fail_copy->store(true);
    raw->emit(started_frame_bytes(id, "s16le"));
    raw->emit(audio_frame_bytes(id));
    raw->emit(audio_frame_bytes(id));
    CHECK(received.wait_until_arrived());
    client.stop();
}

void test_invalid_request_is_rejected_before_id_assignment() {
    auto transport = std::make_unique<BlockingTransport>();

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    TtsRequest request = make_request("Invalid local request.");
    request.output.sample_rate = 0;

    RequestProbe probe;
    CHECK(client.synthesize_async(
        std::move(request),
        make_callbacks(probe)) == 0);

    client.stop();
}

void test_text_preprocessor_changes_spoken_text_only() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [](const TtsRequest& request) {
        CHECK(request.reference_text == "reference stays byte-identical");
        return std::string("processed text");
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));
    TtsRequest request = make_request("original text");
    request.reference_audio_path = "reference.wav";
    request.reference_text = "reference stays byte-identical";
    RequestProbe probe;
    CHECK(client.synthesize_async(std::move(request), make_callbacks(probe)) != 0);
    CHECK(raw_transport->wait_until_blocked());
    const auto sent = raw_transport->last_send();
    std::string wire;
    wire.reserve(sent.size());
    for (const auto byte : sent) {
        wire.push_back(static_cast<char>(std::to_integer<unsigned char>(byte)));
    }
    CHECK(wire.find("processed text") != std::string::npos);
    CHECK(wire.find("reference stays byte-identical") != std::string::npos);
    raw_transport->release();
    client.stop();
}

void test_text_preprocessor_preserves_utf8_and_reference_text() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;
    QwenTtsClientOptions options = make_client_options();
    const std::string russian_text =
        "\xD0\xA1\xD0\xB5\xD0\xB3\xD0\xBE\xD0\xB4\xD0\xBD\xD1\x8F";
    const std::string russian_reference =
        "\xD0\xAD\xD1\x82\xD0\xB0\xD0\xBB\xD0\xBE\xD0\xBD\xD0\xBD\xD0\xB0\xD1\x8F "
        "\xD1\x84\xD1\x80\xD0\xB0\xD0\xB7\xD0\xB0";
    const std::string processed_russian =
        russian_text + ", \xD0\xBF\xD1\x80\xD0\xBE\xD0\xB2\xD0\xB5\xD1\x80\xD0\xBA\xD0\xB0 UTF-8";
    options.text_preprocessor = [
        &russian_text,
        &russian_reference,
        &processed_russian](const TtsRequest& request) {
        CHECK(request.text == russian_text || request.text == "Today");
        CHECK(request.reference_text == russian_reference);
        return request.text == russian_text
            ? processed_russian
            : std::string("Today, UTF-8 check");
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));
    TtsRequest russian = make_request(russian_text);
    russian.reference_audio_path = "reference.wav";
    russian.reference_text = russian_reference;
    RequestProbe russian_probe;
    CHECK(client.synthesize_async(std::move(russian), make_callbacks(russian_probe)) != 0);
    CHECK(raw_transport->wait_until_blocked());
    const auto sent = raw_transport->last_send();
    std::string wire;
    wire.reserve(sent.size());
    for (const auto byte : sent) {
        wire.push_back(static_cast<char>(std::to_integer<unsigned char>(byte)));
    }
    CHECK(wire.find(processed_russian) != std::string::npos);
    CHECK(wire.find(russian_reference) != std::string::npos);
    raw_transport->release();
    client.stop();

    auto english_transport = std::make_unique<BlockingTransport>();
    auto* raw_english_transport = english_transport.get();
    raw_english_transport->block_after_hello = true;
    QwenTtsClientOptions english_options = make_client_options();
    english_options.text_preprocessor = [](const TtsRequest& request) {
        CHECK(request.text == "Today");
        CHECK(request.reference_text == "Reference sentence");
        return std::string("Today, UTF-8 check");
    };
    QwenTtsClient english_client;
    CHECK(english_client.start(std::move(english_transport), english_options));
    TtsRequest english = make_request("Today");
    english.reference_audio_path = "reference.wav";
    english.reference_text = "Reference sentence";
    RequestProbe english_probe;
    CHECK(english_client.synthesize_async(
        std::move(english), make_callbacks(english_probe)) != 0);
    CHECK(raw_english_transport->wait_until_blocked());
    const auto english_sent = raw_english_transport->last_send();
    std::string english_wire;
    english_wire.reserve(english_sent.size());
    for (const auto byte : english_sent) {
        english_wire.push_back(static_cast<char>(std::to_integer<unsigned char>(byte)));
    }
    CHECK(english_wire.find("Today, UTF-8 check") != std::string::npos);
    CHECK(english_wire.find("Reference sentence") != std::string::npos);
    raw_english_transport->release();
    english_client.stop();
}

void test_text_preprocessor_rejects_invalid_utf8() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [](const TtsRequest&) {
        return std::string("bad\xC3\x28", 5);
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));
    RequestProbe probe;
    CHECK(client.synthesize_async(make_request("valid"), make_callbacks(probe)) == 0);
    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.size() == 1);
        CHECK(probe.errors.front().category == "client_error");
        CHECK(probe.errors.front().code == "invalid_utf8_text");
    }
    CHECK(raw_transport->send_count() == 1);
    client.stop();
}

void test_text_preprocessor_failure_is_local() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [](const TtsRequest&) -> std::string {
        throw std::runtime_error("normalizer unavailable");
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));
    RequestProbe probe;
    CHECK(client.synthesize_async(
        make_request("must not reach worker"), make_callbacks(probe)) == 0);
    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.size() == 1);
        CHECK(probe.errors.front().code == "text_preprocessing_failed");
    }
    CHECK(raw_transport->send_count() == 1);
    client.stop();
}

void test_prepare_text_reports_effective_utf8_metrics() {
    auto transport = std::make_unique<BlockingTransport>();
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [](const TtsRequest&) {
        return std::string("ООО ВК 2042 г.");
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));

    TtsRequest request = make_request("ООО ВК 2042 г.");
    PreparedText prepared;
    TtsError error;
    CHECK(client.prepare_text(request, prepared, error));
    CHECK(error.code.empty());
    CHECK(prepared.original_text == request.text);
    CHECK(prepared.effective_text == request.text);
    CHECK(prepared.utf8_bytes == prepared.effective_text.size());
    CHECK(prepared.non_space_utf8_bytes < prepared.utf8_bytes);
    CHECK(!prepared.was_modified);

    options.text_preprocessor = [](const TtsRequest&) {
        return std::string("о о о вэ ка в две тысячи сорок втором году");
    };
    client.stop();
    CHECK(client.start(std::make_unique<BlockingTransport>(), options));
    prepared = PreparedText{};
    error = TtsError{};
    CHECK(client.prepare_text(request, prepared, error));
    CHECK(prepared.was_modified);
    CHECK(prepared.original_text == request.text);
    CHECK(prepared.effective_text != request.text);
    CHECK(prepared.non_space_utf8_bytes <= prepared.utf8_bytes);
    client.stop();
}

void test_prepared_request_bypasses_preprocessor_once() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;
    int preprocessing_calls = 0;
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [&preprocessing_calls](const TtsRequest&) {
        ++preprocessing_calls;
        return std::string("effective text");
    };
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));

    TtsRequest request = make_request("source text");
    PreparedText prepared;
    TtsError error;
    CHECK(client.prepare_text(request, prepared, error));
    CHECK(preprocessing_calls == 1);
    prepared.utf8_bytes = 1;
    prepared.non_space_utf8_bytes = 1;
    prepared.was_modified = false;

    RequestProbe probe;
    PreparedTtsRequest prepared_request;
    prepared_request.request = request;
    prepared_request.text = prepared;
    CHECK(client.synthesize_async(
        std::move(prepared_request), make_callbacks(probe)) != 0);
    CHECK(preprocessing_calls == 1);
    CHECK(raw_transport->wait_until_blocked());
    const auto sent = raw_transport->last_send();
    std::string wire;
    for (const auto byte : sent) {
        wire.push_back(static_cast<char>(std::to_integer<unsigned char>(byte)));
    }
    CHECK(wire.find("effective text") != std::string::npos);
    CHECK(wire.find("source text") == std::string::npos);
    raw_transport->release();
    client.stop();
}

void test_structured_text_preparer_runs_once_and_preserves_metadata() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;
    int preparation_calls = 0;
    int legacy_preprocessor_calls = 0;
    QwenTtsClientOptions options = make_client_options();
    options.text_preprocessor = [&](const TtsRequest&) {
        ++legacy_preprocessor_calls;
        return std::string("legacy path");
    };
    options.text_preparer = [&](const TtsRequest& request,
                                PreparedText& prepared,
                                TtsError& error) {
        ++preparation_calls;
        prepared.original_text = request.text;
        prepared.frontend_normalized_text = "frontend normalized";
        prepared.frontend_pronunciation_text = "frontend pronunciation";
        prepared.effective_text = "frontend pronunciation";
        prepared.frontend_warnings.push_back({
            "test_warning", "preserved diagnostic", 0, 0});
        prepared.frontend_has_uncertainty = true;
        error = TtsError{};
        return true;
    };

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), options));
    RequestProbe probe;
    CHECK(client.synthesize_async(
        make_request("raw source"), make_callbacks(probe)) != 0);
    CHECK(preparation_calls == 1);
    CHECK(legacy_preprocessor_calls == 0);
    CHECK(raw_transport->wait_until_blocked());

    const auto sent = raw_transport->last_send();
    std::string wire;
    for (const auto byte : sent) {
        wire.push_back(static_cast<char>(std::to_integer<unsigned char>(byte)));
    }
    CHECK(wire.find("frontend pronunciation") != std::string::npos);
    CHECK(wire.find("raw source") == std::string::npos);
    raw_transport->release();
    client.stop();
}

void test_prepared_text_context_precedes_audio() {
    QwenTtsClientOptions options = make_client_options();
    options.text_preparer = [](const TtsRequest& request,
                               PreparedText& prepared,
                               TtsError& error) {
        prepared.original_text = request.text;
        prepared.frontend_normalized_text = "normalized source";
        prepared.frontend_pronunciation_text = "pronunciation source";
        prepared.effective_text = "pronunciation source";
        prepared.frontend_stress_decisions.push_back({
            "source", 1u, true, "test dictionary"});
        error = TtsError{};
        return true;
    };

    QwenTtsClient client;
    CHECK(client.start(make_worker_options(1), options));
    RequestProbe probe;
    CHECK(client.synthesize_async(
        make_request("raw source"), make_callbacks(probe)) != 0);
    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return state.completed || !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.empty());
        CHECK(probe.completed);
        CHECK(probe.prepared_texts.size() == 1);
        CHECK(probe.prepared_texts.front().original_text == "raw source");
        CHECK(probe.prepared_texts.front().frontend_normalized_text ==
              "normalized source");
        CHECK(probe.prepared_texts.front().frontend_pronunciation_text ==
              "pronunciation source");
        CHECK(probe.prepared_texts.front().frontend_stress_decisions.size() == 1);
        CHECK(probe.audio_chunks > 0);
        CHECK(probe.callback_events.size() >= 4);
        CHECK(probe.callback_events[0] == "prepared");
        CHECK(probe.callback_events[1] == "audio");
        CHECK(probe.callback_events[2] == "timing");
        CHECK(probe.callback_events.back() == "completed");
    }
    client.stop();
}

void test_malformed_audio_fails_closed(
    const std::string& sample_format,
    const std::vector<std::byte>& payload) {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    RequestProbe probe;
    const RequestId request_id = client.synthesize_async(
        make_request("Malformed audio test."),
        make_callbacks(probe));
    CHECK(request_id != 0);

    raw_transport->emit(started_frame_bytes(request_id, sample_format));
    raw_transport->emit(frame_bytes(
        FrameType::AudioPcm,
        request_id,
        payload));

    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return !state.errors.empty();
    }));
    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.size() == 1);
        CHECK(probe.errors.front().category == "protocol_error");
        CHECK(probe.errors.front().code == "invalid_audio_timeline");
        CHECK(probe.audio_chunks == 0);
        CHECK(probe.timing_chunks.empty());
        CHECK(!probe.callback_events.empty());
        CHECK(probe.callback_events.back() == "error");
        for (const std::string& event : probe.callback_events) {
            CHECK(event != "audio");
            CHECK(event != "timing");
        }
    }
    client.stop();
}

void test_unsupported_audio_format_fails_closed() {
    test_malformed_audio_fails_closed(
        "pcm-unknown",
        std::vector<std::byte>{std::byte{0x01}});
}

void test_incomplete_audio_frame_fails_closed() {
    test_malformed_audio_fails_closed(
        "s16le",
        std::vector<std::byte>{std::byte{0x01}});
}

void test_prepared_request_rejects_source_mismatch() {
    auto transport = std::make_unique<BlockingTransport>();
    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    PreparedTtsRequest prepared_request;
    prepared_request.request = make_request("source text");
    prepared_request.text.original_text = "different source";
    prepared_request.text.effective_text = "effective text";
    RequestProbe probe;
    CHECK(client.synthesize_async(
        std::move(prepared_request), make_callbacks(probe)) == 0);
    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.size() == 1);
        CHECK(probe.errors.front().code == "prepared_text_mismatch");
    }
    client.stop();
}

void test_duplicate_explicit_request_id_is_rejected() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    RequestProbe first;
    RequestProbe second;
    TtsRequest first_request = make_request("Explicit request ID.");
    first_request.id = 42;
    TtsRequest second_request = make_request("Duplicate explicit request ID.");
    second_request.id = 42;

    CHECK(client.synthesize_async(
        std::move(first_request),
        make_callbacks(first)) == 42);
    CHECK(raw_transport->wait_until_blocked());
    CHECK(client.synthesize_async(
        std::move(second_request),
        make_callbacks(second)) == 0);

    raw_transport->release();
    client.stop();
}

void test_lower_explicit_request_id_is_rejected_after_higher_acceptance() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    RequestProbe first;
    RequestProbe lower;
    TtsRequest first_request = make_request("Higher request ID.");
    first_request.id = 100;
    TtsRequest lower_request = make_request("Unseen lower request ID.");
    lower_request.id = 42;

    CHECK(client.synthesize_async(
        std::move(first_request), make_callbacks(first)) == 100);
    CHECK(raw_transport->wait_until_blocked());
    CHECK(client.synthesize_async(
        std::move(lower_request), make_callbacks(lower)) == 0);

    raw_transport->release();
    client.stop();
}

void test_request_id_space_exhaustion_fails_closed() {
    auto transport = std::make_unique<BlockingTransport>();
    auto* raw_transport = transport.get();
    raw_transport->block_after_hello = true;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    RequestProbe maximum;
    TtsRequest maximum_request = make_request("Maximum request ID.");
    maximum_request.id = std::numeric_limits<RequestId>::max();
    CHECK(client.synthesize_async(
        std::move(maximum_request), make_callbacks(maximum)) ==
        std::numeric_limits<RequestId>::max());
    CHECK(raw_transport->wait_until_blocked());

    RequestProbe automatic;
    CHECK(client.synthesize_async(
        make_request("After request ID exhaustion."),
        make_callbacks(automatic)) == 0);

    TtsRequest lower_request = make_request("Lower after exhaustion.");
    lower_request.id = 1;
    CHECK(client.synthesize_async(
        std::move(lower_request), make_callbacks(automatic)) == 0);

    raw_transport->release();
    client.stop();
}

void test_transport_send_failure_fails_request_once() {
    auto transport = std::make_unique<BlockingTransport>();
    transport->send_after_hello_result = SendResult::Failed;

    QwenTtsClient client;
    CHECK(client.start(std::move(transport), make_client_options()));

    RequestProbe probe;
    CHECK(client.synthesize_async(
        make_request("Send failure request."),
        make_callbacks(probe)) != 0);

    CHECK(wait_for_probe(probe, [](const RequestProbe& state) {
        return !state.errors.empty();
    }));

    {
        std::lock_guard<std::mutex> lock(probe.mutex);
        CHECK(probe.errors.size() == 1);
        CHECK(!probe.completed);
        CHECK(!probe.cancelled);
    }

    client.stop();
}

} // namespace

int main() {
    test_synthesize_async_delivers_audio_and_completed();
    test_transport_callback_failure_terminates_active_request_once();
    test_available_voice_ids_snapshot();
    test_multiple_async_requests_complete();
    test_cancel_queued_request();
    test_request_error_routes_to_callback();
    test_stop_from_audio_callback_allows_restart();
    test_stop_from_completed_callback_then_destruct_outside();
    test_concurrent_external_stop_has_single_join_owner();
    test_throwing_transport_stop_releases_shutdown_owner();
    test_external_and_callback_stop_overlap();
    test_worker_failure_racing_with_stop();
    test_callback_exception_is_reported_and_swallowed();
    test_callback_exception_diagnostic_copy_failure_is_swallowed();
    test_error_callback_exception_is_reported_once();
    test_outbound_count_overflow_is_rejected();
    test_outbound_byte_overflow_is_rejected();
    test_rejected_request_does_not_consume_id();
    test_external_stop_drains_late_worker_reply();
    test_no_chunk_callbacks_after_reentrant_stop();
    test_dispatch_never_copies_admitted_callable();
    test_invalid_request_is_rejected_before_id_assignment();
    test_text_preprocessor_changes_spoken_text_only();
    test_text_preprocessor_preserves_utf8_and_reference_text();
    test_text_preprocessor_rejects_invalid_utf8();
    test_text_preprocessor_failure_is_local();
    test_prepare_text_reports_effective_utf8_metrics();
    test_prepared_request_bypasses_preprocessor_once();
    test_structured_text_preparer_runs_once_and_preserves_metadata();
    test_prepared_text_context_precedes_audio();
    test_unsupported_audio_format_fails_closed();
    test_incomplete_audio_frame_fails_closed();
    test_prepared_request_rejects_source_mismatch();
    test_duplicate_explicit_request_id_is_rejected();
    test_lower_explicit_request_id_is_rejected_after_higher_acceptance();
    test_request_id_space_exhaustion_fails_closed();
    test_transport_send_failure_fails_request_once();
    return 0;
}
