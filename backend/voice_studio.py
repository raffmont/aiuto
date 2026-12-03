"""Custom course voices created from speech samples.

The samples are decoded and trimmed to voiced speech in memory, the voice service computes a speaker embedding
from them, and only that embedding is stored, with the consent record. In spoken practice Kokoro speaks with the
closest base voice of the language and the voice service re-voices it with the embedding.
"""
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from psycopg.types.json import Jsonb
from pydantic import Field

from .auth import account, require
from .avatars import VOICES_MISSING, Name, consent_record
from .db import audit, db
from .questions import Input
from . import voice

router = APIRouter(prefix="/api")
Actor = Annotated[dict, Depends(account)]
SAMPLE_FILE_LIMIT = 25 * 1024 * 1024
SAMPLE_FILES = 10
VOICE_FIELDS = "id,name,base_en,base_it,tau,speech_seconds,consent,created_at"


def read_samples(files):
    """Voiced speech from the uploaded samples, at most the converter's limit, and its duration in seconds."""
    if not files or len(files) > SAMPLE_FILES:
        raise HTTPException(422, f"Upload between 1 and {SAMPLE_FILES} speech samples")
    pieces = []
    for upload in files:
        data = upload.file.read(SAMPLE_FILE_LIMIT + 1)
        if not data:
            raise HTTPException(422, "A speech sample is empty")
        if len(data) > SAMPLE_FILE_LIMIT:
            raise HTTPException(413, "Each speech sample can be at most 25 MiB")
        speech, _ = voice.voiced(voice.decode_sample(data))
        pieces.append(speech)
    speech = np.concatenate(pieces)[:voice.SAMPLE_LIMIT_SECONDS * voice.CONVERTER_RATE]
    seconds = round(len(speech) / voice.CONVERTER_RATE, 1)
    if seconds < voice.MIN_SPEECH_SECONDS:
        raise HTTPException(422, f"The samples contain {seconds:g} s of speech. Record at least "
                                 f"{voice.MIN_SPEECH_SECONDS} s; 30 to 60 s of clear reading works best.")
    return speech, seconds


def converter_call(task, *args):
    try:
        return task(*args)
    except voice.ConverterUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/admin/voices/custom")
def create_voice(actor: Actor, files: list[UploadFile] = File(...), name: Name = Form(...),
                 speaker: str = Form(..., min_length=1, max_length=120), consent: bool = Form(False)):
    require(actor, "administrator")
    if not consent:
        raise HTTPException(422, "Confirm that the speaker agreed to have a synthetic voice made from their speech")
    if not voice.voices()["available"]:
        raise HTTPException(503, VOICES_MISSING)
    # Decode and analyse without a transaction open; only the embedding is kept.
    speech, seconds = read_samples(files)
    embedding = converter_call(voice.embed, speech)
    del speech
    with db() as conn:  # base voice embeddings are computed once and stored, in their own transaction
        bases = {language: converter_call(voice.closest_base, conn, embedding, language) for language in ("en", "it")}
    with db() as conn:
        row = conn.execute(f"""INSERT INTO voices(name,embedding,base_en,base_it,speech_seconds,consent,created_by)
                               VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {VOICE_FIELDS}""",
                           (name, embedding, bases["en"], bases["it"], seconds,
                            Jsonb(consent_record(actor, speaker.strip())), actor["id"])).fetchone()
        audit(conn, actor["id"], None, "voice.created", voice=row["id"], samples=len(files), speech_seconds=seconds,
              base_en=bases["en"], base_it=bases["it"])
        return dict(row, course_ids=[])


class VoiceUpdate(Input):
    name: Name
    base_en: str = Field(max_length=40)
    base_it: str = Field(max_length=40)
    tau: float = Field(default=0.3, ge=0.1, le=1.0)


@router.put("/admin/voices/custom/{vid}")
def update_voice(vid: int, data: VoiceUpdate, actor: Actor):
    require(actor, "administrator")
    listed = voice.voices()
    for language, name in (("en", data.base_en), ("it", data.base_it)):
        if not any(row["id"] == name for row in listed[language]):
            raise HTTPException(422, f"Choose an installed {'Italian' if language == 'it' else 'English'} base voice")
    with db() as conn:
        for name in (data.base_en, data.base_it):  # compute and store a new base embedding outside the update
            converter_call(voice.base_embedding, conn, name)
    with db() as conn:
        row = conn.execute(f"""UPDATE voices SET name=%s,base_en=%s,base_it=%s,tau=%s WHERE id=%s
                               RETURNING {VOICE_FIELDS}""", (data.name, data.base_en, data.base_it, data.tau, vid)).fetchone()
        if not row:
            raise HTTPException(404, "Voice unavailable")
        audit(conn, actor["id"], None, "voice.updated", voice=vid, base_en=data.base_en, base_it=data.base_it, tau=data.tau)
        return row


@router.delete("/admin/voices/custom/{vid}")
def delete_voice(vid: int, actor: Actor):
    require(actor, "administrator")
    reference = f"custom:{vid}"
    with db() as conn:
        row = conn.execute("SELECT name FROM voices WHERE id=%s FOR UPDATE", (vid,)).fetchone()
        if not row:
            raise HTTPException(404, "Voice unavailable")
        used = conn.execute("""SELECT count(*) AS n FROM courses WHERE archived_at IS NULL AND (voice_en=%s OR voice_it=%s)""",
                            (reference, reference)).fetchone()["n"]
        if used:
            raise HTTPException(409, f"{used} active course(s) use this voice. Choose another voice for them first.")
        # Archived courses return to the default voice; the embedding is removed for good.
        conn.execute("UPDATE courses SET voice_en=NULL WHERE voice_en=%s", (reference,))
        conn.execute("UPDATE courses SET voice_it=NULL WHERE voice_it=%s", (reference,))
        conn.execute("DELETE FROM voices WHERE id=%s", (vid,))
        audit(conn, actor["id"], None, "voice.deleted", voice=vid, name=row["name"])
    return {"ok": True}

