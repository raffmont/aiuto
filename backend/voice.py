import io
import os
from functools import lru_cache

from fastapi import HTTPException


@lru_cache(maxsize=1)
def whisper():
    from faster_whisper import WhisperModel

    device = os.getenv("AIUTO_STT_DEVICE", "cpu")
    return WhisperModel("/models/whisper", device=device, compute_type="int8_float16" if device == "cuda" else "int8",
                        cpu_threads=4, local_files_only=True)


@lru_cache(maxsize=1)
def kokoro():
    from kokoro_onnx import Kokoro

    return Kokoro("/models/kokoro/kokoro-v1.0.onnx", "/models/kokoro/voices-v1.0.bin")


def transcribe(data, language):
    import av
    import numpy as np

    # Decode in process and cap both decoded duration and upload bytes.
    try:
        with av.open(io.BytesIO(data)) as container:
            resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
            chunks, length = [], 0
            for frame in container.decode(audio=0):
                for output in resampler.resample(frame):
                    chunk = output.to_ndarray().reshape(-1)
                    length += len(chunk)
                    if length > 16000 * 45:
                        raise HTTPException(422, "Answer exceeds 45 seconds")
                    chunks.append(chunk)
            # Flush samples buffered by the resampler so the end of the answer is kept.
            for output in resampler.resample(None):
                chunks.append(output.to_ndarray().reshape(-1))
                length += chunks[-1].size
    except (av.error.FFmpegError, IndexError, ValueError) as exc:
        raise HTTPException(422, "Could not read the audio") from exc
    if length < 4000:
        return ""
    segments, _ = whisper().transcribe(np.concatenate(chunks), language=language, vad_filter=True,
                                       beam_size=1, condition_on_previous_text=False)
    return " ".join(segment.text.strip() for segment in segments if segment.avg_logprob > -1.5).strip()[:4000]


def synthesize(text, language):
    import soundfile as sf

    voice, locale = ("if_sara", "it") if language == "it" else ("af_heart", "en-us")
    samples, frequency = kokoro().create(text, voice=voice, speed=1.0, lang=locale)
    output = io.BytesIO()
    sf.write(output, samples, frequency, format="WAV")
    return output.getvalue()
