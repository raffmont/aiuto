"""Avatar library, local avatar generation requests, avatars from uploaded pictures, and per-course avatar and
voice choices."""
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints

from .auth import account, course_access, require
from .db import audit, db, record_metric
from .questions import Input
from .settings_store import effective
from . import voice

router = APIRouter(prefix="/api")
Actor = Annotated[dict, Depends(account)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
Style = Literal["stylized", "cartoon", "photorealistic"]
PALETTES = ("teal", "blue", "amber", "violet", "slate")
SHAPES = ("round", "square")
AVATAR_FIELDS = """a.id,a.name,a.style,a.origin,a.prompt,a.seed,a.config,a.mouth,a.state,a.job_id,a.created_at,a.consent,
    a.image IS NOT NULL AS has_image, j.error, j.state AS job_state"""
PICTURE_LIMIT = 10 * 1024 * 1024
PICTURE_TYPES = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpeg"}
# Image-to-image strength when an uploaded picture is redrawn: low keeps a photograph close to the original.
RESTYLE_STRENGTH = {"photorealistic": 0.35, "cartoon": 0.7, "stylized": 0.7}
PERSON = "the person in the picture"
CONSENT_STATEMENT = ("The administrator confirmed that the person shown or heard agreed to this use in AIuto, or that "
                     "the administrator holds the rights to it.")

PROMPTS = {
    "photorealistic": ("professional studio headshot photograph of {description}, friendly university tutor, "
                       "looking straight at the camera, face centered, head and shoulders, relaxed closed lips, "
                       "soft even lighting, plain light grey background, sharp focus, 85mm lens"),
    "cartoon": ("close-up cartoon character portrait of {description}, 2D animated film style, clean line art, "
                "flat colors, looking straight at the viewer, face centered and filling the frame, head and shoulders, "
                "closed lips, plain pale background"),
    "stylized": ("stylized 3D render portrait of {description}, friendly tutor character, smooth simple shapes, "
                 "soft colors, looking straight at the viewer, face centered, head and shoulders, closed lips, "
                 "plain pale background"),
}
NEGATIVE = ("text, watermark, logo, signature, open mouth, teeth, profile, side view, looking away, several people, "
            "hands, blurry, deformed face, asymmetric eyes, extra limbs, cropped head, hat covering face, "
            "full body, wide shot, standing figure, room interior, "
            "sunglasses, mask, nsfw, nudity")


def clean_description(text):
    """Keep the admin's description to plain words so it cannot restructure the prompt template."""
    words = re.sub(r"[^\w\s,.'-]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", words).strip()


class Mouth(Input):
    x: float = Field(ge=0.05, le=0.95)
    y: float = Field(ge=0.05, le=0.95)
    width: float = Field(ge=0.02, le=0.6)
    face_height: float = Field(default=0.4, ge=0.05, le=1)


class Procedural(Input):
    name: Name
    palette: Literal["teal", "blue", "amber", "violet", "slate"] = "teal"
    shape: Literal["round", "square"] = "round"


class Generation(Input):
    name: Name
    style: Style
    description: Description
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


class AvatarUpdate(Input):
    name: Name
    mouth: Mouth | None = None
    palette: Literal["teal", "blue", "amber", "violet", "slate"] | None = None
    shape: Literal["round", "square"] | None = None


def get_avatar(conn, aid, lock=False):
    row = conn.execute(f"SELECT {AVATAR_FIELDS} FROM avatars a LEFT JOIN jobs j ON j.id=a.job_id WHERE a.id=%s"
                       + (" FOR UPDATE OF a" if lock else ""), (aid,)).fetchone()
    if not row:
        raise HTTPException(404, "Avatar unavailable")
    return row


@router.get("/admin/avatars")
def avatar_library(actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        return conn.execute(f"""SELECT {AVATAR_FIELDS},
            ARRAY(SELECT c.id FROM courses c WHERE c.avatar_id=a.id AND c.archived_at IS NULL ORDER BY c.id) AS course_ids
            FROM avatars a LEFT JOIN jobs j ON j.id=a.job_id ORDER BY a.id""").fetchall()


@router.post("/admin/avatars/procedural")
def create_procedural(data: Procedural, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        row = conn.execute("""INSERT INTO avatars(name,style,origin,config,created_by)
                              VALUES (%s,'stylized','procedural',%s,%s) RETURNING id""",
                           (data.name, Jsonb({"palette": data.palette, "shape": data.shape}), actor["id"])).fetchone()
        audit(conn, actor["id"], None, "avatar.created", avatar=row["id"], origin="procedural")
        return get_avatar(conn, row["id"])


@router.post("/admin/avatars/generate")
def request_generation(data: Generation, actor: Actor):
    require(actor, "administrator")
    description = clean_description(data.description)
    if len(description) < 3:
        raise HTTPException(422, "Describe the character in a few words")
    seed = data.seed if data.seed is not None else secrets.randbelow(2**31)
    prompt = PROMPTS[data.style].format(description=description)
    with db() as conn:
        computation = effective(conn)["computation"]
        job = conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload) VALUES ('avatar',NULL,%s,-1,%s)
                              RETURNING id""", (actor["id"], Jsonb({
            "style": data.style, "prompt": prompt, "negative": NEGATIVE, "seed": seed,
            "steps": computation["avatar_steps"], "size": computation["avatar_size"]}))).fetchone()
        row = conn.execute("""INSERT INTO avatars(name,style,origin,prompt,seed,state,job_id,created_by)
                              VALUES (%s,%s,'generated',%s,%s,'pending',%s,%s) RETURNING id""",
                           (data.name, data.style, description, seed, job["id"], actor["id"])).fetchone()
        conn.execute("UPDATE jobs SET payload=payload||%s WHERE id=%s", (Jsonb({"avatar_id": row["id"]}), job["id"]))
        audit(conn, actor["id"], None, "avatar.generation_queued", avatar=row["id"], job=job["id"], style=data.style)
        return get_avatar(conn, row["id"])


def consent_record(actor, subject):
    return {"statement": CONSENT_STATEMENT, "subject": subject, "confirmed_by": actor["username"],
            "confirmed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def picture_kind(data):
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return next((kind for magic, kind in PICTURE_TYPES.items() if data.startswith(magic)), None)


@router.post("/admin/avatars/upload")
def upload_avatar(actor: Actor, file: UploadFile = File(...), name: Name = Form(...), style: Style = Form("photorealistic"),
                  redraw: bool = Form(False), description: str = Form("", max_length=300),
                  subject: str = Form("", max_length=120), consent: bool = Form(False)):
    """Avatar from an uploaded portrait. The avatar service crops it around the face, or redraws it in the style."""
    require(actor, "administrator")
    if not consent:
        raise HTTPException(422, "Confirm that the person in the picture agreed to be used as an avatar")
    if file.size is not None and file.size > PICTURE_LIMIT:
        raise HTTPException(413, "Upload a picture of up to 10 MiB")
    data = file.file.read(PICTURE_LIMIT + 1)
    if not data or len(data) > PICTURE_LIMIT:
        raise HTTPException(413, "Upload a picture of up to 10 MiB")
    if picture_kind(data) is None:
        raise HTTPException(422, "Upload a JPEG, PNG or WebP picture")
    seed = secrets.randbelow(2**31)
    payload = {"mode": "upload", "restyle": redraw, "seed": seed}
    prompt = None
    if redraw:
        prompt = clean_description(description) or PERSON
        payload.update(prompt=PROMPTS[style].format(description=prompt), negative=NEGATIVE,
                       strength=RESTYLE_STRENGTH[style])
    with db() as conn:
        computation = effective(conn)["computation"]
        payload.update(steps=computation["avatar_steps"], size=computation["avatar_size"])
        job = conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload) VALUES ('avatar',NULL,%s,-1,%s)
                              RETURNING id""", (actor["id"], Jsonb(payload))).fetchone()
        row = conn.execute("""INSERT INTO avatars(name,style,origin,prompt,seed,config,state,job_id,source,consent,created_by)
                              VALUES (%s,%s,'uploaded',%s,%s,%s,'pending',%s,%s,%s,%s) RETURNING id""",
                           (name, style, prompt, seed if redraw else None, Jsonb({"redrawn": redraw}), job["id"], data,
                            Jsonb(consent_record(actor, subject.strip() or None)), actor["id"])).fetchone()
        conn.execute("UPDATE jobs SET payload=payload||%s WHERE id=%s", (Jsonb({"avatar_id": row["id"]}), job["id"]))
        audit(conn, actor["id"], None, "avatar.upload_queued", avatar=row["id"], job=job["id"], style=style,
              redraw=redraw, bytes=len(data))
        return get_avatar(conn, row["id"])


@router.put("/admin/avatars/{aid}")
def update_avatar(aid: int, data: AvatarUpdate, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        row = get_avatar(conn, aid, lock=True)
        mouth = row["mouth"]
        config = dict(row["config"])
        if data.mouth is not None:
            if row["origin"] not in ("generated", "uploaded") or row["state"] != "ready":
                raise HTTPException(409, "Only ready portrait avatars have a mouth position")
            mouth = dict(mouth or {}, **data.mouth.model_dump(), adjusted=True)
        if row["origin"] == "procedural":
            config.update({key: value for key, value in (("palette", data.palette), ("shape", data.shape)) if value})
        conn.execute("UPDATE avatars SET name=%s,mouth=%s,config=%s WHERE id=%s",
                     (data.name, Jsonb(mouth) if mouth is not None else None, Jsonb(config), aid))
        audit(conn, actor["id"], None, "avatar.updated", avatar=aid, mouth_adjusted=data.mouth is not None)
        return get_avatar(conn, aid)


@router.post("/admin/avatars/{aid}/retry")
def retry_generation(aid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        row = get_avatar(conn, aid, lock=True)
        if row["origin"] not in ("generated", "uploaded") or row["state"] != "failed":
            raise HTTPException(409, "Only failed portrait avatars can be retried")
        old = conn.execute("SELECT payload FROM jobs WHERE id=%s", (row["job_id"],)).fetchone()
        has_source = conn.execute("SELECT source IS NOT NULL AS kept FROM avatars WHERE id=%s", (aid,)).fetchone()["kept"]
        if not old or row["origin"] == "uploaded" and not has_source:
            raise HTTPException(409, "The original request is no longer available. Create a new avatar.")
        payload = dict(old["payload"], seed=secrets.randbelow(2**31))
        job = conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload) VALUES ('avatar',NULL,%s,-1,%s)
                              RETURNING id""", (actor["id"], Jsonb(payload))).fetchone()
        conn.execute("UPDATE avatars SET state='pending',job_id=%s,seed=%s WHERE id=%s",
                     (job["id"], payload["seed"] if row["origin"] == "generated" or payload.get("restyle") else None, aid))
        audit(conn, actor["id"], None, "avatar.generation_queued", avatar=aid, job=job["id"], retry=True)
        return get_avatar(conn, aid)


@router.delete("/admin/avatars/{aid}")
def delete_avatar(aid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        row = get_avatar(conn, aid, lock=True)
        used = conn.execute("SELECT count(*) AS n FROM courses WHERE avatar_id=%s AND archived_at IS NULL",
                            (aid,)).fetchone()["n"]
        if used:
            raise HTTPException(409, f"{used} active course(s) use this avatar. Choose another avatar for them first.")
        if row["job_id"]:
            conn.execute("UPDATE jobs SET state='canceled',updated_at=now() WHERE id=%s AND state IN ('queued','running')",
                         (row["job_id"],))
        conn.execute("DELETE FROM avatars WHERE id=%s", (aid,))
        audit(conn, actor["id"], None, "avatar.deleted", avatar=aid, name=row["name"])
    return {"ok": True}


@router.get("/avatars/{aid}/image")
def avatar_image(aid: int, actor: Actor):
    with db() as conn:
        if actor["role"] == "student":
            allowed = conn.execute("""SELECT 1 FROM courses c JOIN enrollments e ON e.course_id=c.id
                                      WHERE c.avatar_id=%s AND e.student_id=%s AND c.archived_at IS NULL LIMIT 1""",
                                   (aid, actor["id"])).fetchone()
            if not allowed:
                raise HTTPException(404, "Avatar unavailable")
        row = conn.execute("SELECT image FROM avatars WHERE id=%s AND image IS NOT NULL", (aid,)).fetchone()
    if not row:
        raise HTTPException(404, "Avatar unavailable")
    return Response(bytes(row["image"]), media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})


def avatar_label(origin, config):
    """What students are told about a portrait: drawn by the image model, or a real picture animated by AIuto."""
    if origin == "generated" or origin == "uploaded" and (config or {}).get("redrawn"):
        return "generated"
    return "animated" if origin == "uploaded" else None


def presentation_view(conn, course):
    avatar = None
    if course["avatar_id"]:
        avatar = conn.execute("""SELECT id,name,style,origin,config,mouth FROM avatars
                                 WHERE id=%s AND state='ready'""", (course["avatar_id"],)).fetchone()
    if avatar:
        portrait = avatar["origin"] in ("generated", "uploaded")
        label = avatar_label(avatar["origin"], avatar["config"])
        avatar = dict(avatar, image=f"/api/avatars/{avatar['id']}/image" if portrait else None,
                      generated=portrait, label=label)
    custom = {language: voice.custom_id(course[f"voice_{language}"]) is not None for language in ("en", "it")}
    return {"avatar": avatar, "voice_en": course["voice_en"], "voice_it": course["voice_it"], "custom_voice": custom}


@router.get("/courses/{cid}/presentation")
def course_presentation(cid: int, actor: Actor):
    with db() as conn:
        return presentation_view(conn, course_access(conn, actor, cid))


class Presentation(Input):
    avatar_id: int | None = None
    voice_en: str | None = Field(default=None, max_length=40)
    voice_it: str | None = Field(default=None, max_length=40)


def checked_voice(name, language, conn=None):
    """True for the course default, an installed Kokoro voice of the language, or (with a connection) an existing
    custom voice, which serves both languages. A custom voice row is locked against deletion until commit."""
    if voice.custom_id(name) is not None:
        return bool(conn and conn.execute("SELECT 1 FROM voices WHERE id=%s FOR SHARE", (voice.custom_id(name),)).fetchone())
    try:
        return voice.valid_voice(name, language)
    except voice.VoicesUnavailable:
        raise HTTPException(503, VOICES_MISSING) from None


VOICES_MISSING = "Local speech synthesis unavailable: the voice pack is not installed. Run ./aiuto models and restart the stack."


@router.put("/admin/courses/{cid}/presentation")
def set_presentation(cid: int, data: Presentation, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        for language, name in (("en", data.voice_en), ("it", data.voice_it)):
            if not checked_voice(name, language, conn):
                raise HTTPException(422, f"Choose an installed {'Italian' if language == 'it' else 'English'} voice")
        course_access(conn, actor, cid, write=True)
        if data.avatar_id is not None and not conn.execute(
                "SELECT 1 FROM avatars WHERE id=%s AND state='ready' FOR SHARE", (data.avatar_id,)).fetchone():
            raise HTTPException(422, "Choose a ready avatar")
        course = conn.execute("""UPDATE courses SET avatar_id=%s,voice_en=%s,voice_it=%s WHERE id=%s
                                 RETURNING id,avatar_id,voice_en,voice_it""",
                              (data.avatar_id, data.voice_en, data.voice_it, cid)).fetchone()
        audit(conn, actor["id"], cid, "course.presentation_updated", avatar=data.avatar_id,
              voice_en=data.voice_en, voice_it=data.voice_it)
        return presentation_view(conn, course)


@router.get("/admin/voices")
def list_voices(actor: Actor):
    """Kokoro voices per language, plus custom voices, which can be chosen for either language."""
    require(actor, "administrator")
    result = voice.voices()
    with db() as conn:
        custom = conn.execute("""SELECT v.id,v.name,v.base_en,v.base_it,v.tau,v.speech_seconds,v.consent,v.created_at,
            ARRAY(SELECT c.id FROM courses c WHERE c.archived_at IS NULL
                  AND (c.voice_en='custom:'||v.id OR c.voice_it='custom:'||v.id) ORDER BY c.id) AS course_ids
            FROM voices v ORDER BY v.id""").fetchall()
    result["custom"] = custom
    if result["available"]:
        for language in ("en", "it"):
            result[language] += [{"id": f"custom:{row['id']}", "label": f"{row['name']} · custom voice", "default": False,
                                  "custom": True} for row in custom]
    return result


SAMPLES = {"en": "Hello. Let's begin. Can you explain what a register is used for?",
           "it": "Ciao. Iniziamo. Puoi spiegare a che cosa serve un registro?"}


class Preview(Input):
    voice: str = Field(max_length=40)
    language: Literal["en", "it"]


@router.post("/admin/voices/preview")
def preview_voice(data: Preview, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        if not checked_voice(data.voice, data.language, conn):
            raise HTTPException(422, "Choose an installed voice")
        name, custom = voice.resolve(conn, data.voice, data.language)
    started = time.perf_counter()
    try:
        if custom and "unavailable" in custom:
            raise voice.ConverterUnavailable(custom["unavailable"])
        audio = voice.synthesize(SAMPLES[data.language], data.language, name, custom)
    except voice.ConverterUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Local speech synthesis unavailable. Run ./aiuto models and restart the stack.") from exc
    with db() as conn:
        record_metric(conn, "tts_preview", (time.perf_counter() - started) * 1000, language=data.language)
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
