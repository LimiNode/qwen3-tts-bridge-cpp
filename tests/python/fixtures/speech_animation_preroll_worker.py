"""Regular mock worker with a quiet prefix and a mid-utterance pause."""

from unittest.mock import patch

from qwen_tts_bridge_worker import main
from qwen_tts_bridge_worker.engine.mock_engine import MockTtsEngine


if __name__ == "__main__":
    original = MockTtsEngine.synthesize_stream

    def with_pauses(self, request, cancelled):
        for index, chunk in enumerate(original(self, request, cancelled)):
            # Keep the real mock worker lifecycle, including cancellation and chunk delays.
            if index in (0, 1, 2, 4, 5):
                chunk = b"\x01\x00" * (len(chunk) // 2)
            yield chunk

    with patch.object(MockTtsEngine, "synthesize_stream", with_pauses):
        raise SystemExit(main.main())
