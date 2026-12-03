import os
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .auth import account, require
from .db import db

TRANSCRIPT_DAYS = max(0, min(30, int(os.getenv("AIUTO_TRANSCRIPT_DAYS", "0"))))
PRACTICE_DAYS = int(os.getenv("AIUTO_PRACTICE_DAYS", "180"))
AUDIT_DAYS = int(os.getenv("AIUTO_AUDIT_DAYS", "365"))
if not (1 <= PRACTICE_DAYS <= 3650 and 1 <= AUDIT_DAYS <= 3650):
    raise ValueError("Practice and audit retention must be between 1 and 3650 days")

router = APIRouter(prefix="/api/privacy")
Actor = Annotated[dict, Depends(account)]


@router.get("/export")
def export_personal_data(actor: Actor):
    with db() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        user = actor["id"]
        report = {
            "account": conn.execute("SELECT id,username,display_name,email,role FROM accounts WHERE id=%s",
                                    (user,)).fetchone(),
            "identities": conn.execute("""SELECT provider,tenant,subject FROM sso_identities WHERE actor=%s
                                         ORDER BY provider,tenant""", (user,)).fetchall(),
            "courses_owned": conn.execute("SELECT id,title FROM courses WHERE owner=%s ORDER BY id", (user,)).fetchall(),
            "courses_assigned": conn.execute("""SELECT c.id,c.title FROM courses c JOIN course_professors p ON c.id=p.course_id
                                                WHERE p.professor_id=%s ORDER BY c.id""", (user,)).fetchall(),
            "enrollments": conn.execute("SELECT course_id FROM enrollments WHERE student_id=%s ORDER BY course_id",
                                        (user,)).fetchall(),
            "recorded_actions": conn.execute(
                "SELECT course_id,action,at FROM audit WHERE actor=%s ORDER BY id", (user,)).fetchall(),
        }
        if actor["role"] == "student":
            report["practice"] = conn.execute("""SELECT id,course_id,mode,input_mode,language,state,consent,created_at
                                                 FROM exams WHERE student_id=%s ORDER BY id""", (user,)).fetchall()
            report["answers"] = conn.execute("""SELECT t.exam_id,t.position,t.attempt,
                CASE WHEN e.mode='training' OR e.state='finished' THEN t.scores END AS scores,
                CASE WHEN e.mode='training' OR e.state='finished' THEN t.feedback END AS feedback,
                CASE WHEN %s > 0 AND e.consent AND t.transcript_expires>now() THEN t.transcript END AS transcript
                FROM turns t JOIN exams e ON e.id=t.exam_id WHERE e.student_id=%s
                ORDER BY t.exam_id,t.position,t.attempt""", (TRANSCRIPT_DAYS, user)).fetchall()
    return JSONResponse(jsonable_encoder(report), headers={
        "Content-Disposition": 'attachment; filename="aiuto-personal-data.json"',
    })


@router.delete("/transcripts")
def withdraw_transcripts(actor: Actor):
    require(actor, "student")
    with db() as conn:
        conn.execute("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (actor["id"],))
        conn.execute("UPDATE exams SET consent=false WHERE student_id=%s AND consent", (actor["id"],))
        conn.execute("""UPDATE turns t SET transcript=NULL,transcript_expires=NULL FROM exams e
                        WHERE t.exam_id=e.id AND e.student_id=%s AND t.transcript IS NOT NULL""", (actor["id"],))
    return {"ok": True}
