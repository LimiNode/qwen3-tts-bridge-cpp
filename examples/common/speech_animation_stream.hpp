#pragma once

#include <qwen_tts_bridge/client.hpp>
#include <nlohmann/json.hpp>

#include <array>
#include <atomic>
#include <cstddef>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <poll.h>
#include <unistd.h>
#endif

namespace qwen_tts_examples {

// One producer callback and one stdout writer. Full fails the stream explicitly.
class SpeechAnimationStream {
public:
    void enqueue(const qwen_tts_bridge::PcmChunk& chunk) {
        if (failed()) return;
        const auto index = write_.load(std::memory_order_relaxed);
        if (index - read_.load(std::memory_order_acquire) == slots_.size() ||
            chunk.bytes.empty() || chunk.bytes.size() > 256 * 1024 ||
            chunk.bytes.size() != 2ULL * chunk.sample_count ||
            chunk.format.channels != 1 || chunk.format.sample_format != "s16le") {
            failed_.store(true, std::memory_order_release);
            return;
        }
        try {
            slots_[index % slots_.size()] = chunk;
        }
        catch (...) {
            failed_.store(true, std::memory_order_release);
            return;
        }
        write_.store(index + 1, std::memory_order_release);
    }

    void write_pending() {
        auto index = read_.load(std::memory_order_relaxed);
        const auto end = write_.load(std::memory_order_acquire);
        while (index != end && !failed()) {
            const auto& chunk = slots_[index % slots_.size()];
            send({{"kind", "pcm"}, {"request_id", chunk.request_id},
                {"first_sample", chunk.first_sample}, {"sample_count", chunk.sample_count},
                {"sample_rate", chunk.format.sample_rate},
                {"pcm_s16le_base64", encode(chunk.bytes)}});
            read_.store(++index, std::memory_order_release);
        }
    }

    void send(const nlohmann::json& record) {
        std::cout << record.dump() << '\n' << std::flush;
        if (!std::cout)
            failed_.store(true, std::memory_order_release);
    }

    bool failed() const { return failed_.load(std::memory_order_acquire); }

    bool poll_cancel() {
        char bytes[64];
#if defined(_WIN32)
        const auto input = GetStdHandle(STD_INPUT_HANDLE);
        DWORD available = 0;
        DWORD count = 0;
        if (!PeekNamedPipe(input, nullptr, 0, nullptr, &available, nullptr) ||
            available == 0 ||
            !ReadFile(input, bytes, available < sizeof(bytes) ? available : sizeof(bytes),
                      &count, nullptr)) return false;
#else
        pollfd input{STDIN_FILENO, POLLIN, 0};
        if (poll(&input, 1, 0) != 1 || !(input.revents & POLLIN)) return false;
        const auto count = read(STDIN_FILENO, bytes, sizeof(bytes));
        if (count <= 0) return false;
#endif
        constexpr std::string_view command = "cancel\n";
        for (std::size_t i = 0; i < static_cast<std::size_t>(count); ++i) {
            if (bytes[i] == '\r' && matched_ == command.size() - 1) continue;
            if (bytes[i] == command[matched_]) {
                if (++matched_ == command.size()) return true;
            }
            else {
                matched_ = bytes[i] == command[0] ? 1 : 0;
            }
        }
        return false;
    }

private:
    static std::string encode(const std::vector<std::byte>& bytes) {
        constexpr char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        std::string encoded;
        encoded.reserve((bytes.size() + 2) / 3 * 4);
        for (std::size_t i = 0; i < bytes.size(); i += 3) {
            const unsigned a = std::to_integer<unsigned>(bytes[i]);
            const unsigned b = i + 1 < bytes.size() ? std::to_integer<unsigned>(bytes[i + 1]) : 0;
            const unsigned c = i + 2 < bytes.size() ? std::to_integer<unsigned>(bytes[i + 2]) : 0;
            encoded.push_back(alphabet[a >> 2]);
            encoded.push_back(alphabet[((a & 3) << 4) | (b >> 4)]);
            encoded.push_back(i + 1 < bytes.size() ? alphabet[((b & 15) << 2) | (c >> 6)] : '=');
            encoded.push_back(i + 2 < bytes.size() ? alphabet[c & 63] : '=');
        }
        return encoded;
    }

    std::array<qwen_tts_bridge::PcmChunk, 32> slots_;
    std::atomic<std::size_t> write_{0};
    std::atomic<std::size_t> read_{0};
    std::atomic<bool> failed_{false};
    std::size_t matched_ = 0;
};

class SpeechAnimationSessionInput {
public:
    std::optional<nlohmann::json> poll_command() {
        auto newline = pending_.find('\n');
        if (newline == std::string::npos && !closed_) {
            char bytes[4096];
#if defined(_WIN32)
            const auto input = GetStdHandle(STD_INPUT_HANDLE);
            DWORD available = 0;
            DWORD count = 0;
            if (!PeekNamedPipe(input, nullptr, 0, nullptr, &available, nullptr)) {
                closed_ = true;
            }
            else if (available != 0 && !ReadFile(input, bytes,
                available < sizeof(bytes) ? available : sizeof(bytes), &count, nullptr)) {
                closed_ = true;
            }
#else
            pollfd input{STDIN_FILENO, POLLIN, 0};
            std::ptrdiff_t count = 0;
            if (poll(&input, 1, 0) == 1 && (input.revents & (POLLIN | POLLHUP | POLLERR))) {
                const auto result = read(STDIN_FILENO, bytes, sizeof(bytes));
                if (result <= 0) closed_ = true;
                else count = result;
            }
#endif
            pending_.append(bytes, static_cast<std::size_t>(count));
            newline = pending_.find('\n');
        }
        constexpr std::size_t max_command_bytes = 64 * 1024;
        if (newline == std::string::npos) {
            if (pending_.size() > max_command_bytes) {
                throw std::runtime_error("session command exceeds 64 KiB");
            }
            return std::nullopt;
        }
        if (newline > max_command_bytes) {
            throw std::runtime_error("session command exceeds 64 KiB");
        }
        auto command = nlohmann::json::parse(pending_.begin(),
            pending_.begin() + static_cast<std::ptrdiff_t>(newline), nullptr, false);
        pending_.erase(0, newline + 1);
        return command;
    }

    bool closed() const { return closed_; }

private:
    std::string pending_;
    bool closed_ = false;
};
} // namespace qwen_tts_examples
