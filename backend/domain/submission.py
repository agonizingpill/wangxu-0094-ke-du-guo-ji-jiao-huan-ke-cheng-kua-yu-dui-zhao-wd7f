from core.errors import DomainError
from domain import briefs, catalog, match_sheet


def _valid_configurations(primary, backup):
    """The stored plan, plus every one-for-one backup swap of it."""
    configurations = {tuple(sorted(primary))}
    if backup is not None:
        for dropped in primary:
            swapped = tuple(sorted(code for code in primary if code != dropped) + [backup])
            configurations.add(swapped)
    return configurations


def _live_issues(conn, brief, codes):
    rows = conn.execute(
        "SELECT code,credits,semester,exchange_open FROM partner_course "
        "WHERE code = ANY(%s) FOR UPDATE", (codes,),
    ).fetchall()
    by_code = {row["code"]: row for row in rows}
    issues = []
    if len(by_code) != len(codes):
        issues.append("course_missing")
        return issues
    if conn.execute(
        "SELECT 1 FROM course_closure WHERE course_code = ANY(%s) LIMIT 1", (codes,),
    ).fetchone():
        issues.append("course_closure_registered")
    for row in rows:
        if not row["exchange_open"]:
            issues.append("exchange_closed")
        if row["semester"] != brief["semester"]:
            issues.append("semester_mismatch")
    if sum(row["credits"] for row in rows) < brief["minimum_credits"]:
        issues.append("insufficient_credits")
    return issues


def _persist(conn, brief, ordered, backup):
    conn.execute(
        "INSERT INTO equivalency_selection(request_id,backup_course) VALUES (%s,%s)",
        (brief["id"], backup),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO selection_course(request_id,course_code,rank) VALUES (%s,%s,%s)",
            [(brief["id"], code, rank) for rank, code in enumerate(ordered, 1)],
        )
    return conn.execute(
        "UPDATE equivalency_request SET state='submitted',selected_course=%s WHERE id=%s "
        "RETURNING reference,state,selected_course",
        (ordered[0], brief["id"]),
    ).fetchone() | {"selected_courses": ordered, "backup_course": backup}


def submit_group(conn, reference, codes):
    brief = briefs.find(conn, reference, lock=True)
    if brief["state"] != "review":
        raise DomainError(409, "Only an open review sheet can be submitted")

    ordered = list(dict.fromkeys(codes))
    primary, backup = match_sheet.plan_codes(conn, brief["id"])
    if not primary or tuple(sorted(ordered)) not in _valid_configurations(primary, backup):
        raise DomainError(409, "The submitted courses are not a recommended plan configuration")

    issues = _live_issues(conn, brief, ordered)
    if issues:
        raise DomainError(409, ", ".join(sorted(set(issues))))
    return _persist(conn, brief, ordered, backup)


def submit(conn, reference, code):
    """Legacy single-course path: sheet membership plus live eligibility rules."""
    brief = briefs.find(conn, reference, lock=True)
    if brief["state"] != "review":
        raise DomainError(409, "Only an open review sheet can be submitted")
    if not match_sheet.has_candidate(conn, brief["id"], code):
        raise DomainError(409, "The course is absent from this comparison sheet")
    course = catalog.course_for_submission(conn, code)
    if conn.execute(
        "SELECT 1 FROM course_closure WHERE course_code=%s", (code,),
    ).fetchone():
        raise DomainError(409, "course_closure_registered")
    issues = catalog.exclusions(course, brief)
    if issues:
        raise DomainError(409, ", ".join(issues))
    return _persist(conn, brief, [code], None)
