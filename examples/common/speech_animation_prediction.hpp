#pragma once

#include <speech_animation/predictive.hpp>
#include <speech_animation/integration.hpp>
#include <nlohmann/json.hpp>

#include <cstdint>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace qwen_tts_examples {

class SpeechAnimationPrediction {
public:
    explicit SpeechAnimationPrediction(std::uint32_t sample_rate)
        : rate_(sample_rate), planner_({sample_rate * 75U / 1000U, max_units}) {}

    void begin(std::uint64_t request, std::string_view pronunciation) {
        const auto units = spelling_units(pronunciation);
        if (units.empty()) return;
        planner_.begin(request, rate_, 0,
                       speech_animation::PronunciationVisemeMapper::map_sequence(units));
        request_ = request;
    }

    template<class Send>
    void observe(const speech_animation::integration::SpeechAnimationReceipt& hop, const Send& send) {
        if (request_ == 0) return;
#ifdef SPEECH_ANIMATION_HAS_ACOUSTIC_HOPS
        if (const auto cue = planner_.observe_acoustic_hop(request_, hop.output_first_sample,
                hop.output_sample_count, hop.activity, hop.raw_rms)) publish(*cue, send);
#else
        // The older pinned core offers only nominal duration priors.
        for (const auto& cue : planner_.observe_samples(request_, hop.output_first_sample, hop.output_sample_count))
            publish(cue, send);
#endif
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

    static char ascii_lower(char c) {
        return c >= 'A' && c <= 'Z' ? static_cast<char>(c + 'a' - 'A') : c;
    }

    static std::vector<speech_animation::PronunciationUnit> spelling_units(std::string_view text) {
        // shortcut: tts-front prepares spelling and stress, without a phoneme stream.
        // Replace these low-confidence EN/RU approximations when a G2P provider is available.
        std::vector<speech_animation::PronunciationUnit> units;
        for (std::size_t i = 0; i < text.size();) {
            if (units.size() == max_units) return {};
            const auto first = static_cast<unsigned char>(text[i++]);
            if (first < 0x80) {
                const char letter = ascii_lower(static_cast<char>(first));
                if (letter >= 'a' && letter <= 'z') {
                    std::string symbol(1, letter);
                    const char next = i < text.size() ? ascii_lower(text[i]) : '\0';
                    if (letter == 'e' && (next == 'e' || next == 'a')) {
                        symbol = "iy";
                        ++i;
                    }
                    else if (letter == 'o' && (next == 'o' || next == 'w')) {
                        symbol = next == 'o' ? "uw" : "ow";
                        ++i;
                    }
                    else if (letter == 'o' && next == 'u' && i > 1 &&
                             ascii_lower(text[i - 2]) == 'y') {
                        symbol = "uw";
                        ++i;
                    }
                    const bool vowel = std::string_view("aeiou").find(letter) != std::string_view::npos;
                    units.push_back({std::move(symbol), 0.55F, vowel ? 1.25F : 0.65F});
                }
                else if (!units.empty() && (letter == ' ' || letter == ',' || letter == '.' ||
                         letter == '!' || letter == '?' || letter == ':' || letter == ';')) {
                    const bool strong = letter == '.' || letter == '!' || letter == '?' || letter == ';';
                    const bool separator = units.back().symbol == "pau" || units.back().symbol == "sp";
                    if (!separator)
                        units.push_back({strong ? "pau" : "sp", 0.65F, letter == ' ' ? 0.35F : 0.8F});
                    else if (strong)
                        units.back() = {"pau", 0.65F, 0.8F};
                }
                continue;
            }

            if ((first != 0xD0 && first != 0xD1) || i >= text.size()) continue;
            const auto second = static_cast<unsigned char>(text[i]);
            if (second < 0x80 || second >= 0xC0) continue;
            ++i;
            unsigned code = ((first & 0x1F) << 6) | (second & 0x3F);
            if (code >= 0x410 && code <= 0x42F) code += 0x20;
            if (code == 0x401) code = 0x451;
            if ((code < 0x430 || code > 0x44F) && code != 0x451) continue;
            if (code == 0x44A || code == 0x44C) continue;
            std::string symbol{
                static_cast<char>(0xC0 | (code >> 6)),
                static_cast<char>(0x80 | (code & 0x3F)),
            };
            switch (code) {
            case 0x431: symbol = "b"; break;
            case 0x432: symbol = "v"; break;
            case 0x43C: symbol = "m"; break;
            case 0x43F: symbol = "p"; break;
            case 0x444: symbol = "f"; break;
            }
            speech_animation::PronunciationUnit unit{std::move(symbol), 0.65F, 0.7F};
            const auto value = speech_animation::PronunciationVisemeMapper::map(unit).estimate.value;
            if (value != speech_animation::Viseme::Neutral &&
                value != speech_animation::Viseme::Closed && value != speech_animation::Viseme::FV)
                unit.duration_weight = 1.3F;
            units.push_back(std::move(unit));
        }
        return units;
    }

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
