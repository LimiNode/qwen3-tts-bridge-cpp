"""Exercise the local b048 profile writer without model dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class NativeBeta048ProfilesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        script = Path(__file__).parents[2] / "scripts/prepare-native-b048-comparison.py"
        self.prepare = runpy.run_path(str(script))["prepare"]
        self.args = argparse.Namespace(
            output=root / "тест профиля",
            bin_dir=root,
            runtime_dir=root,
        )
        self.transcript = "Текст.\n".encode()
        for key in ("wav", "transcript", "control", "candidate", "codec"):
            path = root / key
            path.write_bytes(self.transcript if key == "transcript" else key.encode())
            setattr(self.args, key, path)
        for name in (
            "qwen_tts_play.exe",
            "qwen_tts_save_wav.exe",
            "qwen_tts_native_worker.exe",
            "qwen.dll",
        ):
            (root / name).touch()
        self.runtime = root / "manifest.json"
        self.runtime.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "engine": "qwentts.cpp",
                    "engine_commit": "130cb99",
                    "qt_abi_version": 6,
                    "architecture": "x64",
                    "backend": "cpu",
                    "files": [{"path": "qwen.dll", "sha256": _sha(b"")}],
                }
            ),
            encoding="utf-8",
        )
        self.plan = root / "fixture.json"
        frozen = json.dumps(
            {
                "reference": {
                    "wav_sha256": _sha(b"wav"),
                    "transcript_utf8_sha256": _sha(self.transcript),
                },
                "candidate": {"id": "ru-stress-b048"},
                "control": {"id": "ru-stress", "talker_sha256": _sha(b"control")},
                "codec_sha256": _sha(b"codec"),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        self.plan.write_bytes(frozen)
        constants = patch.dict(
            self.prepare.__globals__,
            PLAN=self.plan,
            PLAN_SHA256=_sha(frozen),
            CANDIDATE_SHA256=_sha(b"candidate"),
        )
        constants.start()
        self.addCleanup(constants.stop)

    def read(self, name: str) -> dict:
        return json.loads((self.args.output / name).read_bytes())

    def test_isolated_profiles_raw_registry_and_opt_in_persistence(self) -> None:
        self.prepare(self.args)
        cfg = self.read("native.local.json")
        self.assertNotIn("default_model_profile", cfg)
        self.assertTrue(cfg["require_model_hashes"])
        self.assertEqual(set(cfg["model_profiles"]), {"ru-stress", "ru-stress-b048"})
        voice = self.read("registry.json")["voices"][0]
        self.assertNotIn("native_reference", voice)
        self.assertTrue(voice["preserve_reference_text_whitespace"])
        self.assertFalse(voice["x_vector_only"])
        self.assertEqual(voice["reference_text"].encode(), self.transcript)
        for key, name in (("ru-stress", "control"), ("ru-stress-b048", "candidate")):
            profile = cfg["model_profiles"][key]
            self.assertEqual(
                profile["text_render_capability"], "explicit_combining_stress"
            )
            # Windows runners may expose the temp root through an 8.3 alias.
            expected = getattr(self.args, name).resolve()
            self.assertEqual(Path(profile["talker_model"]), expected)
            self.assertEqual(Path(profile["codec_model"]), self.args.codec.resolve())
            self.assertEqual(
                profile["model_download"],
                {"talker_sha256": _sha(name.encode()), "codec_sha256": _sha(b"codec")},
            )
            for mode in ("prepare", "persisted"):
                row = self.read(f"{key}-{mode}.json")["voices"][0]
                self.assertEqual(
                    row.pop("native_reference"),
                    {
                        "manifest_path": f"{key}/manifest.json",
                        "prepare_if_missing": mode == "prepare",
                    },
                )
                self.assertEqual(row, voice)
        with self.assertRaises(FileExistsError):
            self.prepare(self.args)
        self.assertEqual(cfg, self.read("native.local.json"))

    def test_bad_input_never_publishes_any_registry(self) -> None:
        for path, replacement in (
            (self.args.transcript, self.transcript.replace(b"\n", b"\r\n")),
            (self.args.transcript, self.transcript.rstrip()),
            (self.args.wav, b"other"),
            (self.args.codec, b"other"),
            (self.args.runtime_dir / "qwen.dll", b"changed"),
            (self.args.candidate, b"control"),
            (self.args.control, b"candidate"),
            (self.plan, b"{}"),
            (self.runtime, self.runtime.read_bytes().replace(b"130cb99", b"0000000")),
        ):
            with self.subTest(path=path):
                before = path.read_bytes()
                path.write_bytes(replacement)
                try:
                    with self.assertRaises(ValueError):
                        self.prepare(self.args)
                    self.assertFalse(self.args.output.exists())
                finally:
                    path.write_bytes(before)

    def test_runtime_manifest_must_bind_the_selected_dll_once(self) -> None:
        manifest = json.loads(self.runtime.read_bytes())
        entry = manifest["files"][0]
        for entries in (
            [],
            [entry, entry],
            [entry, {**entry, "path": "../outside.dll"}],
            [{**entry, "path": str(self.args.runtime_dir / "qwen.dll")}],
        ):
            with self.subTest(entries=entries):
                manifest["files"] = entries
                self.runtime.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.prepare(self.args)
                self.assertFalse(self.args.output.exists())
