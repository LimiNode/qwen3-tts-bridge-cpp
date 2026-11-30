"""Run the speech-animation acceptance probe against the deterministic worker."""

from __future__ import annotations

import argparse
import base64
import json
import queue
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any

from qwen_tts_bridge_worker.engine.mock_engine import MockTtsEngine
from qwen_tts_bridge_worker.engine.types import SynthesisRequest

MOCK_CHUNKS = 3
MOCK_TEXT = "Speech animation probe"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", required=True, type=Path)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--worker-dir", required=True, type=Path)
    parser.add_argument("--expect-predictions", action="store_true")
    return parser.parse_args()


def run_probe(
    probe: Path,
    python: Path,
    worker_dir: Path,
    adapter: str,
    output: Path,
    wav_output: Path | None = None,
) -> dict[str, Any]:
    command = [
        str(probe),
        "--adapter",
        adapter,
        "--worker",
        str(python),
        "--worker-arg=-m",
        "--worker-arg=qwen_tts_bridge_worker.main",
        "--worker-arg=--mock",
        "--worker-arg=--mock-chunks",
        f"--worker-arg={MOCK_CHUNKS}",
        "--cwd",
        str(worker_dir),
        "--text",
        MOCK_TEXT,
        "--output-json",
        str(output),
    ]
    if wav_output is not None:
        command.extend(["--output-wav", str(wav_output)])
    subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(output.read_text(encoding="utf-8"))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def verify_live_probe(args: argparse.Namespace, output: Path, expected: bytes) -> None:
    command = [
        str(args.probe),
        "--stream-jsonl",
        "--adapter",
        "on",
        "--worker",
        str(args.python),
        "--worker-arg=-m",
        "--worker-arg=qwen_tts_bridge_worker.main",
        "--worker-arg=--mock",
        "--worker-arg=--mock-chunks",
        f"--worker-arg={MOCK_CHUNKS}",
        "--worker-arg=--mock-chunk-delay",
        "--worker-arg=0.2",
        "--cwd",
        str(args.worker_dir),
        "--text",
        MOCK_TEXT,
    ]
    # Keep stdin open through normal completion, as a viewer does.
    with output.open("w", encoding="utf-8") as stream:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=stream) as probe:
            try:
                require(probe.wait(timeout=15) == 0, "live probe failed")
            finally:
                if probe.poll() is None:
                    probe.kill()

    records = [
        json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()
    ]
    require(
        records[0]["kind"] == "begin" and records[0]["schema_version"] == 1,
        "missing begin",
    )
    require(
        records[-1]["kind"] == "end" and records[-1]["state"] == "completed",
        "missing completion",
    )
    pcm = bytearray()
    audio_end = 0
    fades = []
    for record in records[1:-1]:
        require(record["request_id"] == records[0]["request_id"], "request changed")
        if record["kind"] == "pcm":
            require(record["first_sample"] == len(pcm) // 2, "PCM range has a gap")
            chunk = base64.b64decode(record["pcm_s16le_base64"], validate=True)
            require(
                len(chunk) == record["sample_count"] * 2, "PCM range has the wrong size"
            )
            pcm.extend(chunk)
        elif record["kind"] == "audio_span":
            require(record["output_first_sample"] == audio_end, "cue range has a gap")
            audio_end += record["output_sample_count"]
        elif record["kind"] == "terminal_fade":
            fades.append(record)
        else:
            raise RuntimeError(f"Unexpected live record: {record['kind']}")
    require(
        pcm == expected and audio_end * 2 == len(pcm), "live PCM and cue ends differ"
    )
    require(
        len(fades) == 1
        and fades[0]["output_first_sample"] == audio_end
        and fades[0]["output_sample_count"] == 0,
        "invalid live terminal fade",
    )
    cancelled = subprocess.run(
        command,
        input="cancel\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    terminal = json.loads(cancelled.stdout.splitlines()[-1])
    require(
        terminal["kind"] == "end" and terminal["state"] == "cancelled",
        "missing cancellation",
    )


def verify_session_probe(args: argparse.Namespace, diagnostics: Path) -> None:
    fixture_worker = (
        Path(__file__).resolve().parent
        / "fixtures"
        / "speech_animation_preroll_worker.py"
    )
    # 24 kHz: 300 ms quantization-level signal, 100 ms tone, 200 ms pause, 200 ms tone.
    quiet = b"\x01\x00" * 2400
    tone = list(
        MockTtsEngine(chunk_count=8).synthesize_stream(
            SynthesisRequest(request_id=1, text=MOCK_TEXT), threading.Event()
        )
    )
    session_pcm = quiet * 3 + tone[3] + quiet * 2 + tone[6] + tone[7]
    command = [
        str(args.probe),
        "--session-jsonl",
        "--adapter",
        "on",
        "--worker",
        str(args.python),
        f"--worker-arg={fixture_worker}",
        "--worker-arg=--mock",
        "--worker-arg=--mock-chunks",
        "--worker-arg=8",
        "--worker-arg=--mock-chunk-delay",
        "--worker-arg=0.04",
        "--cwd",
        str(args.worker_dir),
    ]
    with (
        diagnostics.open("w", encoding="utf-8") as stderr,
        subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            encoding="utf-8",
        ) as probe,
    ):
        stdin, stdout = probe.stdin, probe.stdout
        assert stdin is not None and stdout is not None
        lines: queue.Queue[str] = queue.Queue()

        def read_output() -> None:
            for line in stdout:
                lines.put(line)
            lines.put("")

        def send(kind: str, **payload: str) -> None:
            stdin.write(
                json.dumps({"kind": kind, **payload}, ensure_ascii=False) + "\n"
            )
            stdin.flush()

        def read() -> dict[str, Any]:
            line = lines.get(timeout=15)
            require(bool(line), "session closed its stdout unexpectedly")
            return json.loads(line)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        try:
            ready = read()
            require(
                ready["kind"] == "ready" and ready["schema_version"] == 1,
                "missing session readiness",
            )
            timing = ready["prediction_timing"]
            require(
                timing
                in (
                    ("acoustic_hops", "duration_priors")
                    if args.expect_predictions
                    else ("none",)
                ),
                "session advertised incorrect timing capability",
            )
            for request_id, phrase in enumerate(
                ("a i u e o", "Отмена", "и у о"), start=1
            ):
                send("speak", text=phrase)
                begin = read()
                require(
                    begin["kind"] == "begin"
                    and begin["request_id"] == request_id
                    and begin["first_sample"] == 0,
                    "invalid session request boundary",
                )
                if request_id == 2:
                    send("cancel")
                pcm = bytearray()
                visemes = set()
                predicted_end = 0
                last_hop = None
                first_viseme = None
                terminal_fade = False
                while True:
                    record = read()
                    require(
                        record["request_id"] == request_id,
                        "request ID leaked in session",
                    )
                    if record["kind"] == "end":
                        state = "cancelled" if request_id == 2 else "completed"
                        require(
                            record["state"] == state, f"session did not reach {state}"
                        )
                        break
                    elif record["kind"] == "pcm":
                        require(
                            record["first_sample"] == len(pcm) // 2,
                            "session PCM has a gap",
                        )
                        pcm.extend(
                            base64.b64decode(record["pcm_s16le_base64"], validate=True)
                        )
                    elif record["kind"] == "viseme":
                        first = record["output_first_sample"]
                        end = first + record["output_sample_count"]
                        require(
                            not terminal_fade
                            and first >= predicted_end
                            and 0 < record["confidence"] <= 1
                            and end <= len(pcm) // 2
                            and record["evidence"] == "predicted_pronunciation",
                            "invalid predicted cue",
                        )
                        predicted_end = end
                        if first_viseme is None:
                            first_viseme = record["viseme"]
                        if timing == "acoustic_hops":
                            require(
                                last_hop == (first, end, "active"),
                                "prediction is not on an active hop",
                            )
                            require(
                                first >= 7200 and not 12000 <= first < 14400,
                                "prediction advanced during pre-roll or settled pause",
                            )
                        visemes.add(record["viseme"])
                    elif record["kind"] == "terminal_fade":
                        require(not terminal_fade, "duplicated session terminal fade")
                        terminal_fade = True
                    else:
                        require(
                            record["kind"] == "audio_span", "unknown session record"
                        )
                        first = record["output_first_sample"]
                        last_hop = (
                            first,
                            first + record["output_sample_count"],
                            record["activity"],
                        )
                        if timing == "acoustic_hops" and (
                            first < 7200 or 12000 <= first < 14400
                        ):
                            require(
                                record["activity"] == "silence"
                                and record["mouth_open"] == 0,
                                "mouth opened on low-level PCM",
                            )
                if request_id != 2:
                    require(
                        terminal_fade and pcm == session_pcm,
                        "session changed PCM or missed the fade",
                    )
                    if args.expect_predictions:
                        require(
                            len(visemes & {"A", "I", "U", "E", "O"}) >= 2,
                            "missing predicted vowel shapes",
                        )
                        if timing == "acoustic_hops":
                            require(
                                first_viseme == ("A" if request_id == 1 else "I")
                                and predicted_end > 14400,
                                "first or resumed articulation was lost",
                            )
                    else:
                        require(
                            not visemes, "prediction was emitted without a frontend"
                        )
            send("shutdown")
            require(probe.wait(timeout=15) == 0, "session failed graceful shutdown")
        finally:
            if probe.poll() is None:
                probe.kill()
            reader.join(timeout=15)

    metrics = [
        json.loads(line.removeprefix("qtb_metric "))
        for line in diagnostics.read_text(encoding="utf-8").splitlines()
        if line.startswith("qtb_metric ")
    ]
    require(
        sum(metric["event"] == "engine_loaded" for metric in metrics) == 1,
        "session started more than one worker",
    )


def main() -> int:
    args = parse_args()
    with tempfile.TemporaryDirectory(prefix="qtb-speech-animation-") as temporary:
        root = Path(temporary)
        off = run_probe(
            args.probe, args.python, args.worker_dir, "off", root / "off.json"
        )
        on = run_probe(args.probe, args.python, args.worker_dir, "on", root / "on.json")
        wav_output = root / "captured" / "probe.wav"
        capture = run_probe(
            args.probe,
            args.python,
            args.worker_dir,
            "on",
            root / "capture.json",
            wav_output,
        )
        with wave.open(str(wav_output), "rb") as wav:
            require(
                wav.getframerate() == capture["sample_rate"], "WAV sample rate mismatch"
            )
            require(
                wav.getnchannels() == capture["channels"], "WAV channel count mismatch"
            )
            require(wav.getsampwidth() == 2, "expected PCM16 WAV")
            frames = wav.getnframes()
            require(frames == capture["pcm_end_sample"], "WAV does not end at PCM end")
            require(
                frames == capture["animation_end_sample"], "WAV does not end with cues"
            )
            require(
                frames == capture["terminal_fade_output_first_sample"],
                "terminal fade was not anchored at the WAV end",
            )
            pcm = wav.readframes(frames)
            require(
                len(pcm) == capture["wav_pcm_byte_count"], "WAV byte count mismatch"
            )
            expected = b"".join(
                MockTtsEngine(chunk_count=MOCK_CHUNKS).synthesize_stream(
                    SynthesisRequest(request_id=1, text=MOCK_TEXT), threading.Event()
                )
            )
            require(pcm == expected, "WAV does not contain the original mock PCM")
        try:
            run_probe(
                args.probe,
                args.python,
                args.worker_dir,
                "on",
                root / "refused.json",
                wav_output,
            )
        except subprocess.CalledProcessError as error:
            require("refusing to overwrite output WAV" in error.stderr, error.stderr)
        else:
            raise RuntimeError("probe accepted an existing WAV output path")
        require(
            not (root / "refused.json").exists(), "refused probe produced a receipt"
        )
        with wave.open(str(wav_output), "rb") as wav:
            require(
                wav.readframes(wav.getnframes()) == expected, "probe replaced the WAV"
            )
        verify_live_probe(args, root / "live.jsonl", expected)
        verify_session_probe(args, root / "session.stderr")

    require(off["success"] is True, "adapter-OFF probe failed")
    require(on["success"] is True, "adapter-ON probe failed")
    require(capture["success"] is True, "WAV capture probe failed")
    require("wav_pcm_byte_count" not in on, "default probe reported a WAV capture")
    require(
        off["pcm_timeline_contiguous"] is True,
        "OFF PCM timeline is not contiguous",
    )
    require(on["pcm_timeline_contiguous"] is True, "ON PCM timeline is not contiguous")
    require(
        on["animation_timeline_contiguous"] is True,
        "animation timeline is not contiguous",
    )
    require(
        on["last_audio_span_matches_pcm_end"] is True,
        "animation does not end at PCM end",
    )
    require(
        on["terminal_fade_anchored_at_pcm_end"] is True,
        "terminal fade is not anchored",
    )
    require(
        on["queue_full_count"] == 0,
        "normal mock run overflowed the animation queue",
    )
    require(
        on["adapter_callback_count"] == MOCK_CHUNKS, "unexpected adapter callback count"
    )
    require(on["active_span_count"] > 0, "probe produced no active animation spans")
    require(
        on["mouth_open_max"] > on["mouth_open_min"],
        "mouth-open signal did not vary",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
