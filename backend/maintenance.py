"""Scheduled database retention, independent of inference and GPU availability."""
import time

from .db import db
from .privacy import AUDIT_DAYS, PRACTICE_DAYS, TRANSCRIPT_DAYS


def sweep(conn):
    conn.execute("DELETE FROM login_sessions WHERE expires_at<=now()")
    conn.execute("DELETE FROM sso_flows WHERE expires_at<=now()")
    conn.execute("""UPDATE exams SET state='stopped', revision=revision+1, followup=NULL
                    WHERE state NOT IN ('stopped','finished','error')
                    AND created_at<now()-interval '2 hours'""")
    conn.execute("""DELETE FROM exams WHERE state IN ('stopped','finished','error')
                    AND created_at<=now()-%s*interval '1 day'""", (PRACTICE_DAYS,))
    if TRANSCRIPT_DAYS == 0:
        conn.execute("UPDATE exams SET consent=false WHERE consent")
    conn.execute("""UPDATE turns SET transcript=NULL,transcript_expires=NULL
                    WHERE transcript_expires IS NOT NULL AND (%s=0 OR transcript_expires<=now())""",
                 (TRANSCRIPT_DAYS,))
    conn.execute("DELETE FROM audit WHERE at<=now()-%s*interval '1 day'", (AUDIT_DAYS,))


def main():
    while True:
        with db() as conn:
            sweep(conn)
        time.sleep(30)


if __name__ == "__main__":
    main()
