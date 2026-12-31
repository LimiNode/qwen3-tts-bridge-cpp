#include <qwen_tts_bridge/integration/speech_animation/playback_animation_runtime.hpp>

#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

#define CHECK(expr)                                                            \
    do {                                                                       \
        if (!(expr)) {                                                         \
            std::cerr << "CHECK failed: " #expr << " at " << __FILE__ << ':' \
                      << __LINE__ << '\n';                                     \
            std::exit(EXIT_FAILURE);                                           \
        }                                                                        \
    } while (false)

namespace {

using qwen_tts_bridge::AudioFormat;
using qwen_tts_bridge::PcmChunk;
using qwen_tts_bridge::TtsCallbacks;
using qwen_tts_bridge::speech_animation::PlaybackAnimationRuntime;
using speech_animation::integration::PlaybackCursorSnapshot;
using speech_animation::integration::PlaybackSelectionStatus;
using speech_animation::integration::PipelineConfig;

PcmChunk pcm_chunk(std::uint64_t request_id, std::uint64_t first_sample) {
    PcmChunk chunk;
    chunk.request_id = request_id;
    chunk.format = AudioFormat{"s16le", 24000, 1};
    chunk.first_sample = first_sample;
    chunk.sample_count = 2400;
    chunk.bytes.resize(chunk.sample_count * sizeof(std::int16_t));
    for (std::uint32_t index = 0; index < chunk.sample_count; ++index) {
        const auto sample = static_cast<std::int16_t>(
            (index / 120) % 2 == 0 ? 12000 : 24000);
        chunk.bytes[index * 2] = static_cast<std::byte>(sample & 0xff);
        chunk.bytes[index * 2 + 1] =
            static_cast<std::byte>((sample >> 8) & 0xff);
    }
    return chunk;
}

void test_initialized_idle_epoch_is_fenced_before_first_request() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 1;
    snapshot.request_id = 0;
    snapshot.sample_rate = 24000;
    snapshot.position_available = true;
    std::vector<PlaybackAnimationRuntime::Selection> selections;

    PlaybackAnimationRuntime runtime(
        [&snapshot] { return snapshot; },
        [&selections](const PlaybackAnimationRuntime::Selection& selection) {
            selections.push_back(selection);
        });
    runtime.initialize_epoch(1);

    const auto idle = runtime.tick();
    CHECK(idle.status != PlaybackSelectionStatus::StaleEpoch);
    CHECK(idle.status != PlaybackSelectionStatus::Selected);
    CHECK(selections.size() == 1);
    CHECK(selections.front().status != PlaybackSelectionStatus::StaleEpoch);
    CHECK(selections.front().status != PlaybackSelectionStatus::Selected);

    snapshot.request_id = 17;
    const auto generation = runtime.begin(1, 17, 24000);
    CHECK(runtime.push_audio(1, generation, pcm_chunk(17, 0)));
    CHECK(runtime.tick().status == PlaybackSelectionStatus::Selected);
}

void test_selection_uses_sample_cursor_and_resets_stale_epoch() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 3;
    snapshot.request_id = 17;
    snapshot.sample_rate = 24000;
    snapshot.position_available = true;

    PlaybackAnimationRuntime runtime([&snapshot] { return snapshot; });
    const auto generation = runtime.begin(3, 17, 24000);

    auto callbacks = runtime.make_callbacks({}, false);
    callbacks.on_audio(pcm_chunk(17, 0));
    CHECK(runtime.push_audio(3, generation, pcm_chunk(17, 0)));
    const auto first = runtime.tick();
    CHECK(first.status == PlaybackSelectionStatus::Selected);
    CHECK(first.request_id == 17);
    CHECK(first.sample_rate == 24000);
    CHECK(first.cue_sample_count != 0);

    snapshot.utterance_sample = first.cue_first_sample + first.cue_sample_count - 1;
    const auto later = runtime.tick();
    CHECK(later.status == PlaybackSelectionStatus::Selected);
    CHECK(later.cursor_sample == snapshot.utterance_sample);

    callbacks.on_completed();
}

void test_degradation_is_reported_without_rewriting_playback() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 4;
    snapshot.request_id = 31;
    snapshot.sample_rate = 24000;
    snapshot.position_available = true;
    std::vector<std::string> diagnostics;
    PipelineConfig config;
    config.queue_capacity = 1;
    PlaybackAnimationRuntime runtime(
        [&snapshot] { return snapshot; },
        {},
        [&diagnostics](const PlaybackAnimationRuntime::AdapterDiagnostic& diagnostic) {
            diagnostics.push_back(diagnostic.code);
        },
        config);
    const auto generation = runtime.begin(4, 31, 24000);
    CHECK(runtime.push_audio(4, generation, pcm_chunk(31, 0)));
    CHECK(runtime.push_audio(4, generation, pcm_chunk(31, 2400)));
    CHECK(diagnostics.size() == 1);
    CHECK(diagnostics.front() == "speech_animation_queue_full");
}

void test_bounded_cue_overflow_degrades_to_neutral_once() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 5;
    snapshot.request_id = 32;
    snapshot.sample_rate = 24000;
    snapshot.position_available = false;
    std::vector<std::string> diagnostics;
    PlaybackAnimationRuntime runtime(
        [&snapshot] { return snapshot; },
        {},
        [&diagnostics](const PlaybackAnimationRuntime::AdapterDiagnostic& diagnostic) {
            diagnostics.push_back(diagnostic.code);
        });
    const auto generation = runtime.begin(5, 32, 24000);
    for (std::uint64_t index = 0; index < 4097; ++index) {
        CHECK(runtime.push_audio(5, generation, pcm_chunk(32, index * 2400)));
        static_cast<void>(runtime.tick());
    }
    CHECK(diagnostics.size() == 1);
    CHECK(diagnostics.front() == "speech_animation_cue_history_overflow");
    snapshot.position_available = true;
    CHECK(runtime.tick().status == PlaybackSelectionStatus::StaleRequest);
}

void test_stale_audio_is_rejected_after_epoch_change() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 10;
    snapshot.request_id = 42;
    snapshot.sample_rate = 24000;
    snapshot.position_available = true;
    std::vector<std::string> diagnostics;
    PlaybackAnimationRuntime runtime(
        [&snapshot] { return snapshot; },
        {},
        [&diagnostics](const PlaybackAnimationRuntime::AdapterDiagnostic& diagnostic) {
            diagnostics.push_back(diagnostic.code);
        });
    const auto old_generation = runtime.begin(10, 42, 24000);
    CHECK(runtime.push_audio(10, old_generation, pcm_chunk(42, 0)));
    runtime.invalidate(11);
    const auto new_generation = runtime.begin(11, 43, 24000);
    CHECK(!runtime.push_audio(10, old_generation, pcm_chunk(42, 8)));
    CHECK(!runtime.push_audio(11, old_generation, pcm_chunk(43, 0)));
    CHECK(runtime.push_audio(11, new_generation, pcm_chunk(43, 0)));
    CHECK(diagnostics.empty());
}

void test_late_callbacks_do_not_keep_the_runtime_alive() {
    std::weak_ptr<int> lifetime;
    std::size_t diagnostics = 0;
    std::size_t forwarded = 0;
    TtsCallbacks retained;
    {
        const auto owner = std::make_shared<int>(0);
        lifetime = owner;
        PlaybackAnimationRuntime runtime(
            [owner] { return PlaybackCursorSnapshot{}; },
            {},
            [&](const auto&) { ++diagnostics; });
        runtime.begin(1, 42, 24000);
        TtsCallbacks downstream;
        downstream.on_audio = [&](const PcmChunk&) { ++forwarded; };
        retained = runtime.make_callbacks(downstream);
    }
    CHECK(lifetime.expired());
    auto invalid = pcm_chunk(42, 0);
    invalid.format.channels = 2;
    retained.on_audio(invalid);
    CHECK(forwarded == 1);
    CHECK(diagnostics == 0);
}

void test_unavailable_and_stale_snapshots_are_neutral() {
    PlaybackCursorSnapshot snapshot;
    snapshot.playback_epoch = 8;
    snapshot.request_id = 21;
    snapshot.sample_rate = 24000;

    PlaybackAnimationRuntime runtime([&snapshot] { return snapshot; });
    runtime.begin(8, 21, 24000);
    auto callbacks = runtime.make_callbacks();
    callbacks.on_audio(pcm_chunk(21, 0));

    snapshot.position_available = false;
    CHECK(runtime.tick().status == PlaybackSelectionStatus::CursorUnavailable);

    snapshot.position_available = true;
    snapshot.playback_epoch = 7;
    CHECK(runtime.tick().status == PlaybackSelectionStatus::StaleEpoch);

    runtime.invalidate(9);
    snapshot.playback_epoch = 9;
    snapshot.request_id = 21;
    CHECK(runtime.tick().status == PlaybackSelectionStatus::StaleRequest);
}

} // namespace

int main() {
    test_initialized_idle_epoch_is_fenced_before_first_request();
    test_selection_uses_sample_cursor_and_resets_stale_epoch();
    test_degradation_is_reported_without_rewriting_playback();
    test_bounded_cue_overflow_degrades_to_neutral_once();
    test_stale_audio_is_rejected_after_epoch_change();
    test_late_callbacks_do_not_keep_the_runtime_alive();
    test_unavailable_and_stale_snapshots_are_neutral();
    return EXIT_SUCCESS;
}
