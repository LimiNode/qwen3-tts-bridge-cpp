#pragma once

/// \file qwen_tts_client.hpp
/// \brief Async public facade for a persistent Qwen TTS worker.

#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <exception>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "client_types.hpp"

namespace qwen_tts_bridge {

/// \struct QwenTtsClientOptions
/// \brief Runtime options for the public async client facade.
struct QwenTtsClientOptions {
    using TextPreparer = std::function<bool(
        const TtsRequest&,
        PreparedText&,
        TtsError&)>;

    /// \brief Options passed to the underlying worker session.
    WorkerSessionOptions session; ///< Options passed to the underlying worker session.

    /// \brief Maximum outbound control commands waiting for the writer thread.
    std::size_t max_outbound_commands = 4096u; ///< Bound for queued outbound commands.

    /// \brief Maximum dynamic payload bytes waiting in the outbound queue.
    std::size_t max_outbound_command_bytes = 16u * 1024u * 1024u; ///< Bound for queued outbound payload bytes.

    /// \brief Optional diagnostic hook for exceptions thrown by user callbacks.
    ///
    /// Exceptions thrown by this handler are ignored.
    std::function<void(std::exception_ptr)> on_callback_exception; ///< Optional callback-exception diagnostic hook.

    /// \brief Optional request text transformation performed before encoding.
    ///
    /// The callback receives the complete request and returns spoken UTF-8
    /// text.  It may be called concurrently for different requests and must
    /// not mutate the request or any shared state without its own
    /// synchronization.  Voice-clone reference_text is never passed through
    /// this hook.  Exceptions are reported to the request's on_error callback
    /// and the request is not submitted to the worker.
    std::function<std::string(const TtsRequest&)> text_preprocessor; ///< Optional backend-neutral text hook.

    /// \brief Optional structured text preparation hook.
    ///
    /// This hook has precedence over `text_preprocessor`. It may retain
    /// frontend diagnostics and semantic metadata in `PreparedText`. The
    /// callback must set `PreparedText::original_text` to `request.text` and
    /// return false with a populated error when preparation cannot proceed.
    /// It may be called concurrently for different requests.
    TextPreparer text_preparer; ///< Optional structured frontend hook.
};

/// \class QwenTtsClient
/// \brief Starts a persistent worker and exposes async synthesis requests.
///
/// `start()` may block while the worker process starts, loads the model, warms
/// up, and sends `ready`. `synthesize_async()` does not wait for inference or
/// audio generation; it assigns a request ID, stores callbacks, and enqueues an
/// outbound command for the client's writer thread.
///
/// Request submission and cancellation are synchronized internally. Lifecycle
/// calls such as `start()` and external `stop()` should be serialized by the
/// owner thread. `stop()` itself may also be called from request callbacks.
///
/// A zero ID means no request was admitted. Text preparation or validation
/// may already have called `on_error` synchronously; queue or session rejection
/// need not call it. Do not wait for a terminal callback after a zero return.
/// Each admitted request retains one callback set through its terminal event.
class QwenTtsClient final {
public:
    /// \brief Creates a stopped client.
    QwenTtsClient();

    /// \brief Stops the worker session if still running.
    ~QwenTtsClient() noexcept;

    QwenTtsClient(const QwenTtsClient&) = delete;
    QwenTtsClient& operator=(const QwenTtsClient&) = delete;

    /// \brief Starts the client using an already configured transport.
    /// \param transport Transport implementation used by the worker session.
    /// \param options Client and session options.
    /// \return True when the worker reached ready and client threads started.
    bool start(
        std::unique_ptr<ITransport> transport,
        QwenTtsClientOptions options = {});

    /// \brief Starts the client using stdio transport options.
    /// \param transport_options Worker process launch options.
    /// \param options Client and session options.
    /// \return True when the worker reached ready and client threads started.
    bool start(
        const StdIoTransportOptions& transport_options,
        QwenTtsClientOptions options = {});

    /// \brief Starts the client with a worker executable path.
    /// \param worker_executable Worker executable path.
    /// \return True when the worker reached ready and client threads started.
    bool start(const std::string& worker_executable);

    /// \brief Enqueues an async synthesis request.
    /// \param request Request data. If `request.id` is zero, a new ID is assigned.
    /// \param callbacks Request callback set.
    /// \return Non-zero request ID on enqueue success, or zero on local failure.
    RequestId synthesize_async(TtsRequest request, TtsCallbacks callbacks);

    /// \brief Applies the configured text preparation hook once.
    /// \param request Request whose spoken text should be prepared.
    /// \param prepared Receives the effective text and routing measurements.
    /// \param error Receives a client-side error when preparation fails.
    /// \return True when `prepared` is valid and non-empty.
    bool prepare_text(
        const TtsRequest& request,
        PreparedText& prepared,
        TtsError& error) const;

    /// \brief Prepare text once and preflight a future submission without allocating an ID.
    /// Checks the wire payload and static size limit, not current queue availability.
    /// Runs on the caller's thread, like prepare_text(). Submit with the prepared overload.
    [[nodiscard]] bool prepare_request(
        TtsRequest request, PreparedTtsRequest& prepared, TtsError& error) const;

    /// \brief Enqueues a request whose text was already prepared.
    ///
    /// This overload never invokes `text_preprocessor`; it sends
    /// `prepared_request.text.effective_text` exactly as supplied.
    /// \param prepared_request Request and one-time preparation result.
    /// \param callbacks Request callback set.
    /// \return Non-zero request ID on enqueue success, or zero on failure.
    RequestId synthesize_async(
        PreparedTtsRequest prepared_request,
        TtsCallbacks callbacks);

    /// \brief Enqueues an async synthesis request with default options.
    /// \param text Spoken UTF-8 text.
    /// \param callbacks Request callback set.
    /// \return Non-zero request ID on enqueue success, or zero on local failure.
    RequestId synthesize_async(
        const std::string& text,
        TtsCallbacks callbacks);

    /// \brief Allocate a local-only ID in this session's monotone sequence.
    /// Used for a parent utterance, never sent to QTB or reused for a child.
    /// Returns zero if stopped, unavailable or no ID would remain for a child.
    [[nodiscard]] RequestId reserve_local_id(RequestId requested_id = 0);

    /// \brief Enqueues cancellation for a locally active request.
    /// \param request_id Request to cancel.
    /// \return True when the request was known and cancel was queued.
    bool cancel(RequestId request_id);

    /// \brief Returns whether the client is running and ready for requests.
    bool is_running() const;

    /// \brief Returns the worker readiness payload after a successful start.
    /// \param ready Output readiness data, including advertised capabilities.
    /// \return True when the worker is running and has sent ready.
    bool ready_message(ReadyMessage& ready) const;

    /// \brief Returns voice identifiers advertised by the ready worker.
    ///
    /// The result is a snapshot and is empty while the client is stopped or
    /// before the worker has published readiness. Voice metadata remains a
    /// worker/configuration concern; this method only exposes advertised IDs.
    std::vector<std::string> available_voice_ids() const;

    /// \brief Returns the number of audio frames discarded after request termination.
    std::uint64_t late_audio_after_terminal_count() const;

    /// \brief Returns the number of duplicate terminal events discarded.
    std::uint64_t duplicate_terminal_event_count() const;

    /// \brief Stops the client, worker session, and internal threads.
    ///
    /// This method is idempotent. It may block while the worker stops and
    /// internal threads join. It is safe to call from request callbacks.
    /// Concurrent external callers share one shutdown owner; only that owner
    /// joins the internal threads. A callback caller never waits for the
    /// dispatcher thread that is executing it.
    /// Destroying QwenTtsClient from one of its callbacks is not supported.
    void stop();

private:
    struct ActiveRequest {
        // Keep one stable callback set, including across a reentrant stop().
        std::shared_ptr<const TtsCallbacks> callbacks;
        AudioFormat audio_format;
        std::optional<PreparedText> prepared_text;
        std::uint64_t next_sample = 0;
    };

    struct OutboundCommand {
        RequestId request_id = 0;
        ControlMessage message;
        std::size_t queued_bytes = 0;
    };

    RequestId candidate_request_id_locked(RequestId requested_id) const;
    bool enqueue_outbound_locked(OutboundCommand command);
    void clear_outbound_queue_locked();
    std::size_t outbound_command_size(const OutboundCommand& command) const;
    void reap_finished_threads();
    bool is_current_dispatcher_thread() const;
    void writer_loop();
    void dispatcher_loop();
    void handle_event(WorkerSessionEvent event);
    void handle_control_event(const WorkerSessionEvent& event);
    void handle_audio_event(WorkerSessionEvent event);
    void handle_worker_error(const WorkerSessionEvent& event);
    void handle_local_error(
        const WorkerSessionEvent& event,
        const std::string& category,
        const std::string& code);
    void complete_request(RequestId request_id, const CompletedMessage& completed);
    void cancel_request_locally(RequestId request_id);
    void fail_request(RequestId request_id, TtsError error);
    void fail_all_requests(TtsError error) noexcept;
    void invoke_user_callback(const std::function<void()>& callback) noexcept;
    void report_callback_exception(std::exception_ptr exception) noexcept;
    void join_threads();
    void release_shutdown_ownership() noexcept;

    mutable std::mutex mutex_;
    // Only the stop caller that claims shutdown ownership may join worker
    // threads. Other external callers wait for that owner; a callback caller
    // returns without waiting so it cannot wait for its dispatcher thread.
    std::condition_variable shutdown_condition_;
    std::mutex join_mutex_;
    std::condition_variable outbound_condition_;
    std::unique_ptr<WorkerSession> session_;
    QwenTtsClientOptions options_;
    std::unordered_map<RequestId, ActiveRequest> active_requests_;
    std::deque<OutboundCommand> outbound_queue_;
    std::size_t queued_outbound_bytes_ = 0;
    std::thread writer_thread_;
    std::thread dispatcher_thread_;
    RequestId next_request_id_ = 1;
    bool running_ = false;
    bool stopping_ = false;
    bool shutdown_in_progress_ = false;
    std::thread::id shutdown_owner_thread_;
    bool terminal_failure_handled_ = false;
    std::uint64_t late_audio_after_terminal_count_ = 0;
    std::uint64_t duplicate_terminal_event_count_ = 0;
};

} // namespace qwen_tts_bridge
