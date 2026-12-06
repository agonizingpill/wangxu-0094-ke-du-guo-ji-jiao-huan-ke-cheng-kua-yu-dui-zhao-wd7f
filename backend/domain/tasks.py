from core.errors import DomainError
from domain import briefs, catalog, glossary, match_sheet, planning, ranking


def run(conn, kind, payload):
    if kind != "compare_courses":
        raise DomainError(422, "Unknown course job")
    brief = briefs.find(conn, payload["reference"], lock=True)
    briefs.change_state(conn, brief, "queued", "review")
    courses = catalog.list_courses(conn)
    aliases = glossary.approved(conn)
    concepts, rows = ranking.evaluate(brief, courses, aliases)
    matches = ranking.matches_from_rows(concepts, rows)
    match_sheet.save(conn, brief["id"], matches)

    match_sheet.store_concepts(conn, brief["id"], concepts)
    concepts_by_course = {row["course"]["code"]: row["concepts"] for row in rows}
    concepts_by_course["__request__"] = sorted(concepts)
    primary, backup = planning.build_plans(
        brief, courses, concepts_by_course, match_sheet.closure_codes(conn)
    )
    if primary is not None:
        match_sheet.save_plan(conn, brief["id"], primary, backup)
    return {
        "reference": brief["reference"], "matches": len(matches),
        "eligible": sum(not match["exclusions"] for match in matches),
        "plan_feasible": primary is not None,
        "primary_courses": primary or [],
        "backup_course": backup,
    }
