"""Exercise avatars from uploaded pictures and custom voices from speech samples on an isolated, model-enabled stack.

Synthetic inputs only. The "uploaded picture" is an SDXL portrait of an imaginary person that this script first
generates through the API, then places off-centre on a larger canvas, stored sideways with an EXIF orientation
tag. The "speech samples" are WAV files synthesized with a Kokoro voice (see docs/development.md for the command).

    python3 tests/presentation_check.py URL SAMPLE.wav [SAMPLE.wav ...] < "$AIUTO_ENV_FILE"

Needs Pillow on the machine that runs it. Passwords are read from stdin and never printed. Prints JSON lines.
"""
import http.cookiejar
import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

from PIL import Image

base, samples = sys.argv[1].rstrip("/"), sys.argv[2:]
passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
csrf = ""


def call(path, method="GET", body=None, files=None, fields=None, raw=False):
    headers = {"Origin": base}
    if method != "GET":
        headers["X-CSRF-Token"] = csrf
    data = None
    if files is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (fields or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, filename, content, kind in files:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                         f"Content-Type: {kind}\r\n\r\n".encode() + content + b"\r\n")
        data = b"".join(parts) + f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + "/api" + path, data=data, headers=headers, method=method)
    try:
        with opener.open(request, timeout=600) as response:
            content = response.read()
            return response.status, content if raw else json.loads(content)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def report(step, **values):
    print(json.dumps({"data": "synthetic", "step": step, **values}), flush=True)


def wait_ready(avatar_id, limit=900):
    started = time.monotonic()
    while time.monotonic() - started < limit:
        row = next(row for row in call("/admin/avatars")[1] if row["id"] == avatar_id)
        if row["state"] != "pending":
            return row, round(time.monotonic() - started, 1)
        time.sleep(2)
    raise SystemExit(f"avatar {avatar_id} still pending after {limit} s")


status, me = call("/login", "POST", {"username": "admin", "password": passwords["AIUTO_ADMIN_PASSWORD"]})
assert status == 200, status
csrf = call("/me")[1]["csrf"]

# 1. A portrait of an imaginary person to use as the uploaded picture.
status, row = call("/admin/avatars/generate", "POST", {"name": "Synthetic source portrait", "style": "photorealistic",
                   "description": "an imaginary friendly middle-aged engineer with short dark hair", "seed": 4242})
source, seconds = wait_ready(row["id"])
report("source portrait", state=source["state"], seconds=seconds, error=source["error"])
portrait = Image.open(io.BytesIO(call(f"/avatars/{source['id']}/image", raw=True)[1])).convert("RGB")

# 2. Off-centre on a 2400x1700 canvas, stored rotated with EXIF orientation 6 (view rotated 90 degrees clockwise).
canvas = Image.new("RGB", (2400, 1700), (214, 220, 226))
canvas.paste(portrait.resize((900, 900)), (1300, 420))
stored = canvas.rotate(90, expand=True)
exif = Image.Exif()
exif[0x0112] = 6
buffer = io.BytesIO()
stored.save(buffer, format="JPEG", quality=90, exif=exif)
picture = buffer.getvalue()


def upload(name, consent=True, redraw=False, style="photorealistic", content=picture, kind="image/jpeg"):
    return call("/admin/avatars/upload", "POST", files=[("file", "synthetic.jpg", content, kind)], fields={
        "name": name, "style": style, "redraw": str(redraw).lower(), "consent": str(consent).lower(),
        "subject": "imaginary person (synthetic)", "description": ""})


status, refused = upload("Synthetic no consent", consent=False)
report("upload without consent", status=status, detail=refused.get("detail"))
status, refused = upload("Synthetic gif", content=b"GIF89a" + bytes(64), kind="image/gif")
report("upload of a GIF", status=status, detail=refused.get("detail"))

status, row = upload("Synthetic uploaded photo")
uploaded, seconds = wait_ready(row["id"])
report("upload as is", status=status, state=uploaded["state"], seconds=seconds, error=uploaded["error"],
       mouth=uploaded["mouth"] and {key: uploaded["mouth"][key] for key in ("x", "y", "width", "face_height", "score")})

status, row = upload("Synthetic redrawn cartoon", redraw=True, style="cartoon")
redrawn, seconds = wait_ready(row["id"])
report("upload redrawn as cartoon", status=status, state=redrawn["state"], seconds=seconds, error=redrawn["error"],
       mouth=redrawn["mouth"] and {key: redrawn["mouth"][key] for key in ("x", "y", "width", "face_height", "score")})

# 3. A custom voice from synthetic speech samples.
files = [("files", f"sample-{index}.wav", open(path, "rb").read(), "audio/wav") for index, path in enumerate(samples)]
status, refused = call("/admin/voices/custom", "POST", files=files, fields={"name": "x", "speaker": "x", "consent": "false"})
report("voice without consent", status=status, detail=refused.get("detail"))
started = time.monotonic()
status, created = call("/admin/voices/custom", "POST", files=files,
                       fields={"name": "Synthetic custom voice", "speaker": "Kokoro voice (synthetic)", "consent": "true"})
report("voice created", status=status, seconds=round(time.monotonic() - started, 1),
       **({key: created[key] for key in ("id", "base_en", "base_it", "speech_seconds", "tau")} if status == 200 else created))
started = time.monotonic()
status, again = call("/admin/voices/custom", "POST", files=files[:1],
                     fields={"name": "Synthetic second voice", "speaker": "Kokoro voice (synthetic)", "consent": "true"})
report("second voice (base embeddings cached)", status=status, seconds=round(time.monotonic() - started, 1),
       detail=again.get("detail"))

# 4. Preview timings: Kokoro alone and with the custom voice, five times each.
for voice_id in ("af_heart", f"custom:{created['id']}"):
    for language in ("en", "it"):
        if language == "it" and voice_id == "af_heart":
            voice_id = "if_sara"
        times = []
        for _ in range(5):
            started = time.monotonic()
            status, audio = call("/admin/voices/preview", "POST", {"voice": voice_id, "language": language}, raw=True)
            times.append(round((time.monotonic() - started) * 1000))
        report("preview", voice=voice_id, language=language, status=status, wav=audio[:4] == b"RIFF", ms=times)

# 5. A course using the uploaded avatar and the custom voice.
course = call("/admin/courses")[1][0]
status, view = call(f"/admin/courses/{course['id']}/presentation", "PUT", {
    "avatar_id": uploaded["id"], "voice_en": f"custom:{created['id']}", "voice_it": f"custom:{created['id']}"})
report("course presentation", status=status, label=view["avatar"]["label"], custom_voice=view["custom_voice"])
status, refused = call(f"/admin/voices/custom/{created['id']}", "DELETE")
report("delete a voice in use", status=status, detail=refused.get("detail"))
