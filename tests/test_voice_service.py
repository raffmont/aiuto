"""Checks of the OpenVoice V2 converter itself. They need PyTorch and the converter files, so they run in the voice
container, not in the web image:

    docker compose run --rm --no-deps -v ./tests:/app/tests:ro voice python -m unittest tests.test_voice_service -v
"""
import importlib.util
import unittest

import numpy as np

TORCH = importlib.util.find_spec("torch") is not None


@unittest.skipUnless(TORCH, "The converter tests run in the voice container")
class ConverterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from backend import voice_service

        if not voice_service.installed():
            raise unittest.SkipTest("Run ./aiuto models to install the converter")
        cls.service = voice_service
        voice_service.load()
        rate = voice_service.RATE
        time_axis = np.arange(12 * rate) / rate
        # Synthetic voiced signals: harmonic tones with a slow pitch contour, at two different pitches.
        cls.low = cls.voiced(time_axis, 110)
        cls.high = cls.voiced(time_axis, 220)

    @staticmethod
    def voiced(time_axis, pitch):
        contour = pitch * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * time_axis))
        phase = 2 * np.pi * np.cumsum(contour) / len(time_axis) * time_axis[-1]
        wave = sum(np.sin(k * phase) / k for k in range(1, 12))
        return (0.2 * wave / np.max(np.abs(wave)) * (0.5 + 0.5 * np.abs(np.sin(2 * np.pi * 2 * time_axis)))).astype(np.float32)

    def test_checkpoint_loads_every_converter_weight(self):
        model, data = self.service.load()
        self.assertEqual(data["sampling_rate"], self.service.RATE)
        self.assertTrue(hasattr(model, "ref_enc"), "the V2 converter has a reference encoder and no speaker table")

    def test_embeddings_are_stable_and_tell_signals_apart(self):
        first, again, other = self.service.embed(self.low), self.service.embed(self.low), self.service.embed(self.high)
        self.assertEqual(first.shape, (256,))
        self.assertTrue(np.allclose(first, again), "the converter runs in evaluation mode")
        self.assertGreater(np.linalg.norm(first - other), 1e-3)

    def test_conversion_keeps_the_duration(self):
        source, target = self.service.embed(self.low), self.service.embed(self.high)
        output = self.service.convert(self.low, source, target, 0.3)
        self.assertLess(abs(len(output) - len(self.low)), self.service.RATE * 0.05)
        self.assertTrue(np.all(np.isfinite(output)))
