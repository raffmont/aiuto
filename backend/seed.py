import hashlib
import os
from pathlib import Path

from psycopg.types.json import Jsonb

from .auth import password_hash
from .bank import insert_version
from .db import audit, db, migrate
from .questions import Item, rubric

USERS = {
    "admin": ("administrator", "AIUTO_ADMIN_PASSWORD"),
    "professor": ("professor", "AIUTO_PROFESSOR_PASSWORD"),
    "student": ("student", "AIUTO_STUDENT_PASSWORD"),
    "auditor": ("auditor", "AIUTO_AUDITOR_PASSWORD"),
}

EN = [
    ("oral", "Registers and memory", "Explain how a load and a store move data in RISC-V.",
     "A load moves a value from memory into a register, and a store copies a register value into memory.",
     3, [], "Which one changes the contents of memory?"),
    ("oral", "Memory latency", "Why does a cache miss typically take longer than a cache hit?",
     "A miss requires accessing a lower level of the memory hierarchy. A hit is served directly from cache.",
     5, [], "Where does the system look for the data after a miss?"),
    ("single", "Constant zero", "Which RISC-V register always reads as zero?", "x0", 1,
     [("x0", 100), ("x1", 0), ("x2", 0), ("x31", 0)], ""),
    ("multiple", "Memory operations", "Select both operations that explicitly transfer data between registers and memory.",
     "Load and store.", 0, [("Load", 50), ("Store", 50), ("Register addition", -50)], ""),
    ("truefalse", "Reusing the same datum", "Temporal locality concerns the likely reuse of the same datum soon.",
     "True.", 4, [("true", 100), ("false", 0)], ""),
    ("essay", "Contiguous data", "Explain how fetching a cache line can help a program that reads nearby addresses.",
     "A line carries contiguous bytes, so a single fill can also bring nearby data into cache.", 6, [], ""),
]
IT = [
    ("oral", "Registri e memoria", "Spiega come le istruzioni load e store trasferiscono dati in RISC-V.",
     "Una load trasferisce un valore dalla memoria a un registro. Una store trasferisce un valore da un registro alla memoria.",
     3, [], "Quale delle due istruzioni modifica il contenuto della memoria?"),
    ("oral", "Latenza della memoria", "Perché un miss in cache è generalmente più lento di un hit?",
     "Un miss richiede l'accesso a un livello inferiore della gerarchia, mentre un hit è servito dalla cache.",
     5, [], "Dove viene cercato il dato dopo un miss?"),
    ("single", "Valore costante", "Quale registro di RISC-V restituisce sempre zero?", "x0", 1,
     [("x0", 100), ("x1", 0), ("x2", 0), ("x31", 0)], ""),
    ("multiple", "Operazioni di memoria", "Seleziona entrambe le operazioni che trasferiscono dati tra memoria e registri.",
     "Caricamento e memorizzazione.", 0, [("Caricamento", 50), ("Memorizzazione", 50), ("Somma tra registri", -50)], ""),
    ("truefalse", "Riutilizzo di un dato", "La località temporale riguarda il probabile riutilizzo dello stesso dato a breve.",
     "Vero.", 4, [("true", 100), ("false", 0)], ""),
    ("essay", "Dati vicini", "Spiega come il caricamento di una linea può aiutare un programma che legge indirizzi vicini.",
     "La linea contiene byte contigui, quindi un accesso può caricare in cache anche dati vicini.", 6, [], ""),
]


def seed():
    migrate()
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(506795)")
        actors = {}
        for username, (role, env) in USERS.items():
            existing = conn.execute("SELECT id FROM accounts WHERE username=%s", (username,)).fetchone()
            if existing is None:
                password = os.getenv(env, "")
                if len(password) < 14:
                    raise RuntimeError(f"Configure a strong {env} in .env")
                existing = conn.execute("INSERT INTO accounts(username,password_hash,role) VALUES (%s,%s,%s) RETURNING id",
                                        (username, password_hash(password), role)).fetchone()
            actors[username] = existing["id"]
        owner = actors["professor"]
        title = "Computer Architecture"
        seeded = conn.execute("""SELECT 1 FROM courses c JOIN fixture_seeds s ON c.id=s.course_id
            WHERE c.owner=%s LIMIT 1""", (owner,)).fetchone()
        if seeded:
            return
        course = conn.execute("INSERT INTO courses(title,owner,synthetic) VALUES (%s,%s,true) RETURNING id",
                              (title, owner)).fetchone()["id"]
        conn.execute("INSERT INTO enrollments VALUES (%s,%s)", (course, actors["student"]))
        year = conn.execute("INSERT INTO years(course_id,label) VALUES (%s,'Demo academic year') RETURNING id",
                            (course,)).fetchone()["id"]
        topic = conn.execute("INSERT INTO topics(course_id,year_id,label) VALUES (%s,%s,'RISC-V and memory') RETURNING id",
                             (course, year)).fetchone()["id"]
        objective = conn.execute("""INSERT INTO objectives(course_id,topic_id,description) VALUES
            (%s,%s,'Explain RISC-V registers and memory transfers, locality, and cache behavior.') RETURNING id""",
                                 (course, topic)).fetchone()["id"]
        for filename, title, scope in [("syllabus.md", "Synthetic syllabus", True),
                                       ("architecture.md", "Synthetic architecture notes", False)]:
            data = (Path("fixtures") / filename).read_bytes()
            body = data.decode()
            source = conn.execute("""INSERT INTO sources(course_id,title,provenance,kind,sha256,body,scope_only)
               VALUES (%s,%s,%s,'markdown',%s,%s,%s) RETURNING id""",
                                  (course, title, "fixtures/" + filename, hashlib.sha256(data).hexdigest(),
                                   body, scope)).fetchone()["id"]
            conn.execute("INSERT INTO objective_sources VALUES (%s,%s,%s)", (course, objective, source))
        quotes = [line for line in body.splitlines() if line and not line.startswith("#")]
        for language, entries, offset in [("en", EN, 0), ("it", IT, 7)]:
            for kind, title, prompt, answer, index, options, followup in entries:
                item = Item(kind=kind, language=language, title=title, prompt=prompt, answer=answer,
                            rubric=rubric(language), options=[{"text": text, "fraction": value} for text, value in options],
                            followups=[followup] if followup else [], evidence=[{"source_id": source, "quote": quotes[index + offset]}],
                            category="$course$/top/Synthetic architecture")
                version = insert_version(conn, owner, course, item, objective, flags={"fixture": True})["id"]
                if not conn.execute("SELECT flags->>'exact_evidence' AS exact FROM versions WHERE id=%s",
                                    (version,)).fetchone()["exact"] == "true":
                    raise RuntimeError("Seed fixture has invalid evidence")
                conn.execute("UPDATE versions SET status='approved' WHERE id=%s", (version,))
                audit(conn, owner, course, "version.approve", version=version, rationale="Reviewed synthetic fixture")
                conn.execute("INSERT INTO publications(version_id,course_id) VALUES (%s,%s)", (version, course))
                audit(conn, owner, course, "version.publish", version=version)
        raw_moodle = Path("fixtures/mixed.xml").read_bytes()
        from .moodle import imported
        _, flagged = imported(raw_moodle, "en")
        conn.execute("INSERT INTO imports(course_id,name,kind,details) VALUES (%s,'mixed.xml','moodle',%s)",
                     (course, Jsonb({"imported": 0, "flagged": flagged, "fixture": True})))
        conn.execute("INSERT INTO fixture_seeds VALUES (%s)", (course,))
        audit(conn, owner, course, "course.seeded", versions=12)


if __name__ == "__main__":
    seed()
