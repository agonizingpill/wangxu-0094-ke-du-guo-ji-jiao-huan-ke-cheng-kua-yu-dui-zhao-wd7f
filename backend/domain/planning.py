"""Combine several exchange courses into one plan covering a home course.

A plan is a set of partner courses from the same campus and semester as the
request, all currently open for exchange. The primary plan must reach the
requested minimum credits and cover every concept identified in the search
text. One shared backup course is attached: swapping it in for *any* single
primary course must still reach the credits and cover every concept.

Students want few courses and few unusable surplus credits, so plans are
compared lexicographically by (course count, total credits).
"""
from itertools import combinations


def _eligible(course, brief, closure_codes):
    return (
        course["semester"] == brief["semester"]
        and course["exchange_open"]
        and course["code"] not in closure_codes
    )


def _covers(course_codes, concepts_by_course, required):
    covered = set()
    for code in course_codes:
        covered.update(concepts_by_course.get(code, ()))
    return required.issubset(covered)


def _minimal_cover(group, concepts_by_course, required):
    """Every primary course must uniquely own at least one required concept.

    A redundant member could be swapped out without losing a concept, letting a
    weak backup pass; it also means the student runs an unnecessary course.
    """
    for code in group:
        own = required.intersection(concepts_by_course.get(code, ()))
        others = set()
        for other in group:
            if other != code:
                others.update(concepts_by_course.get(other, ()))
        if not own.difference(others):
            return False
    return True


def _is_primary(group, required, concepts_by_course, minimum_credits, credits):
    total = sum(credits[code] for code in group)
    return (
        total >= minimum_credits
        and _covers(group, concepts_by_course, required)
        and _minimal_cover(group, concepts_by_course, required)
    )


def _backup_works(backup, group, required, concepts_by_course, minimum_credits, credits):
    if backup in group:
        return False
    for dropped in group:
        replaced = [code for code in group if code != dropped] + [backup]
        total = sum(credits[code] for code in replaced)
        if total < minimum_credits or not _covers(replaced, concepts_by_course, required):
            return False
    return True


def build_plans(brief, courses, concepts_by_course, closure_codes=frozenset()):
    """Return (primary, backup) or (None, None) when no plan is feasible."""
    required = frozenset(concepts_by_course.get("__request__", ()))
    pool = [c for c in courses if _eligible(c, brief, closure_codes)]
    credits = {c["code"]: c["credits"] for c in pool}
    # Every primary course must contribute at least one required concept;
    # concept-free courses exist only as potential backup swaps.
    concept_codes = {
        c["code"] for c in pool
        if required.intersection(concepts_by_course.get(c["code"], ()))
    }
    campuses = sorted({c["campus"] for c in pool})

    best = None
    for campus in campuses:
        codes = sorted(
            c["code"] for c in pool
            if c["campus"] == campus and c["code"] in concept_codes
        )
        backups = sorted(c["code"] for c in pool if c["campus"] == campus)
        campus_best = None
        for size in range(1, len(codes) + 1):
            for group in combinations(codes, size):
                if not _is_primary(
                    group, required, concepts_by_course, brief["minimum_credits"], credits
                ):
                    continue
                total = sum(credits[code] for code in group)
                for backup in backups:
                    if not _backup_works(
                        backup, group, required, concepts_by_course,
                        brief["minimum_credits"], credits,
                    ):
                        continue
                    candidate = (size, total, campus, list(group), backup)
                    if campus_best is None or candidate[:2] < campus_best[:2]:
                        campus_best = candidate
            if campus_best is not None:
                break
        if campus_best is not None and (best is None or campus_best[:2] < best[:2]):
            best = campus_best
    if best is None:
        return None, None
    _, _, campus, primary, backup = best
    return primary, backup
