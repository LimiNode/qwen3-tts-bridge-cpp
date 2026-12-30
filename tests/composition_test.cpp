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

void test_runtime_tag_policy() {
    const SpeechComposer standard({}, {});
    const std::string stressed = u8"\u0417\u0430\u0301\u043c\u043e\u043a.";
    CHECK(!standard.needs_parsing(stressed));
    CHECK(standard.needs_parsing("[pause]"));
    CHECK(standard.needs_parsing("]]"));
    CHECK(standard.needs_parsing("[[pause]]"));
    CHECK(standard.needs_parsing("[unknown]"));
    CHECK(std::get<Speech>(standard.compile("]]", "", 0).at(0)).text == "]");
    const auto plan = standard.compile(stressed + "[pause]Next.", "", 0);
    CHECK(plan.size() == 3);
    CHECK(std::get<Speech>(plan.at(0)).text == stressed);
    CHECK(std::get<Silence>(plan.at(1)).frames == 7200);
    CHECK(std::get<Speech>(plan.at(2)).text == "Next.");
    rejects([&] { (void)standard.compile("[unknown]", "", 0); });
}

void test_plan_and_catalog() {
    Fixtures files;
    const std::set<std::string> ready{"base", "speaker_h"};
    ComposerOptions options;
    options.default_pause_ms = 250;
    options.voice_tags = {{"happy", "speaker_h"}};
    options.sound_tags["sound"].files = {files.directory / "missing.wav"};
    options.enabled = false;
    const SpeechComposer disabled(options, {});
    CHECK(!disabled.needs_parsing("[[pause]][sound]"));
    const auto literal = disabled.compile("[[pause]][sound]", "unknown", 1);
    CHECK(std::get<Speech>(literal.at(0)).text == "[[pause]][sound]");

    options.enabled = true;
    options.sound_tags["sound"] = {{}, files.directory};
    options.sound_tags["track"].files = {files.b, files.a};
    rejects([&] { (void)SpeechComposer(options, {}); });
    const SpeechComposer composer(options, ready);
    files.write(files.bad, 4, 48000);
    rejects([&] { (void)SpeechComposer(options, ready); });
    fs::remove(files.bad);

    files.write(files.bad, 4, 24000);
    {
        std::fstream truncated(files.bad, std::ios::in | std::ios::out | std::ios::binary);
        truncated.seekp(40); // first data chunk size in WavWriter's PCM header
        const unsigned char too_large[]{0xFF, 0xFF, 0xFF, 0x7F};
        truncated.write(reinterpret_cast<const char*>(too_large), sizeof(too_large));
        CHECK(truncated);
    }
    rejects([&] { (void)SpeechComposer(options, ready); });
    fs::remove(files.bad);

    // Test a direct symlink when the host permits creating one.
    std::error_code link_error;
    fs::create_symlink(files.a, files.directory / "link.wav", link_error);
    if (!link_error) {
        rejects([&] { (void)SpeechComposer(options, ready); });
        fs::remove(files.directory / "link.wav");
    }

    fs::remove(files.a);
    fs::remove(files.b);
    const std::string first = u8"\u0414\u0430.";
    const std::string stressed = u8"\u0417\u0430\u0301\u043c\u043e\u043a.";
    const auto plan = composer.compile(
        "[happy]" + first + "[pause][sound:2][pause:400ms][reset]" + stressed, "base", 42);
    CHECK(plan.size() == 5);
    const auto& speech = std::get<Speech>(plan[0]);
    CHECK(speech.text == first && speech.voice_id == "speaker_h");
    CHECK(speech.source_offset == 7 && speech.source_length == first.size());
    CHECK(std::get<Silence>(plan[1]).frames == 6000);
    CHECK(std::get<Clip>(plan[2]).slot == 2 && std::get<Clip>(plan[2]).pcm->at(0) == std::byte{2});
    CHECK(std::get<Silence>(plan[3]).frames == 9600);
    CHECK(std::get<Speech>(plan[4]).text == stressed && std::get<Speech>(plan[4]).voice_id == "base");
    const auto track = composer.compile("[track:1]", "base", 1);
    CHECK(std::get<Clip>(track[0]).pcm->at(0) == std::byte{2}); // list order, not file name
    const auto same_voice = composer.compile("[happy]No [voice:happy]split.", "base", 1);
    CHECK(same_voice.size() == 1 && std::get<Speech>(same_voice[0]).text == "No split.");
    CHECK(std::get<Speech>(composer.compile("[[pause]]", "base", 1)[0]).text == "[pause]");
    CHECK(std::get<Speech>(composer.compile(first, "base", 1)[0]).voice_id == "base");
    std::set<std::size_t> slots;
    for (std::uint32_t seed = 0; seed != 32; ++seed) {
        const auto first_slot = std::get<Clip>(composer.compile("[sound]", "base", seed)[0]).slot;
        CHECK(first_slot == std::get<Clip>(composer.compile("[sound]", "base", seed)[0]).slot);
        slots.insert(first_slot);
    }
    CHECK(slots.size() == 2);

    for (const auto* input : {
        "[", "[unknown]", "[voice]", "[voice:ghost]", "[reset:now]", "[happy:2]",
        "[pause:0ms]", "[pause:10001ms]", "[pause:99999999999ms]", "[pause:400]",
        "[track:0]", "[track:3]", "[track:../../other.wav]",
        "w[pause]ord", "w[happy][pause]ord", u8"\u0437\u0430[happy]\u0301\u043c\u043e\u043a",
        "\xC0\xAF", "\xED\xA0\x80", "\xF4\x90\x80\x80", u8"\u00A0\u202F"
    }) {
        rejects([&] { (void)composer.compile(input, "base", 1); });
    }
    rejects([&] { (void)composer.compile("ok", "missing", 1); });
    rejects([&] { (void)composer.compile(std::string(65537, 'x'), "base", 1); });
    rejects([&] { (void)composer.compile(std::string("a\0b", 3), "base", 1); });
    std::string long_pause;
    for (int i = 0; i != 13; ++i) long_pause += "[pause:10000ms]";
    rejects([&] { (void)composer.compile(long_pause, "base", 1); });
}

void test_generic_renderer_stops_on_failures() {
    const Plan plan{Speech{"Yes.", ""}, Silence{9600}, Speech{"No.", ""}};
    const PcmBytes samples(1440, std::byte{3});
    unsigned calls = 0;
    const Provider provider = [&](const Speech&, const Emit& emit) {
        ++calls;
        return emit(samples.data(), samples.size());
    };
    std::uint64_t cursor = 0, zeros = 0;
    const Sink sink = [&](Kind kind, std::uint64_t first, const std::byte* bytes, std::size_t size) {
        CHECK(first == cursor && size % 2 == 0 && size <= 960);
        cursor += size / 2;
        if (kind == Kind::Silence) {
            CHECK(std::all_of(bytes, bytes + size, [](std::byte b) { return b == std::byte{0}; }));
            zeros += size / 2;
        }
        return true;
    };
    CHECK(render(plan, provider, sink));
    CHECK(calls == 2 && cursor == 11040 && zeros == 9600);
    cursor = zeros = calls = 0;
    CHECK(!render(plan, provider, sink, [&] { return zeros >= 480; }));
    CHECK(calls == 1 && zeros == 480);
    unsigned unexpected = 0;
    const Sink forbidden = [&](auto...) { ++unexpected; return false; };
    CHECK(!render({Silence{1}, Clip{}}, provider, forbidden));
    unsigned delivered = 0;
    const Provider ignores_refusal = [&](const Speech&, const Emit& emit) {
        (void)emit(samples.data(), 2);
        (void)emit(samples.data(), 2);
        (void)emit(samples.data(), 2);
        return true;
    };
    CHECK(!render(plan, ignores_refusal, [&](auto...) { return ++delivered == 1; }));
    CHECK(delivered == 2); // Latches the failed Emit despite the provider continuing.
    CHECK(!render(plan, [](const auto&, const auto& emit) {
        const std::byte unaligned[]{std::byte{0}};
        (void)emit(unaligned, 1);
        return true;
    }, forbidden));
    CHECK(unexpected == 0);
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
                    reply(id, CompletedMessage{});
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
                    reply(id, CompletedMessage{});
                }
                break;
            }
            case ControlMessageType::Cancel:
                // A worker is allowed to deliver in-flight PCM before cancelled.
                // The caller has already abandoned its buffered child.
                send_frame(FrameType::AudioPcm, id, {std::byte{0x43}, std::byte{0}});
                reply(id, CancelledMessage{});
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

void test_client_route() {
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* observed = transport.get();
    unsigned prep = 0;
    QwenTtsClientOptions options;
    options.max_outbound_command_bytes = 1024;
    options.text_preprocessor = [&](const TtsRequest& request) {
        ++prep;
        if (request.text == "Reject") throw std::invalid_argument("fixture reject");
        return request.text;
    };
    CHECK(client.start(std::move(transport), options));

    ComposerOptions cfg;
    cfg.enabled = true;
    cfg.voice_tags["happy"] = "warm";
    const auto voices = client.available_voice_ids();
    const SpeechComposer composer(cfg, {voices.begin(), voices.end()});
    const std::string stressed = u8"\u0417\u0430\u0301\u043c\u043e\u043a.";
    const auto plan = composer.compile("[happy]Yes.[pause:400ms][reset]" + stressed, "base", 23);
    TtsRequest defaults;
    defaults.voice_id = "base";
    PcmBytes pcm;
    const auto sink_thread = std::this_thread::get_id();
    const Sink sink = [&](Kind, std::uint64_t first, const std::byte* data, std::size_t size) {
        CHECK(std::this_thread::get_id() == sink_thread);
        CHECK(first == pcm.size() / 2);
        pcm.insert(pcm.end(), data, data + size);
        return true;
    };
    const auto result = render_with_client(plan, client, defaults, sink, deadline());
    CHECK(result.status == RenderStatus::Completed && result.frames == 9604 && prep == 2);
    const auto submitted = observed->requests();
    CHECK(submitted.size() == 2 && submitted[0].text == "Yes." && submitted[0].voice_id == "warm");
    CHECK(submitted[1].text == stressed && submitted[1].voice_id == "base");
    CHECK(pcm[0] == std::byte{0x42} && pcm[2] == std::byte{0x43} &&
          pcm[19204] == std::byte{0x42} && pcm[19206] == std::byte{0x43});
    CHECK(std::all_of(pcm.begin() + 4, pcm.begin() + 19204, [](std::byte b) { return b == std::byte{0}; }));

    unsigned unexpected = 0;
    const Sink forbidden = [&](auto...) { ++unexpected; return false; };
    const auto rejected = render_with_client(
        {Silence{1}, Speech{"Reject", "base"}}, client, defaults, forbidden, deadline());
    CHECK(rejected.status == RenderStatus::Rejected && rejected.frames == 0 && !rejected.error.code.empty());
    CHECK(render_with_client({Silence{1}, Speech{std::string(1500, 'x'), "base"}}, client, defaults,
          forbidden, deadline()).error.code == "request_too_large");
    TtsRequest invalid;
    invalid.sampling.top_p = 1.1;
    const Plan leading_silence{Silence{1}, Speech{"OK", "base"}};
    CHECK(stream_with_client(leading_silence, client, invalid, forbidden, deadline()).error.code ==
          "invalid_synthesis_request");
    invalid = {};
    invalid.reference_text = "unpaired";
    CHECK(stream_with_client(leading_silence, client, invalid, forbidden, deadline()).error.code ==
          "invalid_composition_voice");
    CHECK(render_with_client({Speech{"Fail", "base"}}, client, defaults, forbidden, deadline()).error.code == "injected");
    CHECK(render_with_client({Silence{1}}, client, defaults, forbidden,
          std::chrono::steady_clock::now()).status == RenderStatus::TimedOut);
    const auto cancelled = render_with_client(
        {Speech{"Hold", "base"}, Speech{"Never!", "base"}}, client, defaults, forbidden,
        deadline(), [&] { return observed->held() != 0; });
    CHECK(cancelled.status == RenderStatus::Cancelled && cancelled.frames == 0);

    const auto limit = deadline();
    while (!observed->cancelled() && std::chrono::steady_clock::now() < limit) std::this_thread::sleep_for(1ms);
    CHECK(observed->held() != 0 && observed->held() == observed->cancelled());
    CHECK(client.is_running());
    CHECK(observed->requests().size() == 4); // no child after cancel

    const auto previous_cancel = observed->cancelled();
    const auto timed_out = render_with_client(
        {Speech{"Hold timeout", "base"}}, client, defaults, forbidden,
        std::chrono::steady_clock::now() + 300ms);
    CHECK(timed_out.status == RenderStatus::TimedOut && timed_out.frames == 0);
    const auto cancel_wait = deadline();
    while (observed->cancelled() == previous_cancel && std::chrono::steady_clock::now() < cancel_wait) {
        std::this_thread::sleep_for(1ms);
    }
    CHECK(observed->cancelled() != previous_cancel && observed->held() == observed->cancelled());
    CHECK(unexpected == 0);
    pcm.clear();
    CHECK(render_with_client(plan, client, defaults, sink, deadline()).status == RenderStatus::Completed);
    // Change tag policy on the same live client. Only the literal request
    // should reach the worker. A local pause must never submit a speech job.
    const auto request_count = observed->requests().size();
    ComposerOptions literal_options;
    literal_options.enabled = false;
    const SpeechComposer literal(literal_options, {});
    const SpeechComposer standard({}, {voices.begin(), voices.end()});
    const std::string tag = "[pause:400ms]";
    pcm.clear();
    const auto unparsed = render_with_client(literal.compile(tag, "base", 0), client,
                                             defaults, sink, deadline());
    CHECK(unparsed.status == RenderStatus::Completed && unparsed.frames == 2);
    CHECK(observed->requests().size() == request_count + 1);
    CHECK(observed->requests().back().text == tag);
    pcm.clear();
    const auto parsed = render_with_client(standard.compile(tag, "base", 0), client,
                                           defaults, sink, deadline());
    CHECK(parsed.status == RenderStatus::Completed && parsed.frames == 9600);
    CHECK(pcm.size() == 19200);
    CHECK(std::all_of(pcm.begin(), pcm.end(), [](std::byte b) { return b == std::byte{0}; }));
    CHECK(observed->requests().size() == request_count + 1 && client.is_running());
    client.stop();
}

void test_streaming_delivery() {
    Fixtures files;
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* observed = transport.get();
    unsigned prepared = 0;
    QwenTtsClientOptions options;
    options.text_preprocessor = [&](const TtsRequest& request) {
        ++prepared;
        if (request.text == "Reject") throw std::invalid_argument("fixture reject");
        return request.text;
    };
    CHECK(client.start(std::move(transport), options));
    ComposerOptions tags;
    tags.voice_tags["happy"] = "warm";
    tags.sound_tags["sound"].files = {files.a, files.b};
    const SpeechComposer composer(tags, {"base", "warm"});
    TtsRequest defaults;
    defaults.voice_id = "base";
    const std::string marked = u8"\u0412\u0435\u0301\u0440\u043d\u043e.";
    const auto plan = composer.compile("[happy]Hold.[pause:400ms][sound:2][reset]" + marked, "base", 42);
    CHECK(std::get<Speech>(plan.front()).text == "Hold.");
    const auto owner = std::this_thread::get_id();
    PcmBytes pcm;
    const auto run = stream_with_client(plan, client, defaults,
        [&](Kind kind, std::uint64_t first, const std::byte* data, std::size_t count) {
            CHECK(std::this_thread::get_id() == owner);
            CHECK(first == pcm.size() / 2 && count && count <= 960 && count % 2 == 0);
            if (first == 0) {
                // Only this sink can release the held terminal. A buffered
                // implementation times out deterministically.
                CHECK(kind == Kind::Speech && count == 2 && data[0] == std::byte{0x42});
                CHECK(observed->requests().size() == 1 && prepared == 2);
                observed->release_with_tail(false);
            } else if (first >= 5 && first < 9605) {
                CHECK(kind == Kind::Silence);
            } else if (first == 9605) {
                CHECK(kind == Kind::Clip);
            } else {
                CHECK(kind == Kind::Speech);
            }
            pcm.insert(pcm.end(), data, data + count);
            return true;
        }, deadline(), {}, StreamRenderOptions{4});
    CHECK(run.status == RenderStatus::Completed && run.frames == 9608 && prepared == 2);
    const auto requests = observed->requests();
    CHECK(requests.size() == 2 && requests[0].voice_id == "warm");
    CHECK(requests[1].voice_id == "base" && requests[1].text == marked);
    // A four-frame tail wraps across the end of the four-frame ring.
    const PcmBytes head{std::byte{0x42}, {}, std::byte{1}, {}, std::byte{2}, {},
                        std::byte{3}, {}, std::byte{4}, {}};
    CHECK(pcm.size() == 19216 && std::equal(head.begin(), head.end(), pcm.begin()));
    CHECK(std::all_of(pcm.begin() + 10, pcm.begin() + 19210, [](std::byte b) { return b == std::byte{}; }));
    CHECK(pcm[19210] == std::byte{2} && pcm[19212] == std::byte{0x42} && pcm[19214] == std::byte{0x43});

    const Sink forbidden = [](auto...){ CHECK(false); return false; };
    CHECK(stream_with_client({Silence{1}, Speech{"Reject", "base"}}, client, defaults,
          forbidden, deadline()).status == RenderStatus::Rejected);
    CHECK(stream_with_client(plan, client, defaults, forbidden, deadline(), {},
          StreamRenderOptions{0}).status == RenderStatus::InvalidPlan);
    CHECK(observed->requests().size() == 2);
    client.stop();
}

void test_streaming_pcm_matches_buffered() {
    QwenTtsClient client;
    CHECK(client.start(std::make_unique<FixtureTransport>()));
    const Plan plan{Speech{"Blocks", "base"}, Silence{9600}, Speech{"Blocks", "warm"}};
    PcmBytes expected, actual;
    const auto collect = [](PcmBytes& pcm) -> Sink {
        return [&pcm](Kind, std::uint64_t first, const std::byte* data, std::size_t count) {
            CHECK(first * 2 == pcm.size() && count > 0 && count <= 960 && count % 2 == 0);
            pcm.insert(pcm.end(), data, data + count);
            return true;
        };
    };
    const auto buffered = render_with_client(plan, client, {}, collect(expected), deadline());
    const auto streamed = stream_with_client(plan, client, {}, collect(actual), deadline());
    CHECK(buffered.status == RenderStatus::Completed && streamed.status == RenderStatus::Completed);
    CHECK(buffered.frames == 72516 && streamed.frames == buffered.frames && expected == actual);
    client.stop();
}

void test_streaming_stops_and_recovers() {
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* observed = transport.get();
    CHECK(client.start(std::move(transport), {}));
    const auto owner = std::this_thread::get_id();
    const Plan plan{Speech{"Hold", "base"}, Silence{9600}, Speech{"Never!", "warm"}};
    const auto wait_for_cancel = [&] {
        const auto limit = deadline();
        while (observed->held() != observed->cancelled() && std::chrono::steady_clock::now() < limit)
            std::this_thread::sleep_for(1ms);
        CHECK(observed->held() && observed->held() == observed->cancelled());
    };

    // The sink waits for an independent request to complete while the
    // dispatcher receives more PCM for the first one. The second terminal is the barrier.
    unsigned calls = 0;
    std::atomic<bool> completed{false};
    const auto overflow = stream_with_client(plan, client, {},
        [&](Kind, std::uint64_t first, const std::byte*, std::size_t size) {
            CHECK(first == 0 && size == 2 && ++calls == 1);
            observed->release_with_tail(true);
            TtsCallbacks cb;
            cb.on_completed = [&]{ completed = true; };
            CHECK(client.synthesize_async(std::string("Other"), std::move(cb)) != 0);
            const auto limit = deadline();
            while (!completed && std::chrono::steady_clock::now() < limit)
                std::this_thread::sleep_for(1ms);
            CHECK(completed);
            return true;
        }, deadline(), {}, StreamRenderOptions{4});
    CHECK(overflow.status == RenderStatus::Failed && overflow.frames == 1);
    CHECK(overflow.error.code == "composition_queue_full" && overflow.error.request_id == observed->held());
    wait_for_cancel();

    for (const auto cause : {RenderStatus::Cancelled, RenderStatus::SinkStopped, RenderStatus::Failed}) {
        calls = 0;
        const auto result = stream_with_client(plan, client, {},
            [&](Kind kind, std::uint64_t first, const std::byte*, std::size_t size) {
                CHECK(std::this_thread::get_id() == owner);
                CHECK(kind == Kind::Speech && first == 0 && size == 2 && ++calls == 1);
                if (cause == RenderStatus::Failed) observed->fail_held();
                return cause != RenderStatus::SinkStopped;
            }, deadline(), [&] {
                CHECK(std::this_thread::get_id() == owner);
                return cause == RenderStatus::Cancelled && calls != 0;
            });
        CHECK(result.status == cause && calls == 1);
        CHECK(result.frames == (cause == RenderStatus::SinkStopped ? 0u : 1u));
        if (cause == RenderStatus::Failed) CHECK(result.error.code == "late_error");
        else wait_for_cancel();
    }

    // Already accepted audio must count even when the worker never completes.
    calls = 0;
    const auto timeout = stream_with_client(plan, client, {},
        [&](Kind, std::uint64_t, const std::byte*, std::size_t) { ++calls; return true; },
        std::chrono::steady_clock::now() + 500ms);
    CHECK(timeout.status == RenderStatus::TimedOut && timeout.frames == 1 && calls == 1);
    wait_for_cancel();

    bool threw = false;
    try {
        (void)stream_with_client(plan, client, {},
            [](auto...) -> bool { throw std::runtime_error("sink exception"); }, deadline());
    } catch (const std::runtime_error& ex) {
        threw = std::string(ex.what()) == "sink exception";
    }
    CHECK(threw);
    wait_for_cancel();
    CHECK(client.is_running());
    std::uint64_t accepted = 0;
    const auto success = stream_with_client({Speech{"OK", "base"}}, client, {},
        [&](Kind kind, std::uint64_t first, const std::byte*, std::size_t size) {
            CHECK(kind == Kind::Speech && first == accepted);
            accepted += size / 2;
            return true;
        }, deadline());
    CHECK(success.status == RenderStatus::Completed && success.frames == 2 && accepted == 2);
    const Sink accept = [](auto...){ return true; };
    const auto failed_second = stream_with_client(
        {Speech{"OK", "base"}, Silence{24}, Speech{"Fail", "base"}, Speech{"Never!", "base"}},
        client, {}, accept, deadline());
    CHECK(failed_second.status == RenderStatus::Failed && failed_second.frames == 26);
    CHECK(failed_second.error.code == "injected");
    const auto empty = stream_with_client({Speech{"Empty", "base"}}, client, {}, accept, deadline());
    CHECK(empty.status == RenderStatus::Failed && empty.frames == 0 &&
          empty.error.code == "empty_composition_audio");
    const auto clip = std::make_shared<const PcmBytes>(1920, std::byte{1});
    for (const auto& inserted : Plan{Silence{960}, Clip{"laugh", 1, {}, clip}}) {
        bool stop = false;
        const auto interrupted = stream_with_client({inserted, Speech{"Never!", "base"}}, client, {},
            [&](Kind kind, std::uint64_t, const std::byte*, std::size_t count) {
                CHECK(kind != Kind::Speech && count == 960 && !stop);
                stop = true;
                return true;
            }, deadline(), [&] { return stop; });
        CHECK(interrupted.status == RenderStatus::Cancelled && interrupted.frames == 480);
    }
    for (const auto& r : observed->requests()) CHECK(r.text != "Never!");
    client.stop();
}
} // namespace

int main() {
    test_runtime_tag_policy();
    test_plan_and_catalog();
    test_generic_renderer_stops_on_failures();
    test_client_route();
    test_streaming_delivery();
    test_streaming_pcm_matches_buffered();
    test_streaming_stops_and_recovers();
}
