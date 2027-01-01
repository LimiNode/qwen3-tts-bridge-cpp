"""Verify the example's effect-seed CLI against the model-free mock worker."""

import subprocess
import sys
import tempfile
import wave
from pathlib import Path


def main() -> None:
    command = [
        sys.argv[1],
        sys.executable,
        "--worker-arg",
        "-m",
        "--worker-arg",
        "qwen_tts_bridge_worker",
        "--worker-arg",
        "--mock",
        "--raw",
        "--text",
        "[laugh]",
    ]
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
        # Distinct lengths let us verify the selected clip, not just the log.
        for name, frames in (("a.wav", 2), ("b.wav", 3)):
            with wave.open(str(Path(temp) / name), "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\x01\x00" * frames)
        command.extend(["--laugh-dir", temp])

        def run(*extra: str) -> dict[str, int]:
            result = subprocess.run(
                [*command, *extra],
                capture_output=True,
                text=True,
                timeout=20,
            )
            assert result.returncode == 0, result.stderr
            return {
                key: int(value)
                for key, value in (item.split("=") for item in result.stdout.split())
            }

        zero = run("--effect-seed", "0")
        assert zero["effect_seed"] == 0 and zero["frames"] == 2
        upper = run("--effect-seed", "4294967295")
        assert upper["effect_seed"] == 4294967295
        auto = run()
        assert 0 <= auto["effect_seed"] <= 4294967295
        replay = run("--effect-seed", str(auto["effect_seed"]))
        assert replay["frames"] == auto["frames"]
        assert "effect_seed" not in run("--literal")

    for bad in ("-1", "4294967296", "5x", "", " 2"):
        result = subprocess.run(
            [sys.argv[1], "unused", "--effect-seed", bad],
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert result.returncode != 0 and "invalid effect seed" in result.stderr


if __name__ == "__main__":
    main()
