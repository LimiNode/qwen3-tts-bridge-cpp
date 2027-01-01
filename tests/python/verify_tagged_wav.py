"""Exercise the tagged WAV walkthrough with a real process and the test ABI only."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


def write_wav(path: Path, samples: bytes) -> None:
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 24000, 0, "NONE", ""))
        stream.writeframes(samples)


def verify(
    root_source: Path, root: Path, worker: Path, fake: Path, demo: Path, script: Path
) -> None:
    manifest = json.loads((fake / "manifest.json").read_bytes())
    if (
        manifest["backend"] != "fake"
        or manifest["engine_commit"] != "fake-qwentts-test"
        or manifest["files"]
        != [
            {
                "path": "qwen.dll",
                "sha256": hashlib.sha256((fake / "qwen.dll").read_bytes()).hexdigest(),
            }
        ]
    ):
        raise ValueError("only the test ABI is allowed")
    bundle = root / "Тест runtime"
    for folder in ("bin", "config", "scripts", "runtime/qwentts", "models", "звуки"):
        (bundle / folder).mkdir(parents=True)
    shutil.copyfile(worker, bundle / "bin/qwen_tts_native_worker.exe")
    for name in ("manifest.json", "qwen.dll"):
        shutil.copyfile(fake / name, bundle / "runtime/qwentts" / name)
    shutil.copyfile(
        root_source / "scripts/ensure-native-models.ps1",
        bundle / "scripts/ensure-native-models.ps1",
    )
    template = Path("config/native-package.example.json")
    config = json.loads((root_source / template).read_bytes())
    profile = config["model_profiles"]["ru-stress-b048"]
    for key in ("talker", "codec"):
        model = bundle / "models" / profile[key + "_model"]
        model.parent.mkdir(exist_ok=True)
        model.write_bytes(("fixture " + key).encode())
        profile["model_download"][key + "_sha256"] = hashlib.sha256(
            model.read_bytes()
        ).hexdigest()
    (bundle / template).write_text(json.dumps(config), encoding="utf-8")

    registry = root / "голоса.json"
    voices = []
    for voice in ("a", "b"):
        wav = root / (voice + ".wav")
        write_wav(wav, voice.encode() * 144000)
        voices.append(
            {
                "voice_id": voice,
                "reference_audio_path": wav.name,
                "reference_text": "Fixture.",
                "x_vector_only": False,
            }
        )
    registry.write_text(
        json.dumps({"schema_version": 1, "voices": voices}), encoding="utf-8"
    )
    clip = b"\x7f\x00"
    sounds = bundle / "звуки"
    write_wav(sounds / "звук.wav", clip)

    def invoke(
        folder: str, *extra: str, expected: bytes = b"", success: bool = True
    ) -> None:
        env = {k: v for k, v in os.environ.items() if k.lower() != "psmodulepath"}
        env["CUDA_VISIBLE_DEVICES"] = "-1"
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                script,
                "-Bundle",
                bundle,
                "-Executable",
                demo,
                "-Registry",
                registry,
                "-First",
                "a",
                "-Second",
                "b",
                "-NewDirectory",
                root / folder,
                *extra,
            ],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=30,
        )
        output = result.stdout + result.stderr
        print(folder, extra, result.returncode)
        if (result.returncode == 0) != success or expected not in output:
            raise RuntimeError(f"unexpected example outcome: {output!r}")

    invoke("без запуска", expected=b"No process started")
    if (root / "без запуска").exists():
        raise AssertionError("dry run wrote output")
    for use_clip in (False, True):
        folder = "с эффектом" if use_clip else "без эффекта"
        args = ["-Sounds", str(sounds)] if use_clip else []
        invoke(folder, "-Run", *args, expected=b"speech_frames=24 pause_frames=9600")
        target = root / folder / "output.wav"
        with wave.open(str(target), "rb") as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (
                24000,
                1,
                2,
            ):
                raise ValueError("unexpected WAV format")
            data = wav.readframes(wav.getnframes())
        if len(data) != 2 * (9624 + use_clip) or data[16:19216] != bytes(19200):
            raise ValueError("missing speech or misplaced pause")
        if use_clip and data[19232:19234] != clip:
            raise ValueError("misplaced clip")
        if (root / folder / "output.partial.wav").exists():
            raise ValueError("unpublished output")
    invoke("с эффектом", "-Run", expected=b"directory must not exist", success=False)
    (bundle / "models" / profile["codec_model"]).write_bytes(b"bad")
    invoke("подмена", "-Run", expected=b"SHA-256 does not match", success=False)
    if (root / "подмена").exists():
        raise AssertionError("bad model reached synthesis")


if __name__ == "__main__":
    source, worker, fake, demo, script = (Path(arg).resolve() for arg in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="проверка ", dir=Path.cwd()) as temp:
        verify(source, Path(temp), worker, fake, demo, script)
