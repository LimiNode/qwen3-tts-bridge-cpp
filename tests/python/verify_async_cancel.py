"""Check the real async_cancel executable against scripted QTB outcomes."""

from __future__ import annotations

import subprocess
import sys

from qwen_tts_bridge_worker.protocol import FrameParser, ParseStatus
from qwen_tts_bridge_worker.protocol.control import (
    control_frame,
    decode_control_payload,
    error_frame,
)


def serve(outcome: str) -> None:
    """Hold the request for cancel unless it already completed."""
    parser = FrameParser()
    active_id = 0
    while data := sys.stdin.buffer.read(1):
        parser.append(data)
        while True:
            result = parser.parse_next()
            if result.status == ParseStatus.NEED_MORE_DATA:
                break
            if result.frame is None:
                raise ValueError(result.message)
            request_id = result.frame.header.request_id
            msg = decode_control_payload(result.frame.payload)
            kind = msg["message_type"]
            if kind == "hello":
                reply = control_frame(
                    0,
                    {
                        "message_type": "ready",
                        "worker_version": "0.2.0",
                        "session_id": "cancel-example",
                        "capabilities": {
                            "streaming": True,
                            "cancellation": True,
                            "instructions": False,
                            "voice_clone": False,
                        },
                    },
                )
            elif kind == "synthesize":
                active_id = request_id
                reply = control_frame(
                    request_id,
                    {
                        "message_type": "started",
                        "audio_format": msg["output"],
                    },
                )
                if outcome == "completed":
                    reply += control_frame(request_id, {"message_type": "completed"})
            elif kind == "cancel":
                if outcome == "error":
                    reply = error_frame(
                        request_id, "worker_error", "late_error", "after cancel"
                    )
                elif outcome == "cancelled":
                    reply = control_frame(request_id, {"message_type": "cancelled"})
                else:
                    continue
            elif kind == "shutdown":
                reply = control_frame(0, {"message_type": "shutdown_ack"})
                if outcome == "timeout":
                    # The client gave up. Finish the request before the shutdown ACK.
                    reply = (
                        control_frame(active_id, {"message_type": "cancelled"}) + reply
                    )
            else:
                raise ValueError(kind)
            sys.stdout.buffer.write(reply)
            sys.stdout.buffer.flush()
            if kind == "shutdown":
                return


def verify(executable: str) -> None:
    failed = []
    for outcome, code, message in (
        ("completed", 0, "request completed"),
        ("cancelled", 0, "request cancelled"),
        ("error", 1, "late_error"),
        ("timeout", 1, "terminal timeout"),
    ):
        result = subprocess.run(
            [
                executable,
                sys.executable,
                "--worker-arg",
                __file__,
                "--worker-arg",
                "--serve",
                "--worker-arg",
                outcome,
            ],
            capture_output=True,
            timeout=20,
        )
        output = result.stdout + result.stderr
        print(outcome, result.returncode, output)
        if (
            result.returncode != code
            or message.encode() not in output
            or b"protocol_error" in output
        ):
            failed.append(outcome)
    if failed:
        raise SystemExit(f"incorrect result for {failed}")


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        serve(sys.argv[2])
    else:
        verify(sys.argv[1])
