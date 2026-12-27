#pragma once

#include <cstddef>
#include <cstdint>

namespace qwen_tts_bridge::composition::detail {

inline constexpr std::size_t kMaxTextBytes = 65536;
inline constexpr std::size_t kMaxSteps = 256;
inline constexpr std::uint32_t kFramesPerMs = 24;
inline constexpr std::uint32_t kMaxPauseMs = 10000;
inline constexpr std::uint64_t kMaxInsertedFrames = kFramesPerMs * 120000ull;
inline constexpr std::uint64_t kMaxOutputFrames = kFramesPerMs * 600000ull;
inline constexpr std::size_t kBytesPerFrame = 2;
inline constexpr std::uint32_t kChunkFrames = kFramesPerMs * 20;

} // namespace qwen_tts_bridge::composition::detail
