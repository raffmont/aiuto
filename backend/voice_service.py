"""Local tone colour converter for custom course voices (OpenVoice V2, MIT licence).

Kokoro speaks every question in a base voice. For a course with a custom voice, the web service sends that audio
here with two speaker embeddings, and the converter re-voices it with the timbre of the target speaker while keeping
the words and timing. The same model also computes a speaker embedding from speech samples.

The service is stateless and reachable only on the private Compose network. Audio travels as raw little-endian
float32 mono samples at 22,050 Hz; embeddings travel base64-encoded in request headers.
"""
import base64
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("aiuto.voice")
MODEL_DIR = Path(os.getenv("AIUTO_OPENVOICE_DIR", "/models/openvoice"))
RATE = 22050
CHUNK_SECONDS = 10.0  # the reference encoder sees at most this much speech at once, as in OpenVoice's extractor
MIN_CHUNK_SECONDS = 2.0
MAX_EMBED_SECONDS = 300
MAX_CONVERT_SECONDS = 180
converter = None
device = "cpu"
lock = threading.Lock()


def installed():
    return (MODEL_DIR / "checkpoint.pth").is_file() and (MODEL_DIR / "config.json").is_file()


def load():
    """Build the converter network from the pinned config and checkpoint, once."""
    global converter, device
    if converter is None:
        import torch

        from .openvoice.models import SynthesizerTrn

        config = json.loads((MODEL_DIR / "config.json").read_text())
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = SynthesizerTrn(0, config["data"]["filter_length"] // 2 + 1, n_speakers=config["data"]["n_speakers"],
                               **config["model"]).to(device)
        state = torch.load(MODEL_DIR / "checkpoint.pth", map_location=device, weights_only=True)
        missing, unexpected = model.load_state_dict(state["model"], strict=False)
        if missing:
            raise RuntimeError(f"Converter checkpoint lacks {len(missing)} weights")
        model.eval()
        converter = (model, config["data"])
        log.info("tone colour converter loaded on %s (%s unused checkpoint entries)", device, len(unexpected))
    return converter


def spectrogram(samples, data):
    """Linear magnitude spectrogram exactly as OpenVoice computes it (mel_processing.spectrogram_torch, center=False)."""
    import torch

    n_fft, hop, window = data["filter_length"], data["hop_length"], data["win_length"]
    y = torch.from_numpy(np.ascontiguousarray(samples, dtype=np.float32)).to(device).unsqueeze(0)
    pad = (n_fft - hop) // 2
    y = torch.nn.functional.pad(y.unsqueeze(1), (pad, pad), mode="reflect").squeeze(1)
    spec = torch.stft(y, n_fft, hop_length=hop, win_length=window, window=torch.hann_window(window, device=device),
                      center=False, pad_mode="reflect", normalized=False, onesided=True, return_complex=True)
    return torch.sqrt(spec.real.pow(2) + spec.imag.pow(2) + 1e-6)


def chunks(samples, rate=RATE):
    """Split voiced speech into pieces of about CHUNK_SECONDS; a short tail joins the previous piece."""
    size = int(CHUNK_SECONDS * rate)
    pieces = [samples[start:start + size] for start in range(0, len(samples), size)]
    if len(pieces) > 1 and len(pieces[-1]) < MIN_CHUNK_SECONDS * rate:
        tail = pieces.pop()
        pieces[-1] = np.concatenate([pieces[-1], tail])
    return [piece for piece in pieces if len(piece) >= MIN_CHUNK_SECONDS * rate]


def embed(samples):
    """Mean speaker embedding (256 values) over the pieces of the voiced samples."""
    import torch

    model, data = load()
    pieces = chunks(samples)
    if not pieces:
        raise ValueError("At least two seconds of speech are needed")
    with torch.no_grad():
        values = [model.ref_enc(spectrogram(piece, data).transpose(1, 2)) for piece in pieces]
    return torch.stack(values).mean(0).reshape(-1).float().cpu().numpy()


def convert(samples, source, target, tau):
    import torch

    model, data = load()
    with torch.no_grad():
        spec = spectrogram(samples, data)
        lengths = torch.LongTensor([spec.size(-1)]).to(device)
        source = torch.from_numpy(source).to(device).reshape(1, -1, 1)
        target = torch.from_numpy(target).to(device).reshape(1, -1, 1)
        audio = model.voice_conversion(spec, lengths, sid_src=source, sid_tgt=target, tau=tau)[0][0, 0]
    return audio.float().cpu().numpy()


def vector(text):
    values = np.frombuffer(base64.b64decode(text or "", validate=True), dtype="<f4")
    if values.size != 256 or not np.all(np.isfinite(values)):
        raise ValueError("A speaker embedding has 256 finite values")
    return values.copy()


class Handler(BaseHTTPRequestHandler):
    server_version = "aiuto-voice"

    def log_message(self, *args):  # requests are not logged: they carry speech
        pass

    def reply(self, status, body, kind="application/json"):
        data = json.dumps(body).encode() if kind == "application/json" else body
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def samples(self, limit_seconds):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length % 4 or length > limit_seconds * RATE * 4:
            raise ValueError(f"Send up to {limit_seconds} s of float32 audio at {RATE} Hz")
        values = np.frombuffer(self.rfile.read(length), dtype="<f4")
        if not np.all(np.isfinite(values)):
            raise ValueError("The audio contains invalid samples")
        return np.clip(values, -1.0, 1.0)

    def do_GET(self):
        if self.path != "/health":
            return self.reply(404, {"detail": "Not found"})
        self.reply(200, {"installed": installed(), "loaded": converter is not None, "device": device})

    def do_POST(self):
        if self.path not in ("/embed", "/convert"):
            return self.reply(404, {"detail": "Not found"})
        if not installed():
            return self.reply(503, {"detail": "The voice converter is not installed. Run ./aiuto models, then ./aiuto start."})
        started = time.perf_counter()
        try:
            if self.path == "/embed":
                samples = self.samples(MAX_EMBED_SECONDS)
                with lock:
                    values = embed(samples)
                return self.reply(200, {"embedding": [round(float(value), 6) for value in values]})
            source, target = vector(self.headers.get("X-Source-Embedding")), vector(self.headers.get("X-Target-Embedding"))
            tau = float(self.headers.get("X-Tau") or 0.3)
            if not 0.1 <= tau <= 1.0:
                raise ValueError("tau must be between 0.1 and 1")
            samples = self.samples(MAX_CONVERT_SECONDS)
            with lock:
                audio = convert(samples, source, target, tau)
            self.reply(200, audio.astype("<f4").tobytes(), "application/octet-stream")
        except ValueError as exc:
            self.reply(422, {"detail": str(exc)})
        except Exception as exc:
            log.warning("%s failed (%s)", self.path, type(exc).__name__, exc_info=exc)
            self.reply(503, {"detail": f"The voice converter failed ({type(exc).__name__})."})
        finally:
            log.debug("%s took %.0f ms", self.path, (time.perf_counter() - started) * 1000)


def main():
    if installed():
        try:
            load()  # load at start so the first spoken question does not wait for it
        except Exception as exc:  # keep serving: requests retry the load and answer 503 with the reason
            log.warning("voice converter failed to load (%s)", type(exc).__name__, exc_info=exc)
    else:
        log.warning("voice converter files are missing from %s; run ./aiuto models", MODEL_DIR)
    server = ThreadingHTTPServer(("0.0.0.0", 8090), Handler)
    server.daemon_threads = True
    log.info("voice converter listening on port 8090")
    server.serve_forever()


if __name__ == "__main__":
    main()
