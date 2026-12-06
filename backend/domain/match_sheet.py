from psycopg.types.json import Jsonb

from core.errors import DomainError


def save(conn, request_id, matches):
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO course_match(request_id,course_code,rank,score,evidence,exclusions) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            [
                (request_id, row["course_code"], rank, row["score"], Jsonb(row["evidence"]), row["exclusions"])
                for rank, row in enumerate(matches, 1)
            ],
        )


def for_review(conn, request_id):
    return conn.execute(
        "SELECT m.course_code,m.rank,m.score,m.evidence,m.exclusions,c.title,c.locale,c.semester,c.credits "
        "FROM course_match m JOIN partner_course c ON c.code=m.course_code "
        "WHERE m.request_id=%s ORDER BY m.rank", (request_id,)
    ).fetchall()


def has_candidate(conn, request_id, code):
    return conn.execute(
        "SELECT 1 FROM course_match WHERE request_id=%s AND course_code=%s",
        (request_id, code),
    ).fetchone() is not None


def store_concepts(conn, request_id, concepts):
    conn.execute(
        "UPDATE equivalency_request SET concepts=%s WHERE id=%s",
        (Jsonb(sorted(concepts)), request_id),
    )


def save_plan(conn, request_id, primary, backup):
    with conn.cursor() as cursor:
        cursor.execute("DELETE FROM course_plan WHERE request_id=%s", (request_id,))
        rows = [(request_id, "primary", code, rank) for rank, code in enumerate(primary, 1)]
        if backup is not None:
            rows.append((request_id, "backup", backup, 1))
        cursor.executemany(
            "INSERT INTO course_plan(request_id,role,course_code,rank) VALUES (%s,%s,%s,%s)",
            rows,
        )


def plan_codes(conn, request_id):
    rows = conn.execute(
        "SELECT role,course_code,rank FROM course_plan WHERE request_id=%s ORDER BY role,rank",
        (request_id,),
    ).fetchall()
    primary = [row["course_code"] for row in rows if row["role"] == "primary"]
    backup_rows = [row["course_code"] for row in rows if row["role"] == "backup"]
    return primary, (backup_rows[0] if backup_rows else None)


def plan_sheet(conn, request_id):
    primary, backup = plan_codes(conn, request_id)
    if not primary:
        return {"primary": [], "backup": None, "feasible": False}

    def expand(codes):
        if not codes:
            return []
        return conn.execute(
            "SELECT code,title,locale,credits,semester,campus,exchange_open "
            "FROM partner_course WHERE code = ANY(%s) ORDER BY array_position(%s, code)",
            (codes, codes),
        ).fetchall()

    primary_rows = expand(primary)
    backup_row = None
    if backup is not None:
        backup_row = conn.execute(
            "SELECT code,title,locale,credits,semester,campus,exchange_open "
            "FROM partner_course WHERE code=%s", (backup,),
        ).fetchone()
    return {
        "feasible": True,
        "primary": primary_rows,
        "total_credits": sum(row["credits"] for row in primary_rows),
        "course_count": len(primary_rows),
        "backup": backup_row,
    }


def register_closure(conn, code, reason, actor):
    # Lock the catalog row so a concurrent submission's FOR UPDATE must wait
    # for this registration to commit before running its own closure check.
    course = conn.execute(
        "SELECT 1 FROM partner_course WHERE code=%s FOR UPDATE", (code,),
    ).fetchone()
    if course is None:
        raise DomainError(404, "Partner course not found")
    return conn.execute(
        "INSERT INTO course_closure(course_code,reason,registered_by) VALUES (%s,%s,%s) "
        "ON CONFLICT (course_code) DO UPDATE SET reason=EXCLUDED.reason, "
        "registered_by=EXCLUDED.registered_by, registered_at=now() "
        "RETURNING course_code,reason,registered_by,registered_at",
        (code, reason, actor),
    ).fetchone()


def list_closures(conn):
    return conn.execute(
        "SELECT course_code,reason,registered_by,registered_at FROM course_closure ORDER BY course_code"
    ).fetchall()


def closure_codes(conn):
    return {
        row["course_code"]
        for row in conn.execute("SELECT course_code FROM course_closure").fetchall()
    }
