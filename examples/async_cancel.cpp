/// Demonstrates request-ID cancellation while the worker remains alive.
#include <qwen_tts_bridge/client.hpp>

#include <chrono>
#include <future>
#include <iostream>
#include <memory>
#include <string>
#include <utility>
#include <vector>

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: async_cancel <worker-executable> [--worker-arg <arg>]...\n";
        return 2;
    }
    std::vector<std::string> worker_arguments;
    for (int index = 2; index < argc; ++index) {
        const std::string argument = argv[index];
        if (argument == "--worker-arg" && index + 1 < argc) {
            worker_arguments.emplace_back(argv[++index]);
        }
        else {
            std::cerr << "unknown or incomplete option: " << argument << "\n";
            return 2;
        }
    }
    qwen_tts_bridge::QwenTtsClient client;
    qwen_tts_bridge::StdIoTransportOptions transport;
    transport.arguments.emplace_back(argv[1]);
    transport.arguments.insert(
        transport.arguments.end(), worker_arguments.begin(), worker_arguments.end());
    if (!client.start(transport)) {
        return 1;
    }
    enum class Outcome { Completed, Cancelled, Failed };
    using namespace std::chrono_literals;
    const auto done = std::make_shared<std::promise<Outcome>>();
    auto result = done->get_future();
    qwen_tts_bridge::TtsCallbacks callbacks;
    callbacks.on_cancelled = [done] { done->set_value(Outcome::Cancelled); };
    callbacks.on_completed = [done] { done->set_value(Outcome::Completed); };
    callbacks.on_error = [done](const qwen_tts_bridge::TtsError& error) {
        std::cerr << error.code << ": " << error.message << "\n";
        done->set_value(Outcome::Failed);
    };
    qwen_tts_bridge::TtsRequest request;
    request.text = "This request is intentionally cancelled.";
    const auto request_id = client.synthesize_async(std::move(request), std::move(callbacks));
    if (request_id == 0) {
        std::cerr << "request was not admitted\n";
        client.stop();
        return 1;
    }
    // A request can finish before or during cancel(). Observe its actual outcome.
    if (result.wait_for(100ms) != std::future_status::ready && !client.cancel(request_id)) {
        std::cerr << "cancel not admitted, waiting for terminal event\n";
    }
    if (result.wait_for(5s) != std::future_status::ready) {
        std::cerr << "terminal timeout\n";
        client.stop();
        return 1;
    }
    const auto status = result.get();
    client.stop();
    if (status == Outcome::Failed) return 1;
    if (status == Outcome::Completed) {
        std::cout << "request completed before cancellation took effect\n";
        return 0;
    }
    std::cout << "request cancelled\n";
    return 0;
}
