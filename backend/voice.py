import base64
import io
import os
import re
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


DEFAULT_VOICES = {"en": "af_heart", "it": "if_sara"}
VOICE_FILE = "/models/kokoro/voices-v1.0.bin"
ACCENTS = {"a": ("en", "American English"), "b": ("en", "British English"), "i": ("it", "Italian")}


@lru_cache(maxsize=1)
def voice_names():
    """Voice identifiers in the Kokoro voice pack, read without loading the speech model."""
    import numpy as np

    with np.load(VOICE_FILE) as pack:
        return tuple(sorted(pack.files))


def voices():
    """Kokoro voices usable for each course language, with readable labels."""
    try:
        names = voice_names()
    except (OSError, ValueError):
        return {"available": False, "en": [], "it": []}
    result = {"available": True, "en": [], "it": []}
    for name in names:
        accent = ACCENTS.get(name[:1])
        if not accent or len(name) < 4 or name[2] != "_":
            continue
        language, region = accent
        gender = {"f": "female", "m": "male"}.get(name[1], "")
        result[language].append({"id": name, "label": f"{name[3:].replace('_', ' ').title()} · {region}, {gender}",
                                  "default": name == DEFAULT_VOICES[language]})
    return result


def valid_voice(name, language):
    """True for the course default (None) or an installed voice of the language.
    Raises VoicesUnavailable when a named voice cannot be checked because the voice pack is missing."""
    if name is None:
        return True
    listed = voices()
    if not listed["available"]:
        raise VoicesUnavailable
    return any(item["id"] == name for item in listed[language])


class VoicesUnavailable(Exception):
    pass


def loaded():
    return {"recognition": whisper.cache_info().currsize > 0, "synthesis": kokoro.cache_info().currsize > 0}


def release():
    whisper.cache_clear()
    kokoro.cache_clear()


def kokoro_samples(text, language, voice=None):
    locale = "it" if language == "it" else "en-us"
    voice = voice or DEFAULT_VOICES["it" if language == "it" else "en"]
    if voice[:1] == "b" and language == "en":
        locale = "en-gb"
    return kokoro().create(text, voice=voice, speed=1.0, lang=locale)


def wav(samples, rate):
    import soundfile as sf

    output = io.BytesIO()
    sf.write(output, samples, rate, format="WAV")
    return output.getvalue()


def synthesize(text, language, voice=None, custom=None):
    """WAV speech in a Kokoro voice, or, with `custom` (from resolve), in the base voice re-voiced by the tone colour
    converter. Raises ConverterUnavailable when a custom voice cannot be applied."""
    if custom is None:
        return wav(*kokoro_samples(text, language, voice))
    samples, frequency = kokoro_samples(text, language, custom["base"])
    converted = convert(resample(samples, frequency, CONVERTER_RATE), custom["source"], custom["target"], custom["tau"])
    return wav(converted, CONVERTER_RATE)


def speak(text, language, voice, custom):
    """Speech for a turn. If the custom voice cannot be applied, the student still hears the question in its base
    voice; the second value names the problem so the caller can record it."""
    if custom is None:
        return synthesize(text, language, voice), None
    try:
        if "unavailable" in custom:
            raise ConverterUnavailable(custom["unavailable"])
        return synthesize(text, language, custom=custom), None
    except ConverterUnavailable as exc:
        return wav(*kokoro_samples(text, language, custom["base"])), str(exc)


# Custom voices: a speaker embedding taken from speech samples, applied to Kokoro output by the OpenVoice V2
# converter in the voice service. Course voice fields hold "custom:<id>" for them.
CONVERTER_URL = os.getenv("AIUTO_VOICE_URL", "http://voice:8090")
CONVERTER_RATE = 22050
CUSTOM = re.compile(r"custom:([1-9][0-9]{0,17})")
SAMPLE_LIMIT_SECONDS = 300
MIN_SPEECH_SECONDS = 10
# Base voices compared with a new custom voice; the closest one per language becomes its base.
BASE_CANDIDATES = {"en": ("af_heart", "af_bella", "af_nicole", "af_sarah", "am_adam", "am_michael", "am_fenrir",
                          "bf_emma", "bf_isabella", "bm_george", "bm_fable"),
                   "it": ("if_sara", "im_nicola")}
CALIBRATION = {"en": ("Good morning. Today we will review how a processor fetches, decodes and executes instructions. "
                      "Take your time, and explain each step in your own words."),
               "it": ("Buongiorno. Oggi ripassiamo come un processore preleva, decodifica ed esegue le istruzioni. "
                      "Prenditi il tempo necessario e spiega ogni passaggio con parole tue.")}
CONVERTER_MISSING = ("The voice converter is unavailable. Check the voice service on the Computation page; "
                     "if its model is missing, run ./aiuto models and ./aiuto start.")


class ConverterUnavailable(Exception):
    pass


def custom_id(name):
    match = CUSTOM.fullmatch(name or "")
    return int(match.group(1)) if match else None


def resample(samples, rate, target):
    """Mono float32 samples converted to the target rate with FFmpeg's resampler."""
    import av
    import numpy as np

    samples = np.ascontiguousarray(samples, dtype=np.float32).reshape(1, -1)
    if rate == target:
        return samples.reshape(-1)
    frame = av.AudioFrame.from_ndarray(samples, format="flt", layout="mono")
    frame.sample_rate = rate
    resampler = av.AudioResampler(format="flt", layout="mono", rate=target)
    pieces = [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
    pieces += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def decode_sample(data, limit_seconds=SAMPLE_LIMIT_SECONDS):
    """Decode an uploaded or recorded speech sample to mono float32 at the converter rate."""
    import av
    import numpy as np

    try:
        with av.open(io.BytesIO(data)) as container:
            resampler = av.AudioResampler(format="flt", layout="mono", rate=CONVERTER_RATE)
            chunks, length = [], 0
            for frame in container.decode(audio=0):
                for output in [*resampler.resample(frame)]:
                    chunks.append(output.to_ndarray().reshape(-1))
                    length += chunks[-1].size
                if length > CONVERTER_RATE * limit_seconds:
                    raise HTTPException(422, f"Each speech sample can last at most {limit_seconds // 60} minutes")
            chunks += [output.to_ndarray().reshape(-1) for output in resampler.resample(None)]
    except (av.error.FFmpegError, IndexError, ValueError) as exc:
        raise HTTPException(422, "Could not read a speech sample. Upload WAV, MP3, M4A, OGG or WebM audio.") from exc
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def voiced(samples, rate=CONVERTER_RATE, frame_ms=30):
    """Keep the voiced parts of a sample: frames louder than a level derived from the loudest speech, with short
    pauses kept so words are not cut. Returns the samples and their duration in seconds."""
    import numpy as np

    size = int(rate * frame_ms / 1000)
    count = len(samples) // size
    if count == 0:
        return np.zeros(0, dtype=np.float32), 0.0
    frames = samples[:count * size].reshape(count, size)
    level = np.sqrt(np.mean(frames ** 2, axis=1))
    threshold = max(0.003, 0.08 * float(np.percentile(level, 95)))
    keep = level > threshold
    # Keep up to 150 ms around voiced frames.
    spread = np.convolve(keep.astype(int), np.ones(11, dtype=int), mode="same") > 0
    kept = frames[spread].reshape(-1)
    return kept.astype(np.float32), len(kept) / rate


def pcm(samples):
    import numpy as np

    return np.ascontiguousarray(samples, dtype="<f4").tobytes()


def vector64(values):
    import numpy as np

    return base64.b64encode(np.asarray(values, dtype="<f4").tobytes()).decode()


def converter_request(path, samples, headers=None, timeout=60):
    import httpx

    try:
        response = httpx.post(CONVERTER_URL + path, content=pcm(samples), timeout=timeout, trust_env=False,
                              headers={"Content-Type": "application/octet-stream", **(headers or {})})
    except httpx.HTTPError as exc:
        raise ConverterUnavailable(CONVERTER_MISSING) from exc
    if response.status_code == 422:
        raise HTTPException(422, response.json().get("detail", "The speech sample could not be used"))
    if response.status_code != 200:
        detail = response.json().get("detail") if "json" in response.headers.get("content-type", "") else None
        raise ConverterUnavailable(detail or CONVERTER_MISSING)
    return response


def embed(samples):
    """Speaker embedding (256 values) of voiced speech."""
    return [float(value) for value in converter_request("/embed", samples, timeout=120).json()["embedding"]]


def convert(samples, source, target, tau):
    import numpy as np

    response = converter_request("/convert", samples, {"X-Source-Embedding": vector64(source),
                                                       "X-Target-Embedding": vector64(target), "X-Tau": str(tau)})
    return np.frombuffer(response.content, dtype="<f4")


def base_embedding(conn, name):
    """Embedding of a Kokoro voice, computed once from a synthetic calibration sentence and stored."""
    row = conn.execute("SELECT embedding FROM voice_bases WHERE voice=%s", (name,)).fetchone()
    if row:
        return row["embedding"]
    language = ACCENTS[name[:1]][0]
    samples, frequency = kokoro_samples(CALIBRATION[language], language, name)
    values = embed(resample(samples, frequency, CONVERTER_RATE))
    conn.execute("INSERT INTO voice_bases(voice,embedding) VALUES (%s,%s) ON CONFLICT (voice) DO NOTHING",
                 (name, values))
    return values


def closest_base(conn, target, language):
    """The installed candidate base voice whose embedding is most similar to the target speaker."""
    import numpy as np

    installed = {row["id"] for row in voices()[language]}
    target = np.asarray(target)
    best, score = None, -2.0
    for name in BASE_CANDIDATES[language]:
        if name not in installed:
            continue
        values = np.asarray(base_embedding(conn, name))
        similarity = float(values @ target / (np.linalg.norm(values) * np.linalg.norm(target) + 1e-9))
        if similarity > score:
            best, score = name, similarity
    return best or DEFAULT_VOICES[language]


def resolve(conn, name, language):
    """The Kokoro voice and, for a custom voice, the conversion to apply. A deleted custom voice falls back to the
    course default."""
    identifier = custom_id(name)
    if identifier is None:
        return name, None
    row = conn.execute("SELECT embedding,base_en,base_it,tau FROM voices WHERE id=%s", (identifier,)).fetchone()
    if not row:
        return None, None
    base = row[f"base_{language}"]
    try:
        source = base_embedding(conn, base)
    except ConverterUnavailable as exc:
        return base, {"base": base, "unavailable": str(exc)}
    return base, {"base": base, "source": source, "target": row["embedding"], "tau": row["tau"]}
