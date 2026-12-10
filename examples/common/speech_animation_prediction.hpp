#pragma once

#include <speech_animation/predictive.hpp>
#include <speech_animation/spelling.hpp>
#include <speech_animation/integration.hpp>
#include <nlohmann/json.hpp>

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace qwen_tts_examples {

class SpeechAnimationPrediction {
public:
    explicit SpeechAnimationPrediction(std::uint32_t sample_rate)
        : rate_(sample_rate), planner_({sample_rate * 75U / 1000U, max_units}) {}

    void begin(std::uint64_t request, std::string_view pronunciation) {
        const auto units = speech_animation::pronunciation_from_spelling(pronunciation, max_units);
        if (units.empty()) return;
        planner_.begin(request, rate_, 0,
                       speech_animation::PronunciationVisemeMapper::map_sequence(units));
        request_ = request;
    }

    template<class Send>
    void observe(const speech_animation::integration::SpeechAnimationReceipt& hop, const Send& send) {
        if (request_ == 0) return;
        if (const auto cue = planner_.observe_acoustic_hop(request_, hop.output_first_sample,
                hop.output_sample_count, hop.activity, hop.raw_rms)) publish(*cue, send);
    }

    template<class Send>
    void complete(const Send& send) {
        if (request_ != 0) {
            for (const auto& cue : planner_.complete(request_)) publish(cue, send);
        }
    }

    void cancel() {
        if (request_ != 0) planner_.cancel(request_);
    }

private:
    static constexpr std::size_t max_units = 4096;

    static const char* label(speech_animation::Viseme value) {
        using speech_animation::Viseme;
        switch (value) {
        case Viseme::A: return "A";
        case Viseme::I: return "I";
        case Viseme::U: return "U";
        case Viseme::E: return "E";
        case Viseme::O: return "O";
        case Viseme::Closed: return "Closed";
        case Viseme::FV: return "FV";
        default: return "Neutral";
        }
    }

    template<class Send>
    void publish(const speech_animation::PredictedVisemeCue& cue, const Send& send) {
        if (cue.estimate.value == speech_animation::Viseme::Neutral) return;
        send(nlohmann::json{
            {"kind", "viseme"}, {"request_id", request_}, {"sample_rate", rate_},
            {"output_first_sample", cue.sample_begin}, {"output_sample_count", cue.sample_count},
            {"viseme", label(cue.estimate.value)}, {"confidence", cue.estimate.confidence},
            {"evidence", "predicted_pronunciation"}
        });
    }

    std::uint32_t rate_;
    std::uint64_t request_ = 0;
    speech_animation::OnlinePredictiveVisemePlanner planner_;
};
} // namespace qwen_tts_examples
