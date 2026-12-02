from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from psycopg.types.json import Jsonb

from . import moodle
from .auth import account, course_access, require
from .db import audit, db
from .questions import Blankless, Input, Item, evidence_ok, public_item

router = APIRouter(prefix="/api/courses")
Actor = Annotated[dict, Depends(account)]


def insert_version(conn, actor_id, cid, item, objective_id, parent=None, flags=None):
    if parent is None:
        qid = conn.execute("INSERT INTO questions(course_id) VALUES (%s) RETURNING id", (cid,)).fetchone()["id"]
    else:
        qid = parent["question_id"]
    duplicate = conn.execute(
        """SELECT id FROM versions WHERE course_id=%s AND question_id<>%s
           AND lower(regexp_replace(item->>'prompt','[^[:alnum:]]','','g'))=
               lower(regexp_replace(%s,'[^[:alnum:]]','','g')) LIMIT 1""", (cid, qid, item.prompt)
    ).fetchone()
    flags = dict(flags or {}, duplicate=duplicate["id"] if duplicate else None,
                 exact_evidence=evidence_ok(conn, cid, item))
    row = conn.execute("""INSERT INTO versions(course_id,question_id,parent_id,objective_id,item,flags)
                          VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                       (cid, qid, parent["id"] if parent else None, objective_id,
                        Jsonb(item.model_dump()), Jsonb(flags))).fetchone()
    audit(conn, actor_id, cid, "version.created", version=row["id"])
    return row


class Version(Input):
    item: Item
    objective_id: int | None = None
    parent_id: int | None = None


@router.post("/{cid}/versions")
def create_version(cid: int, data: Version, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        parent = None if data.parent_id is None else conn.execute(
            "SELECT * FROM versions WHERE course_id=%s AND id=%s", (cid, data.parent_id)
        ).fetchone()
        if data.parent_id is not None and not parent:
            raise HTTPException(404, "Version unavailable")
        return insert_version(conn, actor["id"], cid, data.item, data.objective_id, parent)


class Action(Input):
    action: Literal["approve", "reject", "publish", "retire"]
    rationale: Blankless | None = None


@router.post("/{cid}/versions/{vid}/action")
def version_action(cid: int, vid: int, data: Action, actor: Actor):
    require(actor, "professor")
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        version = conn.execute("SELECT * FROM versions WHERE course_id=%s AND id=%s FOR UPDATE",
                               (cid, vid)).fetchone()
        if not version:
            raise HTTPException(404, "Version unavailable")
        if data.action in {"approve", "reject"}:
            if version["status"] != "draft":
                raise HTTPException(409, "Only draft versions can be reviewed")
            flags = version["flags"]
            needs_validation = not flags.get("exact_evidence") or flags.get("ambiguity") or flags.get("duplicate")
            needs_validation = needs_validation or flags.get("grounded") is False
            needs_validation = needs_validation or (
                version["item"]["kind"] == "truefalse" and flags.get("truth_verified") is not True
            )
            if data.action == "approve" and needs_validation and not data.rationale:
                raise HTTPException(422, "Document the professor’s validation before approval")
            state = "approved" if data.action == "approve" else "rejected"
            conn.execute("UPDATE versions SET status=%s WHERE id=%s", (state, vid))
        elif data.action == "publish":
            if version["status"] != "approved":
                raise HTTPException(409, "Approve the version before publication")
            conn.execute("INSERT INTO publications(version_id,course_id) VALUES (%s,%s)", (vid, cid))
        else:
            updated = conn.execute("""UPDATE publications SET retired_at=now() WHERE version_id=%s
                                      AND retired_at IS NULL RETURNING version_id""", (vid,)).fetchone()
            if not updated:
                raise HTTPException(409, "Only active publications can be retired")
        audit(conn, actor["id"], cid, "version." + data.action, version=vid, rationale=data.rationale)
    return {"ok": True}


@router.get("/{cid}/written")
def written(cid: int, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid)
        rows = conn.execute("""SELECT v.item FROM versions v JOIN publications p ON p.version_id=v.id
                              WHERE p.course_id=%s AND p.retired_at IS NULL AND v.item->>'kind'<>'oral'
                              ORDER BY v.id""", (cid,)).fetchall()
        return [public_item(row["item"]) for row in rows]


@router.get("/{cid}/moodle.xml")
def export_moodle(cid: int, actor: Actor):
    require(actor, "administrator", "professor", "auditor")
    with db() as conn:
        course_access(conn, actor, cid)
        rows = conn.execute("""SELECT v.item FROM versions v JOIN publications p ON p.version_id=v.id
                              WHERE p.course_id=%s AND p.retired_at IS NULL ORDER BY v.item->>'category',v.id""",
                           (cid,)).fetchall()
        audit(conn, actor["id"], cid, "moodle.exported", count=len(rows))
    return Response(moodle.exported([row["item"] for row in rows]), media_type="application/xml",
                    headers={"Content-Disposition": 'attachment; filename="aiuto-moodle.xml"'})


class Generate(Input):
    objective_id: int
    kinds: list[Literal["oral", "single", "multiple", "truefalse", "essay"]] = Field(min_length=1, max_length=12)
    language: Literal["en", "it"]
    difficulty: Literal["introductory", "intermediate", "advanced"] = "intermediate"


@router.post("/{cid}/generation")
def generate(cid: int, data: Generate, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        mapped = conn.execute("""SELECT 1 FROM objective_sources m JOIN sources s ON m.source_id=s.id
                                 WHERE m.course_id=%s AND m.objective_id=%s AND NOT s.scope_only LIMIT 1""",
                              (cid, data.objective_id)).fetchone()
        if not mapped:
            raise HTTPException(422, "Map at least one teaching source to this objective")
        row = conn.execute("""INSERT INTO jobs(kind,course_id,actor,payload) VALUES ('generate',%s,%s,%s)
                              RETURNING id""", (cid, actor["id"], Jsonb(data.model_dump()))).fetchone()
        audit(conn, actor["id"], cid, "job.queued", job=row["id"])
    return row


@router.post("/{cid}/jobs/{jid}/cancel")
def cancel(cid: int, jid: int, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        result = conn.execute("""UPDATE jobs SET state='canceled',updated_at=now() WHERE course_id=%s AND id=%s
                                 AND kind='generate' AND state IN ('queued','running') RETURNING id""",
                              (cid, jid)).fetchone()
        if not result:
            raise HTTPException(409, "Job is no longer pending")
        audit(conn, actor["id"], cid, "job.canceled", job=jid)
    return {"ok": True}
