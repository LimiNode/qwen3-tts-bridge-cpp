#include "composition_fixture.hpp"

#ifdef QWEN_TTS_BRIDGE_HAS_TTS_FRONT
#include <qwen_tts_bridge/text.hpp>
#endif
#ifdef QWEN_TTS_BRIDGE_HAS_WINMM
#include <qwen_tts_bridge/playback/winmm.hpp>
#endif

#include <array>
#include <future>
#include <limits>
#include <utility>

namespace {

struct Probe {
    std::promise<RenderStatus> terminal;
    std::atomic<int> terminals{0};
    std::vector<PreparedText> prepared;
    std::vector<TtsCompletion> metadata;
    TtsError error;
    RequestId pcm_id = 0;
    std::uint64_t cursor = 0, timed = 0;
    PcmBytes bytes;

    void end(RenderStatus status) {
        CHECK(++terminals == 1);
        terminal.set_value(status);
    }

    TtsCallbacks callbacks() {
        TtsCallbacks cb;
        cb.on_text_prepared = [&](const PreparedText& text) { prepared.push_back(text); };
        cb.on_audio = [&](const PcmChunk& chunk) {
            if (!pcm_id) pcm_id = chunk.request_id;
            CHECK(pcm_id && pcm_id == chunk.request_id && chunk.first_sample == cursor);
            CHECK(chunk.bytes.size() == chunk.sample_count * 2);
            cursor += chunk.sample_count;
            bytes.insert(bytes.end(), chunk.bytes.begin(), chunk.bytes.end());
        };
        cb.on_timing = [&](const SpeechTimingChunk& timing) {
            CHECK(timing.request_id == pcm_id && timing.first_sample == timed);
            timed += timing.sample_count;
        };
        cb.on_completion_metadata = [&](const TtsCompletion& info) { metadata.push_back(info); };
        cb.on_completed = [&] { end(RenderStatus::Completed); };
        cb.on_cancelled = [&] { end(RenderStatus::Cancelled); };
        cb.on_error = [&](const TtsError& e) { error = e; end(RenderStatus::Failed); };
        return cb;
    }

    void wait(RenderStatus expected = RenderStatus::Completed) {
        auto done = terminal.get_future();
        CHECK(done.wait_for(5s) == std::future_status::ready);
        CHECK(done.get() == expected);
    }
};

void test_routes() {
    Fixtures clips;
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* peer = transport.get();
    CHECK(client.start(std::move(transport)));
    ComposerOptions tags;
    tags.voice_tags["warm"] = "warm";
    tags.sound_tags["laugh"].files = {clips.a, clips.b};
    SpeechSession session(client, tags);
    TtsRequest request;
    request.voice_id = "base";
    request.language = "russian";
    request.instruction = "quiet";
    request.has_seed = true;
    request.seed = 83;
    request.sampling.top_k = 17;
    request.sampling.temperature = 0.9;

    RequestId last = 0;
    const auto direct = [&](const std::string& text, const std::string& effective,
                            const std::string& voice, bool literal = false) {
        Probe probe;
        request.text = text;
        SpeechOptions options;
        options.literal = literal;
        // A direct route must not use a composition queue or its block size.
        options.stream.max_queued_frames = 1;
        options.on_local_audio = [](Kind, const SpeechTimingChunk&) { CHECK(false); };
        const auto id = session.synthesize_async(request, probe.callbacks(), options);
        CHECK(id > last);
        last = id;
        probe.wait();
        CHECK(probe.pcm_id == id && probe.timed == probe.cursor && probe.cursor == 2);
        CHECK(probe.prepared.size() == 1 && probe.prepared[0].original_text == effective);
        CHECK(probe.metadata.size() == 1 && probe.metadata[0].hit_eos);
        const auto sent = peer->requests().back();
        CHECK(sent.voice_id == voice && sent.text == effective && sent.language == "russian");
        CHECK(sent.has_seed && sent.seed == 83 && sent.instruction == "quiet");
        CHECK(sent.sampling.top_k == 17 && sent.sampling.temperature == 0.9);
    };
    direct("Plain (1).", "Plain (1).", "base");
    direct("[warm]One.[warm]Two.", "One.Two.", "warm");
    direct("[[pause]] [[1]]", "[pause] [1]", "base");
    direct("[1]", "[1]", "base", true);
    direct("After reset.", "After reset.", "base");
    const auto before = peer->requests().size();
    for (const auto& text : {"OK.[pause][1]", "[unknown]", "[pause:0ms]", "[warm]Hello."}) {
        request.text = text;
        if (request.text == "[warm]Hello.") request.speaker = "conflict";
        Probe invalid;
        CHECK(!session.synthesize_async(request, invalid.callbacks()));
        invalid.wait(RenderStatus::Failed);
        CHECK(invalid.error.code == "invalid_composition" && !invalid.cursor);
    }
    request.speaker.clear();
    Probe local;
    SpeechOptions options;
    std::vector<SpeechTimingChunk> markers;
    options.on_local_audio = [&](Kind kind, const SpeechTimingChunk& range) {
        CHECK(range.first_sample == local.cursor && range.first_sample == local.timed);
        CHECK(range.sample_rate == 24000);
        CHECK(kind == (markers.size() < 15 ? Kind::Silence : Kind::Clip));
        CHECK(range.sample_count == (kind == Kind::Silence ? 480 : 1));
        markers.push_back(range);
    };
    const auto id = session.synthesize_async("[pause][laugh][laugh:2]", local.callbacks(), options);
    CHECK(id > last);
    local.wait();
    CHECK(local.cursor == 7202 && local.timed == 7202 && local.pcm_id == id);
    CHECK(markers.size() == 17);
    for (const auto& range : markers) CHECK(range.request_id == id);
    CHECK(local.bytes[14402] == std::byte{2} && local.metadata.empty() && local.prepared.empty());
    CHECK(peer->requests().size() == before);

    // Both local choices and worker seed must survive a second submission.
    // Two known draws from mt19937 select slots 1,2 at seed 0 and 2,2 at 1.
    const auto seeded = [&](std::uint32_t effect_seed, std::uint64_t model_seed) {
        request.text = "Hi.[laugh][laugh:2][laugh]";
        request.seed = model_seed;
        SpeechOptions options;
        options.effect_seed = effect_seed;
        Probe probe;
        CHECK(session.synthesize_async(request, probe.callbacks(), options));
        probe.wait();
        const auto sent = peer->requests().back();
        CHECK(sent.text == "Hi." && sent.has_seed && sent.seed == model_seed);
        CHECK(probe.cursor == 5 && probe.bytes.size() == 10);
        CHECK(probe.bytes[6] == std::byte{2}); // indexed clip does not advance the RNG
        return probe.bytes;
    };
    const auto zero = seeded(0, 83);
    CHECK(zero[4] == std::byte{1} && zero[8] == std::byte{2});
    CHECK(seeded(1, 83) != zero);
    CHECK(seeded(0, 42) == zero);
    session.stop();
    client.stop();
}

void test_local_audio_markers() {
    Fixtures clips;
    // Silent WAV bytes are indistinguishable from a pause by amplitude.
    const PcmBytes silent(481 * 2);
    audio::WavWriter writer(clips.b.u8string(), 24000, 1, 16);
    writer.write_pcm(silent.data(), silent.size());
    writer.close();
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* peer = transport.get();
    CHECK(client.start(std::move(transport)));
    ComposerOptions tags;
    tags.voice_tags["warm"] = "warm";
    tags.sound_tags["laugh"].files = {clips.a, clips.b};
    SpeechSession session(client, tags);
    SpeechOptions options;
    Probe failed, mixed;
    for (auto target : {Kind::Silence, Kind::Clip}) {
        Probe cancelled;
        const auto admitted = peer->requests().size();
        options.on_local_audio = [&](Kind kind, const SpeechTimingChunk& range) {
            CHECK(kind == target);
            if (range.first_sample == 2) {
                CHECK(range.sample_count == 480);
                return;
            }
            CHECK(range.first_sample == 482 && session.cancel(range.request_id));
        };
        TtsRequest request;
        request.voice_id = "base";
        request.text = target == Kind::Silence ? "[warm]First.[pause:21ms]Never!"
                                              : "[warm]First.[laugh:2]Never!";
        const auto id = session.synthesize_async(request, cancelled.callbacks(), options);
        CHECK(id);
        cancelled.wait(RenderStatus::Cancelled);
        CHECK(cancelled.pcm_id == id && cancelled.cursor == 482 && cancelled.timed == 482);
        const auto sent = peer->requests();
        CHECK(sent.size() == admitted + 1 && sent.back().voice_id == "warm");

        Probe recovery;
        request.text = "Recovered.";
        CHECK(session.synthesize_async(request, recovery.callbacks()) > id);
        recovery.wait();
        const auto resumed = peer->requests();
        CHECK(recovery.cursor == 2 && recovery.timed == 2);
        CHECK(resumed.size() == admitted + 2 && resumed.back().voice_id == "base");
    }

    options.on_local_audio = [](Kind kind, const SpeechTimingChunk&) {
        CHECK(kind == Kind::Clip);
        throw std::runtime_error("marker");
    };
    const auto failed_id = session.synthesize_async("[laugh]Never!", failed.callbacks(), options);
    CHECK(failed_id);
    failed.wait(RenderStatus::Failed);
    CHECK(failed.error.request_id == failed_id && failed.error.code == "composition_exception");
    CHECK(!failed.cursor && !failed.timed && peer->requests().size() == 4);

    // Both 20 ms blocks and their partial tails must precede the matching PCM.
    const std::array<unsigned, 4> expected{480, 24, 480, 1};
    std::size_t seen = 0;
    options.on_local_audio = [&](Kind kind, const SpeechTimingChunk& range) {
        CHECK(range.request_id == mixed.pcm_id && range.first_sample == mixed.cursor);
        CHECK(range.first_sample == mixed.timed && range.sample_rate == 24000);
        CHECK(kind == (seen < 2 ? Kind::Silence : Kind::Clip));
        CHECK(seen < expected.size() && range.sample_count == expected[seen]);
        ++seen;
    };
    TtsRequest request;
    request.voice_id = "base";
    request.text = "Speech.[pause:21ms][warm][laugh:2]Next.[reset]End.";
    const auto id = session.synthesize_async(request, mixed.callbacks(), options);
    CHECK(id);
    mixed.wait();
    CHECK(mixed.pcm_id == id && seen == expected.size());
    const auto sent = peer->requests();
    CHECK(mixed.cursor == 991 && mixed.timed == 991 && sent.size() == 7);
    CHECK(sent[4].voice_id == "base" && sent[4].text == "Speech.");
    CHECK(sent[5].voice_id == "warm" && sent[5].text == "Next.");
    CHECK(sent[6].voice_id == "base" && sent[6].text == "End.");
    CHECK(std::all_of(mixed.bytes.begin() + 4, mixed.bytes.end() - 8,
                      [](std::byte b) { return b == std::byte{}; }));
    session.stop();
    client.stop();
}

void test_russian_routes(bool frontend) {
    QwenTtsClient client;
    QwenTtsClientOptions config;
    std::atomic<int> preparations{0};
#ifdef QWEN_TTS_BRIDGE_HAS_TTS_FRONT
    TtsFrontTextPreparerOptions settings;
    settings.frontend.language = tts_front::Language::Russian;
    settings.render_capability = TextRenderCapability::ExplicitCombiningStress;
    TtsFrontTextPreparer preparer(settings);
    if (frontend) {
        config.text_preparer = [&](const TtsRequest& request, PreparedText& prepared, TtsError& error) {
            ++preparations;
            return preparer.prepare(request, prepared, error);
        };
    }
#endif
    auto transport = std::make_unique<FixtureTransport>();
    auto* peer = transport.get();
    CHECK(client.start(std::move(transport), config));
    ComposerOptions tags;
    tags.voice_tags["warm"] = "warm";
    SpeechSession session(client, tags);
    struct Part {
        std::string text;
        std::string voice = "base";
    };
    const auto run = [&](const std::string& input, std::vector<Part> parts,
                         std::uint64_t seed, bool literal = false) {
        Probe probe;
        TtsRequest request;
        request.text = input;
        request.language = "russian";
        request.voice_id = "base";
        request.has_seed = true;
        request.seed = seed;
        const auto first = peer->requests().size();
        SpeechOptions options;
        options.literal = literal;
        const auto id = session.synthesize_async(request, probe.callbacks(), options);
        CHECK(id);
        probe.wait();
        const auto sent = peer->requests();
        CHECK(sent.size() == first + parts.size() && probe.prepared.size() == parts.size());
        CHECK(!frontend || preparations == static_cast<int>(sent.size()));
        for (std::size_t i = 0; i < parts.size(); ++i) {
            const auto& child = sent[first + i];
            const auto& text = probe.prepared[i];
            CHECK(text.original_text == parts[i].text);
            auto effective = parts[i].text;
            if (frontend && effective.front() == ' ') effective.erase(0, 1);
            if (frontend && effective.back() == ' ') effective.pop_back();
            CHECK(text.effective_text == effective && child.text == effective);
            CHECK(child.language == "russian" && child.has_seed && child.seed == seed);
            CHECK(child.voice_id == parts[i].voice);
        }
        const bool pause = !literal && input.find("[pause:400ms]") != std::string::npos;
        CHECK(probe.pcm_id == id && probe.cursor == parts.size() * 2 + (pause ? 9600 : 0));
        if (pause) {
            CHECK(std::all_of(probe.bytes.begin() + 4, probe.bytes.end() - 4,
                              [](std::byte b) { return b == std::byte{}; }));
        }
    };
    run(u8"Да. Я уже\u0301 готов.", {{u8"Да. Я уже\u0301 готов."}}, 83);
    run(u8"Да.[pause:400ms]Я уже\u0301 готов.", {{u8"Да."}, {u8"Я уже\u0301 готов."}}, 83);
    run(u8"Да. [pause:400ms] Я уже\u0301 готов.", {{u8"Да. "}, {u8" Я уже\u0301 готов."}}, 83);
    run(u8"Да.[warm]Я уже\u0301 готов.", {{u8"Да."}, {u8"Я уже\u0301 готов.", "warm"}}, 83);
    run(u8"Ве\u0301рно.[pause:400ms]Уже\u0301?", {{u8"Ве\u0301рно."}, {u8"Уже\u0301?"}}, 381221);
    run(u8"[warm]Ве\u0301рно.[reset]Продолжим эксперимент.",
        {{u8"Ве\u0301рно.", "warm"}, {u8"Продолжим эксперимент."}}, 572441);
    run(u8"Да\u0301.", {{u8"Да\u0301."}}, 83);
    if (!frontend) run(u8"Да. [1] Уже\u0301?", {{u8"Да. [1] Уже\u0301?"}}, 83, true);
    session.stop();
    client.stop();
}

void test_snapshot_and_ordering() {
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* peer = transport.get();
    CHECK(client.start(std::move(transport)));
    ComposerOptions tags;
    tags.voice_tags["warm"] = "warm";
    SpeechSession session(client, tags);
    std::promise<void> early;
    Probe composed, independent, queued;
    auto cb = composed.callbacks();
    cb.on_audio = [&, record = cb.on_audio](const PcmChunk& chunk) {
        record(chunk);
        if (!chunk.first_sample) early.set_value();
    };
    TtsRequest request;
    request.voice_id = "base";
    request.text = "[warm]Hold.[pause:400ms][reset]Next.";
    request.has_seed = true;
    request.seed = 572441;
    SpeechOptions options;
    std::vector<RequestId> events;
    options.stream.on_step = [&](const SpeechStepEvent& event) {
        CHECK(event.text.original_text == event.source.text);
        CHECK(request.text.substr(event.source.source_offset, event.source.source_length) ==
              event.source.text);
        if (events.size() == 3) CHECK(event.completion && event.completion->hit_eos);
        CHECK((events.size() % 2 == 1) == (event.completion != nullptr));
        events.push_back(event.child_id);
    };
    const auto id = session.synthesize_async(request, cb, options);
    CHECK(id && early.get_future().wait_for(3s) == std::future_status::ready);
    CHECK(peer->requests().size() == 1 && peer->requests()[0].voice_id == "warm");
    CHECK(!composed.terminals);
    const auto pending = session.synthesize_async("Never![pause]", queued.callbacks());
    CHECK(pending > id && session.cancel(pending) && !session.cancel(pending));
    tags.enabled = false;
    tags.sound_tags["unread"].directory = "not-a-directory";
    session.set_tags(tags);
    const auto other = session.synthesize_async("[1]", independent.callbacks());
    CHECK(other > pending);
    independent.wait();
    CHECK(peer->requests().back().text == "[1]");
    peer->release_with_tail(false);
    composed.wait();
    queued.wait(RenderStatus::Cancelled);
    CHECK(queued.cursor == 0 && !queued.pcm_id);
    CHECK(composed.pcm_id == id && composed.cursor == 9607 && composed.timed == 9607);
    CHECK(composed.prepared.size() == 2 && composed.metadata.empty());
    CHECK(events.size() == 4 && events[0] == events[1] && events[2] == events[3]);
    CHECK(id < events[0] && events[0] < other && other < events[2]);
    CHECK(std::all_of(composed.bytes.begin() + 10, composed.bytes.end() - 4,
                      [](std::byte b) { return b == std::byte{}; }));
    const auto sent = peer->requests();
    CHECK(sent.size() == 3 && sent[2].text == "Next." && sent[2].voice_id == "base");
    CHECK(sent[0].has_seed && sent[0].seed == 572441 && sent[2].seed == 572441);
    CHECK(!session.cancel(id));
    session.stop();
    client.stop();
}

void test_ids_and_reentrancy() {
    QwenTtsClient client;
    CHECK(client.start(std::make_unique<FixtureTransport>()));
    SpeechSession session(client);
    Probe direct, composed;
    auto cb = direct.callbacks();
    cb.on_audio = [&, record = cb.on_audio](const PcmChunk& chunk) {
        record(chunk);
        if (chunk.first_sample) return;
        // The dispatcher must remain free to service this child.
        CHECK(session.synthesize_async("Speech.[pause:1ms]", composed.callbacks()) == 42);
        CHECK(session.cancel(chunk.request_id));
    };
    TtsRequest request;
    request.id = 41;
    request.text = "Hold";
    CHECK(session.synthesize_async(request, cb) == 41);
    direct.wait(RenderStatus::Cancelled);
    composed.wait();
    CHECK(composed.pcm_id == 42 && composed.cursor == 26);
    request.text = "[pause]Never!";
    CHECK(!session.synthesize_async(request, {}));
    request.id = std::numeric_limits<RequestId>::max();
    CHECK(!session.synthesize_async(request, {}));
    Probe reused;
    CHECK(session.synthesize_async("After.", reused.callbacks()) == 44);
    reused.wait();
    session.stop();
    client.stop();
}

void test_concurrent_submission() {
    QwenTtsClient client;
    CHECK(client.start(std::make_unique<FixtureTransport>()));
    SpeechSession session(client);
    std::array<Probe, 32> probes;
    std::array<RequestId, 32> ids{};
    std::array<std::thread, 4> senders;
    for (std::size_t n = 0; n < senders.size(); ++n) {
        senders[n] = std::thread([&, n] {
            for (std::size_t i = n; i < probes.size(); i += senders.size()) {
                ids[i] = session.synthesize_async(i % 2 ? "A.[pause:1ms]B." : "Plain.", probes[i].callbacks());
            }
        });
    }
    for (auto& sender : senders) sender.join();
    CHECK(std::set<RequestId>(ids.begin(), ids.end()).size() == ids.size());
    for (std::size_t i = 0; i < probes.size(); ++i) {
        CHECK(ids[i]);
        probes[i].wait();
        CHECK(probes[i].pcm_id == ids[i] && probes[i].cursor == (i % 2 ? 28 : 2));
    }
    session.stop();
    client.stop();
}

void test_cancel_failure_and_shutdown() {
    QwenTtsClient client;
    auto transport = std::make_unique<FixtureTransport>();
    auto* peer = transport.get();
    CHECK(client.start(std::move(transport)));
    SpeechSession session(client);
    Probe cancelled;
    auto cb = cancelled.callbacks();
    cb.on_audio = [&, record = cb.on_audio](const PcmChunk& chunk) {
        record(chunk);
        CHECK(session.cancel(chunk.request_id));
        CHECK(!session.cancel(chunk.request_id));
    };
    CHECK(session.synthesize_async("Hold.[pause]Never!", cb));
    cancelled.wait(RenderStatus::Cancelled);

    Probe retry;
    const auto retry_id = session.synthesize_async("Retry.[pause:1ms]OK.", retry.callbacks());
    CHECK(retry_id > cancelled.pcm_id);
    retry.wait();
    CHECK(retry.pcm_id == retry_id && retry.cursor == 28 && retry.timed == 28);
    CHECK(retry.prepared.size() == 2 && cancelled.terminals == 1);

    Probe failed;
    const auto id = session.synthesize_async("OK.[pause:1ms]Fail", failed.callbacks());
    CHECK(id);
    failed.wait(RenderStatus::Failed);
    CHECK(failed.error.request_id == id && failed.error.code == "injected");
    CHECK(failed.cursor == 26 && failed.prepared.size() == 2);
    CHECK(client.late_audio_after_terminal_count() >= 1);

    // Preserve the actual outcome, even when a completed child emitted no audio.
    for (const auto& text : {"Empty", "Fail", "Stopped"}) {
        Probe probe;
        SpeechOptions trace;
        RequestId child = 0;
        int observations = 0;
        trace.stream.on_step = [&](const SpeechStepEvent& step) {
            ++observations;
            if (step.state == SpeechStepState::Admitted) {
                child = step.child_id;
                CHECK(!step.completion && !step.error);
            } else if (step.source.text == "Empty") {
                CHECK(step.state == SpeechStepState::Completed && step.completion);
                CHECK(step.completion->execution_outcome == "natural_eos");
            } else if (step.source.text == "Fail") {
                CHECK(step.state == SpeechStepState::Failed && step.error);
                CHECK(step.error->request_id == child && step.error->code == "injected");
            } else CHECK(step.state == SpeechStepState::Cancelled);
            CHECK(step.child_id == child);
        };
        const auto parent = session.synthesize_async(std::string(text) + "[pause]", probe.callbacks(), trace);
        CHECK(parent);
        const bool stopped = std::string(text) == "Stopped";
        probe.wait(stopped ? RenderStatus::Cancelled : RenderStatus::Failed);
        CHECK(parent != child && observations == 2 && probe.prepared.size() == 1 && !probe.cursor);
        CHECK(stopped || probe.error.request_id == parent);
    }

    Probe expired;
    SpeechOptions options;
    options.deadline = std::chrono::steady_clock::now();
    CHECK(session.synthesize_async("[pause]Never!", expired.callbacks(), options));
    expired.wait(RenderStatus::Failed);
    CHECK(!expired.cursor && expired.error.code == "composition_timeout");

    Probe thrown, recovery;
    cb = thrown.callbacks();
    cb.on_audio = [](const PcmChunk&) { throw std::runtime_error("callback"); };
    cb.on_error = [&](const TtsError& error) {
        CHECK(error.code == "composition_exception");
        thrown.end(RenderStatus::Failed);
        throw std::runtime_error("terminal");
    };
    CHECK(session.synthesize_async("[pause]Never!", cb));
    thrown.wait(RenderStatus::Failed);
    CHECK(session.synthesize_async("[pause:1ms]", recovery.callbacks()));
    recovery.wait();
    CHECK(recovery.cursor == 24);

    Probe active, pending;
    std::promise<void> early;
    cb = active.callbacks();
    cb.on_audio = [&, record = cb.on_audio](const PcmChunk& chunk) {
        record(chunk);
        early.set_value();
    };
    CHECK(session.synthesize_async("Hold.[pause]Never!", cb));
    CHECK(early.get_future().wait_for(3s) == std::future_status::ready);
    CHECK(session.synthesize_async("Never![pause]", pending.callbacks()));
    std::atomic<int> drained{0};
    TtsCallbacks queued;
    queued.on_cancelled = [&] { ++drained; };
    // The limit counts both the active job and pending plans.
    for (int i = 0; i < 62; ++i) CHECK(session.synthesize_async("Never![pause]", queued));
    CHECK(!session.synthesize_async("Never![pause]", queued));
    session.stop();
    CHECK(drained == 62);
    session.stop();
    active.wait(RenderStatus::Cancelled);
    pending.wait(RenderStatus::Cancelled);
    CHECK(!session.synthesize_async("Closed", {}));
    for (const auto& r : peer->requests()) CHECK(r.text != "Never!");
    CHECK(client.is_running());
    client.stop();
}

#ifdef QWEN_TTS_BRIDGE_HAS_WINMM
void test_playback_epoch() {
    using namespace qwen_tts_bridge::playback;
    QwenTtsClient client;
    CHECK(client.start(std::make_unique<FixtureTransport>()));
    SpeechSession session(client);
    WaveOutPlayer player(PlaybackSinkMode::Mock);
    const auto epoch = player.playback_epoch();
    Probe cancelled;
    auto cb = cancelled.callbacks();
    cb.on_audio = [&, record = cb.on_audio](const PcmChunk& chunk) {
        record(chunk);
        player.enqueue(epoch, chunk);
        CHECK(player.buffered_chunk_count_for_test() == 1);
        CHECK(session.cancel(chunk.request_id));
    };
    cb.on_cancelled = [&] {
        CHECK(player.reset() != epoch);
        cancelled.end(RenderStatus::Cancelled);
    };
    CHECK(session.synthesize_async("[pause:400ms]Never!", cb));
    cancelled.wait(RenderStatus::Cancelled);
    CHECK(player.buffered_chunk_count_for_test() == 0);
    session.stop();
    client.stop();
}
#endif

} // namespace

int main() {
    test_routes();
    test_local_audio_markers();
    test_russian_routes(false);
#ifdef QWEN_TTS_BRIDGE_HAS_TTS_FRONT
    test_russian_routes(true);
#endif
    test_snapshot_and_ordering();
    test_ids_and_reentrancy();
    test_concurrent_submission();
    test_cancel_failure_and_shutdown();
#ifdef QWEN_TTS_BRIDGE_HAS_WINMM
    test_playback_epoch();
#endif
}
