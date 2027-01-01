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
        temp_root = Path(__file__).parents[2] / ".tmp"
        temp_root.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=temp_root)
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

    def package(self) -> None:
        args = self.args
        args.package = args.bin_dir / "package"
        args.model_profile = "ru-stress-b048"
        args.voice_id = "b048_aligned_icl"
        args.bridge_revision = "b" * 40
        args.check_only = False
        pins = {
            "qwentts.cpp": "130cb99" + "a" * 33,
            "tts-front-cpp": "f" * 40,
        }
        sources = patch.dict(
            self.prepare.__globals__, source_pin=lambda revision, name: pins[name]
        )
        sources.start()
        self.addCleanup(sources.stop)
        runtime = json.loads(self.runtime.read_bytes())
        runtime["backend"] = "cuda"
        entries = {
            "runtime/qwentts/qwen.dll": b"",
            "runtime/qwentts/manifest.json": json.dumps(runtime).encode(),
            "scripts/start-native-play.ps1": b"launch",
            "scripts/ensure-native-models.ps1": b"verify",
        }
        for path in args.bin_dir.glob("*.exe"):
            entries[f"bin/{path.name}"] = b"exe"
        for name, data in entries.items():
            path = args.package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = json.dumps(
            {
                "native_release_manifest_schema_version": 1,
                "source_git_revision": args.bridge_revision,
                "engine": {
                    "name": "qwentts.cpp",
                    "commit": "130cb99",
                    "abi_version": 6,
                    "backend": "cuda",
                    "runtime_manifest": "runtime/qwentts/manifest.json",
                },
                "files": [
                    {"path": name, "sha256": _sha(data)}
                    for name, data in entries.items()
                ],
            }
        ).encode()
        args.manifest_sha256 = _sha(manifest)
        (args.package / "release-manifest.json").write_bytes(manifest)
        entries["release-manifest.json"] = manifest
        (args.package / "SHA256SUMS.txt").write_text(
            "".join(f"{_sha(data)}  {name}\n" for name, data in entries.items()),
            encoding="ascii",
        )

    def test_single_profile_checks_exact_registry_and_configuration(self) -> None:
        self.package()
        self.prepare(self.args)
        cfg = self.read("native.local.json")
        self.assertEqual(list(cfg["model_profiles"]), ["ru-stress-b048"])
        self.assertNotIn("default_model_profile", cfg)
        self.assertEqual(self.read("preflight.json")["frontend_revision"], "f" * 40)
        self.args.check_only = True
        self.prepare(self.args)
        for name, mutate in (
            ("native.local.json", lambda cfg: cfg["model_profiles"].clear()),
            ("native.local.json", lambda cfg: cfg.update(default_model_profile="base")),
            ("registry.json", lambda obj: obj["voices"][0].update(x_vector_only=True)),
            ("registry.json", lambda obj: obj["voices"][0].update(voice_id="other")),
            ("registry.json", lambda obj: obj["voices"][0].update(reference_text=".")),
            ("preflight.json", lambda obj: obj.update(frontend_revision="wrong")),
        ):
            with self.subTest(name=name):
                path = self.args.output / name
                before = path.read_bytes()
                obj = self.read(name)
                mutate(obj)
                path.write_bytes(self.prepare.__globals__["serialize"](obj))
                try:
                    with self.assertRaisesRegex(ValueError, "offline identity"):
                        self.prepare(self.args)
                finally:
                    path.write_bytes(before)

    def test_package_mismatch_does_not_create_private_inputs(self) -> None:
        self.package()
        args = self.args
        for key, bad in (
            ("model_profile", ""),
            ("model_profile", "ru-stress"),
            ("voice_id", "wrong"),
            ("bridge_revision", "c" * 40),
        ):
            with self.subTest(key=key):
                original = getattr(args, key)
                setattr(args, key, bad)
                with self.assertRaises(ValueError):
                    self.prepare(args)
                setattr(args, key, original)
                self.assertFalse(args.output.exists())
        for path, replacement in (
            (args.candidate, b"control"),
            (args.codec, b"other"),
            (args.wav, b"other"),
            (args.transcript, self.transcript.replace(b"\n", b"\r\n")),
            (args.transcript, self.transcript.rstrip() + b"."),
            (args.package / "release-manifest.json", b"{}"),
            (args.package / "runtime/qwentts/manifest.json", b"{}"),
            (args.package / "runtime/qwentts/qwen.dll", b"other"),
            (args.package / "bin/qwen_tts_native_worker.exe", b"other"),
            (args.package / "scripts/start-native-play.ps1", b"other"),
        ):
            with self.subTest(path=path):
                before = path.read_bytes()
                path.write_bytes(replacement)
                try:
                    with self.assertRaises(ValueError):
                        self.prepare(args)
                    self.assertFalse(args.output.exists())
                finally:
                    path.write_bytes(before)
