"""Local avatar generator. Runs SDXL base 1.0 on the GPU for queued avatar jobs and locates the mouth.

Uploaded pictures are cropped to a head-and-shoulders portrait around the detected face on the CPU, and can be
redrawn in a chosen style with SDXL image-to-image. GPU jobs yield to live practice: they start only when no oral
session is live, and a running job is interrupted and requeued when a session starts. They also wait while the GPU
lacks free memory, and the model is unloaded after a few idle minutes so the memory returns to the language and
speech models. CPU-only jobs (an uploaded picture used as it is) run at any time.
"""
import io
import logging
import time
from pathlib import Path

from psycopg.types.json import Jsonb

from .db import db, heartbeat, record_metric

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("aiuto.avatar")
MODEL_DIR = Path("/models/sdxl")
DETECTOR = Path("/models/yunet/face_detection_yunet_2023mar.onnx")
LIVE = "SELECT 1 FROM exams WHERE state NOT IN ('finished','stopped','error') LIMIT 1"
REQUIRED_FREE_MIB = 7000
MEMORY_RETRIES = 3  # out-of-memory attempts before a job fails; another GPU process may have taken memory
IDLE_UNLOAD_SECONDS = 300
MAX_PICTURE_PIXELS = 40_000_000  # larger uploads are refused before decoding (decompression bombs)
MIN_PORTRAIT_PIXELS = 256  # an uploaded face must give a crop at least this large
pipeline = None
img2img = None
last_used = 0.0


class Interrupted(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def installed():
    return (MODEL_DIR / "model_index.json").is_file() and (MODEL_DIR / "vae" / "config.json").is_file() \
        and DETECTOR.is_file()


def needs_gpu(job):
    """Every job runs SDXL except an uploaded picture used as it is."""
    payload = job["payload"]
    return payload.get("mode") != "upload" or bool(payload.get("restyle"))


def gpu_memory():
    import torch

    if not torch.cuda.is_available():
        return None
    free, total = torch.cuda.mem_get_info()
    return {"device": torch.cuda.get_device_name(0), "free_mib": free // 2**20, "total_mib": total // 2**20}


def load():
    global pipeline
    if pipeline is None:
        import torch
        from diffusers import AutoencoderKL, StableDiffusionXLPipeline

        vae = AutoencoderKL.from_pretrained(MODEL_DIR / "vae", torch_dtype=torch.float16, local_files_only=True)
        pipeline = StableDiffusionXLPipeline.from_pretrained(
            MODEL_DIR, vae=vae, torch_dtype=torch.float16, variant="fp16", use_safetensors=True, local_files_only=True)
        pipeline.enable_model_cpu_offload()
        pipeline.vae.enable_tiling()  # diffusers 0.43 keeps tiling on the VAE, not the pipeline
        pipeline.set_progress_bar_config(disable=True)
        log.info("SDXL pipeline loaded")
    return pipeline


def restyler():
    """Image-to-image pipeline sharing the loaded SDXL components."""
    global img2img
    if img2img is None:
        import torch
        from diffusers import StableDiffusionXLImg2ImgPipeline

        # from_pipe casts the shared modules to float32 unless told otherwise, which doubles their memory and
        # changes the text-to-image pipeline too. Keep them in float16; the CPU offload hooks stay on the modules.
        img2img = StableDiffusionXLImg2ImgPipeline.from_pipe(load(), torch_dtype=torch.float16)
        img2img.set_progress_bar_config(disable=True)
    return img2img


def unload(reason="after idling"):
    global pipeline, img2img
    if pipeline is not None:
        import gc

        import torch

        pipeline = img2img = None
        gc.collect()
        torch.cuda.empty_cache()
        log.info("SDXL pipeline unloaded %s", reason)


def largest_face(image, limit=1600):
    """The most prominent YuNet detection in pixel coordinates of the image, or None. Large pictures are scaled
    down for detection."""
    import cv2
    import numpy as np

    scale = min(1.0, limit / max(image.size))
    if scale < 1.0:
        from PIL import Image

        image = image.resize((round(image.size[0] * scale), round(image.size[1] * scale)), Image.Resampling.LANCZOS)
    pixels = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = pixels.shape[:2]
    detector = cv2.FaceDetectorYN.create(str(DETECTOR), "", (width, height), 0.7, 0.3, 5)
    _, faces = detector.detect(pixels)
    if faces is None or not len(faces):
        return None
    face = max(faces, key=lambda row: row[2] * row[3]).copy()
    face[:14] /= scale
    return face


def locate_mouth(image, source="generated"):
    """Find the most prominent face with YuNet and return its mouth position, normalized to the image."""
    import numpy as np

    width, height = image.size
    face = largest_face(image)
    advice = "Retry, or describe a front-facing portrait." if source == "generated" else "Upload a front-facing portrait."
    if face is None:
        raise ValueError(f"No face was found in the {source} image. {advice}")
    x, y, w, h = face[:4]
    right_eye, left_eye = face[4:6], face[6:8]
    right_corner, left_corner = face[10:12], face[12:14]
    if w < width * 0.08:
        raise ValueError(f"The face in the {source} image is too small. {advice}")
    if abs(right_eye[1] - left_eye[1]) > 0.12 * h:
        raise ValueError(f"The face in the {source} image is tilted. {advice}")
    center = (right_corner + left_corner) / 2
    mouth_width = float(np.hypot(*(left_corner - right_corner)))
    return {"x": round(float(center[0]) / width, 4), "y": round(float(center[1]) / height, 4),
            "width": round(mouth_width / width, 4), "face_height": round(float(h) / height, 4),
            "face": [round(float(value), 4) for value in (x / width, y / height, w / width, h / height)],
            "eyes": [[round(float(eye[0]) / width, 4), round(float(eye[1]) / height, 4)] for eye in (right_eye, left_eye)],
            "score": round(float(face[14]), 3), "adjusted": False}


FRAMED_FACE_HEIGHT = 0.45  # share of the portrait height the detected face box should fill


def frame_box(size, face):
    """Pixel box of a square head-and-shoulders crop around a small face, or None when the face already fills
    enough of the image. `face` is the detector's normalized (x, y, width, height)."""
    x, y, w, h = face
    if h >= FRAMED_FACE_HEIGHT * 0.75:
        return None
    side = min(1.0, h / FRAMED_FACE_HEIGHT)
    left = min(max(x + w / 2 - side / 2, 0.0), 1.0 - side)
    top = min(max(y + h / 2 - side * 0.42, 0.0), 1.0 - side)
    pixels = round(side * size)
    x0, y0 = min(round(left * size), size - pixels), min(round(top * size), size - pixels)
    return (x0, y0, x0 + pixels, y0 + pixels)


def reframe(image, face):
    """Crop a small face to head and shoulders and scale it back to the generated size; None if not needed."""
    box = frame_box(image.size[0], face)
    if box is None:
        return None
    from PIL import Image

    return image.crop(box).resize(image.size, Image.Resampling.LANCZOS)


def portrait_box(width, height, face):
    """Pixel box of a square head-and-shoulders crop of an uploaded picture around the face box (x, y, w, h) in
    pixels: the face fills FRAMED_FACE_HEIGHT of the side where the picture allows it, centred horizontally and a
    little above the middle."""
    x, y, w, h = face
    side = int(min(h / FRAMED_FACE_HEIGHT, width, height))
    left = int(min(max(x + w / 2 - side / 2, 0), width - side))
    top = int(min(max(y + h / 2 - side * 0.42, 0), height - side))
    return (left, top, left + side, top + side)


def open_picture(data):
    """Decode an uploaded JPEG, PNG or WebP picture upright and without transparency. Raises ValueError for the
    administrator when it cannot be used."""
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PICTURE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as picture:
            if picture.format not in ("JPEG", "PNG", "WEBP"):
                raise ValueError("Upload a JPEG, PNG or WebP picture.")
            if picture.size[0] * picture.size[1] > MAX_PICTURE_PIXELS:
                raise ValueError("The picture is too large. Upload one of at most 40 megapixels.")
            picture = ImageOps.exif_transpose(picture)
            if picture.mode in ("RGBA", "LA", "P"):
                picture = picture.convert("RGBA")
                background = Image.new("RGB", picture.size, (238, 240, 242))
                background.paste(picture, mask=picture.getchannel("A"))
                return background
            return picture.convert("RGB")
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError("The picture could not be read. Upload a JPEG, PNG or WebP picture.") from exc


def prepare_upload(data, size):
    """Crop an uploaded picture to a square portrait around the largest face and scale it to the avatar size."""
    from PIL import Image

    picture = open_picture(data)
    face = largest_face(picture)
    if face is None:
        raise ValueError("No face was found in the uploaded picture. Upload a front-facing portrait.")
    box = portrait_box(*picture.size, face[:4])
    if box[2] - box[0] < MIN_PORTRAIT_PIXELS:
        raise ValueError("The face in the uploaded picture is too small. Upload a sharper or closer portrait.")
    return picture.crop(box).resize((size, size), Image.Resampling.LANCZOS)


def guarded(job, checks):
    """Step callback that stops the diffusion when the job is canceled or an oral session starts."""
    def guard(current, step, _timestep, values):
        checks["step"] = step
        if step % 2 == 0:
            with db() as conn:
                state = conn.execute("SELECT state FROM jobs WHERE id=%s", (job["id"],)).fetchone()
                if not state or state["state"] != "running":
                    current._interrupt = True
                    checks["reason"] = "canceled"
                elif conn.execute(LIVE).fetchone():
                    current._interrupt = True
                    checks["reason"] = "live"
        return values
    return guard


def from_upload(job):
    """Avatar from an uploaded picture: cropped as it is, or redrawn in the chosen style with SDXL image-to-image."""
    payload = job["payload"]
    with db() as conn:
        row = conn.execute("SELECT source FROM avatars WHERE id=%s", (payload["avatar_id"],)).fetchone()
    if not row or row["source"] is None:
        raise ValueError("The uploaded picture is no longer available. Upload it again.")
    image = prepare_upload(bytes(row["source"]), payload["size"])
    source = "uploaded"
    if payload.get("restyle"):
        import torch

        checks = {"step": 0}
        generator = torch.Generator(device="cpu").manual_seed(int(payload["seed"]))
        image = restyler()(prompt=payload["prompt"], negative_prompt=payload["negative"], image=image,
                           strength=payload["strength"], num_inference_steps=payload["steps"], guidance_scale=6.0,
                           generator=generator, callback_on_step_end=guarded(job, checks)).images[0]
        if checks.get("reason"):
            raise Interrupted(checks["reason"])
        source = "redrawn"
    mouth = locate_mouth(image, source)
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=90, method=5)
    return output.getvalue(), mouth


def generate(job):
    import torch

    payload = job["payload"]
    pipe = load()
    checks = {"step": 0}
    guard = guarded(job, checks)
    generator = torch.Generator(device="cpu").manual_seed(int(payload["seed"]))
    image = pipe(prompt=payload["prompt"], negative_prompt=payload["negative"], width=payload["size"],
                 height=payload["size"], num_inference_steps=payload["steps"], guidance_scale=6.0,
                 generator=generator, callback_on_step_end=guard).images[0]
    if checks.get("reason"):
        raise Interrupted(checks["reason"])
    mouth = locate_mouth(image)
    framed = reframe(image, mouth["face"])
    if framed is not None:
        image, mouth = framed, locate_mouth(framed)
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=90, method=5)
    return output.getvalue(), mouth


def claim(conn, gpu=True):
    """Claim the next avatar job. GPU jobs are skipped while an oral session is live or when `gpu` is false;
    an uploaded picture used as it is needs only the CPU and is claimed at any time. A paused queue starts nothing."""
    paused = conn.execute("SELECT value->'queue_paused' AS paused FROM site_settings WHERE key='computation'").fetchone()
    if paused and paused["paused"]:
        return None
    gpu = gpu and not conn.execute(LIVE).fetchone()
    return conn.execute("""UPDATE jobs SET state='running',updated_at=now() WHERE id=(
        SELECT id FROM jobs WHERE state='queued' AND kind='avatar'
          AND (%s OR (payload->>'mode'='upload' AND NOT coalesce((payload->>'restyle')::boolean,false)))
        ORDER BY priority DESC,id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *""", (gpu,)).fetchone()


def fail(job, message):
    with db() as conn:
        conn.execute("UPDATE jobs SET state='failed',error=%s,updated_at=now() WHERE id=%s AND state='running'",
                     (message[:300], job["id"]))
        conn.execute("UPDATE avatars SET state='failed' WHERE job_id=%s AND state='pending'", (job["id"],))


def run_once(status):
    global last_used
    memory = gpu_memory()
    status.update(memory or {"device": None})
    usable = memory is not None and installed()
    waiting = usable and pipeline is None and memory["free_mib"] < REQUIRED_FREE_MIB
    with db() as conn:
        # Without a GPU or the model, GPU jobs are claimed only to fail them with the reason.
        job = claim(conn, gpu=not usable or not waiting)
    if not job:
        status["state"] = "waiting for GPU memory" if waiting else "idle"
        return False
    gpu_job = needs_gpu(job)
    if (gpu_job and not usable) or not DETECTOR.is_file() and not gpu_job:
        missing = not DETECTOR.is_file() or (gpu_job and not installed())
        fail(job, "The avatar model is not installed. Run ./aiuto models, then ./aiuto start." if missing
             else "No GPU is available to the avatar service.")
        return True
    status.update(state="generating", job=job["id"])
    started = time.perf_counter()
    log.info("avatar job %s started", job["id"])
    try:
        image, mouth = from_upload(job) if job["payload"].get("mode") == "upload" else generate(job)
    except Interrupted as stop:
        with db() as conn:
            if stop.reason == "live":
                conn.execute("UPDATE jobs SET state='queued',updated_at=now() WHERE id=%s AND state='running'",
                             (job["id"],))
        log.info("avatar job %s interrupted (%s)", job["id"], stop.reason)
        return True
    except Exception as exc:
        if type(exc).__name__ != "OutOfMemoryError":
            return failed(job, exc, started)
        unload("after running out of GPU memory")
        attempts = requeue_after_memory_error(job)
        log.warning("avatar job %s ran out of GPU memory (attempt %s of %s)", job["id"], attempts, MEMORY_RETRIES)
        return True
    finally:
        last_used = time.monotonic()
        status.pop("job", None)
    return finish(job, image, mouth, started)


def requeue_after_memory_error(job):
    """Put the job back in the queue, where it waits for free memory, or fail it after MEMORY_RETRIES attempts."""
    attempts = int(job["payload"].get("memory_attempts", 0)) + 1
    if attempts >= MEMORY_RETRIES:
        fail(job, f"The GPU ran out of memory {attempts} times. Another program is using it; retry when it is free.")
        with db() as conn:
            record_metric(conn, "avatar_generation", 0, ok=False)
        return attempts
    with db() as conn:
        conn.execute("""UPDATE jobs SET state='queued',updated_at=now(),
                        payload=jsonb_set(payload,'{memory_attempts}',to_jsonb(%s::int)) WHERE id=%s AND state='running'""",
                     (attempts, job["id"]))
    return attempts


def failed(job, exc, started):
    """Record a failed generation. A ValueError carries a message meant for the administrator."""
    if isinstance(exc, ValueError):
        fail(job, str(exc))
    else:
        log.warning("avatar job %s failed (%s)", job["id"], type(exc).__name__, exc_info=exc)
        fail(job, f"Generation failed ({type(exc).__name__}). Check GPU memory on the Computation page and retry.")
        unload("after a failure")
    with db() as conn:
        record_metric(conn, "avatar_generation", (time.perf_counter() - started) * 1000, ok=False)
    return True


def finish(job, image, mouth, started):
    with db() as conn:
        current = conn.execute("SELECT state FROM jobs WHERE id=%s FOR UPDATE", (job["id"],)).fetchone()
        if current and current["state"] == "running":
            conn.execute("""UPDATE avatars SET image=%s,mouth=%s,state='ready',source=NULL WHERE id=%s""",
                         (image, Jsonb(mouth), job["payload"]["avatar_id"]))
            conn.execute("UPDATE jobs SET state='done',result=%s,updated_at=now() WHERE id=%s",
                         (Jsonb([job["payload"]["avatar_id"]]), job["id"]))
        record_metric(conn, "avatar_generation", (time.perf_counter() - started) * 1000)
    log.info("avatar job %s done", job["id"])
    return True


def main():
    with db() as owner:
        if not owner.execute("SELECT pg_try_advisory_lock(506796) AS acquired").fetchone()["acquired"]:
            raise SystemExit("Another avatar service owns the queue")
        owner.commit()
        with db() as conn:
            conn.execute("UPDATE jobs SET state='queued' WHERE state='running' AND kind='avatar'")
        status, beat = {"state": "starting"}, 0.0
        while True:
            worked = False
            try:
                worked = run_once(status)
            except Exception as exc:  # Keep the loop alive across database restarts.
                log.warning("avatar loop error (%s)", type(exc).__name__)
                time.sleep(5)
            if pipeline is not None and not worked and time.monotonic() - last_used > IDLE_UNLOAD_SECONDS:
                unload()
            if time.monotonic() - beat > 10:
                try:
                    with db() as conn:
                        heartbeat(conn, "avatar", installed=installed(), loaded=pipeline is not None, **status)
                except Exception as exc:
                    log.warning("heartbeat failed (%s)", type(exc).__name__)
                beat = time.monotonic()
            if not worked:
                time.sleep(2)


if __name__ == "__main__":
    main()
