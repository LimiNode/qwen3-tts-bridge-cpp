#pragma once

#include <qwen_tts_bridge/composition.hpp>
#include <qwen_tts_bridge/audio.hpp>
#include <qwen_tts_bridge/protocol/framing.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <mutex>
#include <random>
#include <stdexcept>
#include <thread>

#define CHECK(expr) do { if (!(expr)) { \
    std::cerr << "CHECK failed: " #expr << " at " << __LINE__ << '\n'; \
    std::exit(EXIT_FAILURE); \
} } while (false)

namespace {
using namespace qwen_tts_bridge;
using namespace qwen_tts_bridge::composition;
using namespace std::chrono_literals;
namespace fs = std::filesystem;

template<class F>
void rejects(F action) {
    try { action(); }
    catch (const std::invalid_argument&) { return; }
    CHECK(false);
}

struct Fixtures {
    fs::path directory = fs::current_path() /
        fs::u8path(u8"composition \u0442\u0435\u0441\u0442 " + std::to_string(std::random_device{}()));
    fs::path a = directory / "a.wav", b = directory / "b.WAV", bad = directory / "bad.wav";

    Fixtures() {
        CHECK(fs::create_directory(directory));
        write(a, 1, 24000);
        write(b, 2, 24000);
    }

    ~Fixtures() {
        std::error_code ec;
        for (const auto& path : {a, b, bad, directory / "link.wav", directory}) fs::remove(path, ec);
    }

    static void write(const fs::path& path, unsigned marker, unsigned rate) {
        audio::WavWriter writer(path.u8string(), rate, 1, 16);
        const std::byte bytes[] = {std::byte{static_cast<unsigned char>(marker)}, std::byte{0}};
        writer.write_pcm(bytes, sizeof(bytes));
        writer.close();
    }
};

std::chrono::steady_clock::time_point deadline() {
    return std::chrono::steady_clock::now() + 2s;
}

class FixtureTransport final : public ITransport {
public:
    bool start(ReceiveHandler handler, ErrorHandler, ExitHandler) override {
        receive_ = std::move(handler);
        running_ = true;
        return true;
    }

    SendResult send(const std::byte* data, std::size_t size) override {
        std::lock_guard<std::mutex> lock(send_mutex_);
        if (!running_) return SendResult::Closed;
        FrameParser parser;
        parser.append(data, size);
        const auto parsed = parser.parse_next();
        CHECK(parsed.status == ParseStatus::FrameReady);
        const auto& frame = parsed.frame;
        const auto decoded = decode_control_message(frame.payload, ControlMessageDirection::ClientToWorker);
        CHECK(decoded);
        const auto id = frame.header.request_id;
        switch (control_message_type(decoded.message)) {
            case ControlMessageType::Hello: {
                ReadyMessage ready;
                ready.worker_version = "0.2.0";
                ready.session_id = "composition-fixture";
                ready.capabilities.streaming = true;
                ready.capabilities.cancellation = true;
                ready.capabilities.voice_profiles = true;
                ready.voice_ids = {"base", "warm"};
                reply(0, ready);
                break;
            }
            case ControlMessageType::Synthesize: {
                const auto& request = std::get<SynthesizeMessage>(decoded.message);
                requests_.push_back(request);
                if (request.text == "Hold" || request.text == "Hold." || request.text == "Hold timeout") {
                    reply(id, StartedMessage{request.output});
                    send_frame(FrameType::AudioPcm, id, {std::byte{0x42}, std::byte{0}});
                    held_ = id;
                } else if (request.text == "Empty") {
                    reply(id, StartedMessage{request.output});
                    CompletedMessage completed;
                    completed.has_execution_outcome = true;
                    completed.execution_outcome = "natural_eos";
                    reply(id, completed);
                } else if (request.text == "Stopped") {
                    reply(id, StartedMessage{request.output});
                    reply(id, CancelledMessage{});
                } else if (request.text == "Blocks") {
                    reply(id, StartedMessage{request.output});
                    for (const auto frames : {1, 479, 480, 481, 1920, 4097, 24000}) {
                        Bytes pcm(2 * frames);
                        for (std::size_t i = 0; i < pcm.size(); ++i)
                            pcm[i] = static_cast<std::byte>((i + frames) % 251);
                        send_frame(FrameType::AudioPcm, id, pcm);
                    }
                    reply(id, CompletedMessage{});
                } else if (request.text == "Fail") {
                    const auto error = encode_error_message({"worker_error", "injected", "fixture failed"});
                    CHECK(error);
                    send_frame(FrameType::ErrorJson, id, error.payload);
                } else {
                    reply(id, StartedMessage{request.output});
                    send_frame(FrameType::AudioPcm, id, {std::byte{0x42}, std::byte{0}});
                    send_frame(FrameType::AudioPcm, id, {std::byte{0x43}, std::byte{0}});
                    CompletedMessage completed;
                    completed.has_execution_outcome = true;
                    completed.execution_outcome = "natural_eos";
                    completed.has_generation_trace = true;
                    completed.generation_trace = {"eos", true, false, false, 2, 2, 2, 1};
                    reply(id, completed);
                }
                break;
            }
            case ControlMessageType::Cancel:
                // A worker is allowed to deliver in-flight PCM before cancelled.
                // The caller has already abandoned its buffered child.
                send_frame(FrameType::AudioPcm, id, {std::byte{0x43}, std::byte{0}});
                reply(id, CancelledMessage{});
                send_frame(FrameType::AudioPcm, id, {std::byte{0x44}, std::byte{0}});
                cancelled_ = id;
                break;
            case ControlMessageType::Shutdown:
                reply(0, ShutdownAckMessage{});
                break;
            default:
                break;
        }
        return SendResult::Accepted;
    }

    bool is_running() const override { return running_; }
    void stop() override { running_ = false; }
    RequestId held() const { return held_; }
    RequestId cancelled() const { return cancelled_; }
    std::vector<SynthesizeMessage> requests() {
        std::lock_guard<std::mutex> lock(send_mutex_);
        return requests_;
    }

    // The test caller controls when a held worker can send further data.
    void release_with_tail(bool overflow) {
        std::lock_guard<std::mutex> lock(send_mutex_);
        CHECK(held_ != 0);
        send_frame(FrameType::AudioPcm, held_, {std::byte{1}, {}, std::byte{2}, {},
                                               std::byte{3}, {}, std::byte{4}, {}});
        if (overflow) send_frame(FrameType::AudioPcm, held_, {std::byte{5}, {}});
        else reply(held_, CompletedMessage{});
    }
    void fail_held() {
        std::lock_guard<std::mutex> lock(send_mutex_);
        CHECK(held_ != 0);
        const auto error = encode_error_message({"worker_error", "late_error", "after PCM"});
        CHECK(error);
        send_frame(FrameType::ErrorJson, held_, error.payload);
    }

private:
    void reply(RequestId id, const ControlMessage& message) {
        const auto encoded = encode_control_message(message);
        CHECK(encoded);
        send_frame(FrameType::ControlJson, id, encoded.payload);
    }
    void send_frame(FrameType type, RequestId id, const Bytes& payload) {
        auto encoded = encode_frame(type, id, payload);
        CHECK(encoded);
        receive_(std::move(encoded.bytes));
    }
    std::atomic<bool> running_{false};
    std::atomic<RequestId> held_{0}, cancelled_{0};
    ReceiveHandler receive_;
    std::mutex send_mutex_;
    std::vector<SynthesizeMessage> requests_;
};
} // namespace
