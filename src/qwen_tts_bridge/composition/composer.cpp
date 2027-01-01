#include <qwen_tts_bridge/composition.hpp>

#include "limits.hpp"

#include <algorithm>
#include <charconv>
#include <cstring>
#include <fstream>
#include <random>
#include <stdexcept>
#include <system_error>
#include <utility>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace qwen_tts_bridge::composition {
namespace {
namespace fs = std::filesystem;
using namespace detail;
constexpr std::size_t kMaxFiles = 128;
constexpr std::size_t kMaxFileBytes = 8u * 1024u * 1024u;
constexpr std::size_t kMaxLibraryBytes = 64u * 1024u * 1024u;

void require(bool ok, const char* message) {
    if (!ok) throw std::invalid_argument(message);
}

// Decode only for boundary/whitespace checks. Speech keeps its original bytes.
std::uint32_t take_codepoint(const std::string& value, std::size_t& pos) {
    const auto first = static_cast<unsigned char>(value[pos++]);
    if (first < 0x80) return first;
    require(first >= 0xC2 && first <= 0xF4, "invalid UTF-8");
    const auto continuations = first < 0xE0 ? 1u : first < 0xF0 ? 2u : 3u;
    std::uint32_t cp = first & (0x7Fu >> (continuations + 1));
    require(value.size() - pos >= continuations, "truncated UTF-8");
    for (unsigned i = 0; i < continuations; ++i) {
        const auto next = static_cast<unsigned char>(value[pos++]);
        require((next & 0xC0u) == 0x80u, "invalid UTF-8 continuation");
        cp = (cp << 6u) | (next & 0x3Fu);
    }
    require((continuations != 2 || cp >= 0x800) &&
            (continuations != 3 || (cp >= 0x10000 && cp <= 0x10FFFF)) &&
            !(cp >= 0xD800 && cp <= 0xDFFF), "invalid UTF-8 scalar");
    return cp;
}

bool whitespace(std::uint32_t cp) {
    return (cp >= 9 && cp <= 13) || cp == ' ' || cp == 0x85 || cp == 0xA0 ||
           cp == 0x1680 || (cp >= 0x2000 && cp <= 0x200A) || cp == 0x2028 ||
           cp == 0x2029 || cp == 0x202F || cp == 0x205F || cp == 0x3000;
}

bool word_like(std::uint32_t cp) {
    if (whitespace(cp)) return false;
    if (cp >= 0x80) {
        return cp != 0xAB && cp != 0xBB && cp != 0x2013 && cp != 0x2014 &&
               cp != 0x201C && cp != 0x201D && cp != 0x2026 && cp != 0x3001 && cp != 0x3002;
    }
    return (cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z') ||
           (cp >= '0' && cp <= '9') || cp == '_' || cp == '-' || cp == '\'';
}

bool valid_name(const std::string& value) {
    return !value.empty() && value.size() <= 48 &&
        value.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") == std::string::npos;
}
bool reserved(const std::string& value) {
    return value == "voice" || value == "pause" || value == "reset";
}
std::uint32_t parse_number(const std::string& value) {
    std::uint32_t result = 0;
    const auto parsed = std::from_chars(value.data(), value.data() + value.size(), result);
    require(parsed.ec == std::errc{} && parsed.ptr == value.data() + value.size() && result != 0,
            "expected a positive integer");
    return result;
}

fs::path trusted_path(const fs::path& path) {
    const auto absolute = fs::absolute(path).lexically_normal();
    for (auto part = absolute; !part.empty();) {
        require(!fs::is_symlink(fs::symlink_status(part)), "symlink in sound source");
#ifdef _WIN32
        const auto attrs = GetFileAttributesW(part.c_str());
        require(attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_REPARSE_POINT),
                "missing or reparse-point sound source");
#endif
        auto parent = part.parent_path();
        if (parent == part) break;
        part = std::move(parent);
    }
    return absolute;
}

bool is_wav(const fs::path& path) {
    auto ext = path.extension().u8string();
    for (char& ch : ext) if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    return ext == ".wav";
}
std::vector<fs::path> files_for(const SoundSource& source) {
    require(source.files.empty() != source.directory.empty(), "choose one file source");
    if (!source.directory.empty()) {
        const auto directory = trusted_path(source.directory);
        require(fs::is_directory(fs::symlink_status(directory)), "invalid directory");
        std::vector<fs::path> result;
        std::size_t seen = 0;
        for (const auto& entry : fs::directory_iterator(directory)) {
            require(++seen <= 1024, "directory too large");
            if (is_wav(entry.path())) {
                require(result.size() < kMaxFiles, "too many WAVs");
                result.push_back(entry.path());
            }
        }
        require(!result.empty(), "empty effect directory");
        std::sort(result.begin(), result.end(), [](const fs::path& left, const fs::path& right) {
            return left.filename().u8string() < right.filename().u8string();
        });
        return result;
    }
    require(source.files.size() <= kMaxFiles, "too many files");
    return source.files;
}
std::shared_ptr<const PcmBytes> load_clip(const fs::path& path, std::size_t& total) {
    require(is_wav(path) && fs::is_regular_file(fs::symlink_status(path)), "invalid WAV path");
    const auto size = fs::file_size(path);
    require(size >= 46 && size <= kMaxFileBytes && size <= kMaxLibraryBytes - total,
            "WAV or library size out of bounds");
    total += static_cast<std::size_t>(size);
    PcmBytes bytes(static_cast<std::size_t>(size));
    std::ifstream input(path, std::ios::binary);
    require(static_cast<bool>(input.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(size))) &&
            input.peek() == std::char_traits<char>::eof(), "incomplete or changed WAV");
    const auto eq = [&](std::size_t at, const char* text) { return std::memcmp(bytes.data() + at, text, 4) == 0; };
    const auto u16 = [&](std::size_t at) {
        return std::to_integer<std::uint32_t>(bytes[at]) |
            (std::to_integer<std::uint32_t>(bytes[at + 1]) << 8u);
    };
    const auto u32 = [&](std::size_t at) { return u16(at) | (u16(at + 2) << 16u); };
    require(eq(0, "RIFF") && eq(8, "WAVE") && u32(4) == size - 8, "invalid RIFF");
    bool format = false;
    std::shared_ptr<const PcmBytes> pcm;
    for (std::size_t at = 12; at < bytes.size();) {
        require(bytes.size() - at >= 8, "broken chunk header");
        const auto length = static_cast<std::size_t>(u32(at + 4));
        const auto start = at + 8;
        require(length <= bytes.size() - start, "broken chunk size");
        if (eq(at, "fmt ")) {
            require(!format && length >= 16 && u16(start) == 1 && u16(start + 2) == 1 &&
                    u32(start + 4) == 24000 && u32(start + 8) == 48000 &&
                    u16(start + 12) == 2 && u16(start + 14) == 16, "expected 24k mono PCM16");
            format = true;
        } else if (eq(at, "data")) {
            require(format && !pcm && length != 0 && length % kBytesPerFrame == 0,
                    "invalid data chunk");
            pcm = std::make_shared<const PcmBytes>(bytes.begin() + static_cast<std::ptrdiff_t>(start),
                                                   bytes.begin() + static_cast<std::ptrdiff_t>(start + length));
        }
        at = start + length + (length % 2);
        require(at <= bytes.size(), "missing chunk padding");
    }
    require(static_cast<bool>(pcm), "missing PCM");
    return pcm;
}
std::size_t choose(std::mt19937& rng, std::size_t count) {
    const std::uint64_t range = std::uint64_t{1} << 32u;
    const auto limit = range - range % count;
    std::uint64_t value = 0;
    do { value = rng(); } while (value >= limit);
    return static_cast<std::size_t>(value % count);
}
} // namespace

SpeechComposer::SpeechComposer(const ComposerOptions& options, std::set<std::string> ready_voice_ids)
    : enabled_(options.enabled), default_pause_ms_(options.default_pause_ms),
      ready_voice_ids_(std::move(ready_voice_ids)) {
    if (!enabled_) return;
    require(default_pause_ms_ >= 1 && default_pause_ms_ <= kMaxPauseMs, "invalid default pause");
    require(options.voice_tags.size() <= kMaxFiles && options.sound_tags.size() <= kMaxFiles, "too many tags");
    for (const auto& [name, voice] : options.voice_tags) {
        require(valid_name(name) && !reserved(name) && !voice.empty() && ready_voice_ids_.count(voice),
                "invalid tag or unprepared voice");
        voice_tags_.emplace(name, voice);
    }
    std::size_t total = 0, count = 0;
    for (const auto& [name, source] : options.sound_tags) {
        require(valid_name(name) && !reserved(name) && !voice_tags_.count(name), "tag collision");
        auto& clips = sound_tags_[name];
        for (const auto& file : files_for(source)) {
            require(++count <= kMaxFiles, "too many clips");
            const auto checked = trusted_path(file);
            clips.push_back({name, clips.size() + 1, checked, load_clip(checked, total)});
        }
    }
}

bool SpeechComposer::needs_parsing(const std::string& text) const noexcept {
    // A doubled closing bracket is also an escape in the existing grammar.
    return enabled_ && (text.find('[') != std::string::npos ||
                        text.find("]]") != std::string::npos);
}

Plan SpeechComposer::compile(const std::string& text, const std::string& base_voice,
                             std::uint32_t effect_seed) const {
    if (!enabled_) return {Speech{text, base_voice, 0, text.size()}};
    require(text.size() <= kMaxTextBytes && text.find('\0') == std::string::npos, "invalid source");
    require(base_voice.empty() || ready_voice_ids_.count(base_voice), "unprepared default voice");
    std::mt19937 rng(effect_seed);
    Plan plan;
    std::string voice = base_voice, pending;
    std::uint64_t inserted = 0;
    std::size_t tags = 0, begin = 0, end = 0;
    bool has_text = false, previous_word = false, split = false;
    const auto append = [&](Step step) {
        require(plan.size() < kMaxSteps && inserted <= kMaxInsertedFrames, "composition too long");
        plan.push_back(std::move(step));
    };
    const auto flush = [&]() {
        if (has_text) append(Speech{std::move(pending), voice, begin, end - begin});
        pending.clear();
        has_text = false;
        split = true;
    };
    const auto change_voice = [&](const std::string& next) {
        if (next != voice) {
            flush();
            voice = next;
        }
    };
    const auto accept_text = [&](std::uint32_t cp, std::size_t from, std::size_t to, bool escaped) {
        const bool current_word = word_like(cp);
        require(!split || !previous_word || !current_word, "tag splits a word");
        if (pending.empty()) begin = from;
        end = to;
        pending.append(text, from, escaped ? 1 : to - from);
        previous_word = current_word;
        has_text = has_text || !whitespace(cp);
        split = false;
    };
    for (std::size_t at = 0; at < text.size();) {
        if ((text[at] == '[' || text[at] == ']') && at + 1 < text.size() && text[at] == text[at + 1]) {
            accept_text(static_cast<unsigned char>(text[at]), at, at + 2, true);
            at += 2;
            continue;
        }
        if (text[at] != '[') {
            const auto from = at;
            const auto cp = take_codepoint(text, at);
            accept_text(cp, from, at, false);
            continue;
        }
        const auto close = text.find(']', at + 1);
        require(close != std::string::npos && close - at <= 80 && ++tags <= kMaxSteps, "invalid tag");
        const auto body = text.substr(at + 1, close - at - 1);
        const auto colon = body.find(':');
        const bool has_arg = colon != std::string::npos;
        const auto name = body.substr(0, colon);
        const auto value = has_arg ? body.substr(colon + 1) : std::string{};
        require(valid_name(name), "bad tag name");
        if (name == "reset") {
            require(!has_arg, "reset takes no argument");
            change_voice(base_voice);
        } else if (name == "voice" || voice_tags_.count(name)) {
            require((name == "voice") == has_arg, "bad voice syntax");
            const auto it = voice_tags_.find(has_arg ? value : name);
            require(it != voice_tags_.end(), "unknown voice alias");
            change_voice(it->second);
        } else if (name == "pause") {
            auto ms = default_pause_ms_;
            if (has_arg) {
                require(value.size() > 2 && value.compare(value.size() - 2, 2, "ms") == 0,
                        "use pause:Nms");
                ms = parse_number(value.substr(0, value.size() - 2));
            }
            require(ms <= kMaxPauseMs, "pause too long");
            const auto frames = kFramesPerMs * ms;
            flush();
            inserted += frames;
            append(Silence{frames});
        } else {
            const auto it = sound_tags_.find(name);
            require(it != sound_tags_.end(), "unknown effect");
            const auto index = has_arg ? parse_number(value) - 1u : choose(rng, it->second.size());
            require(index < it->second.size(), "bad track number");
            flush();
            const auto& clip = it->second[index];
            inserted += clip.pcm->size() / kBytesPerFrame;
            append(clip);
        }
        at = close + 1;
    }
    flush();
    require(!plan.empty(), "empty composition");
    return plan;
}

} // namespace qwen_tts_bridge::composition
