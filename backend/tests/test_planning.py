from decimal import Decimal

from domain.planning import build_plans


def course(code, credits, concept_hits, campus="Westmere", semester="autumn", open_=True):
    return (
        {
            "code": code, "credits": Decimal(credits), "campus": campus,
            "semester": semester, "exchange_open": open_,
        },
        list(concept_hits),
    )


def brief(minimum="5", semester="autumn"):
    return {"semester": semester, "minimum_credits": Decimal(minimum)}


def concept_map(pairs, required=("H", "S")):
    data = {item[0]["code"]: item[1] for item in pairs}
    data["__request__"] = list(required)
    return data


def course_dicts(pairs):
    return [item[0] for item in pairs]


def test_comprehensive_course_without_its_own_backup_falls_back_to_a_pair():
    # C alone qualifies but has no peer backup, so its size-1 plan is skipped;
    # the pair (A,B) can use C as its shared backup instead.
    pairs = [
        course("A", "3", ["H"]), course("B", "3", ["S"]),
        course("C", "6", ["H", "S"]), course("D", "3", ["H"]),
        course("E", "3", ["S"]),
    ]
    primary, backup = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert set(primary) == {"A", "B"} and backup == "C"


def test_single_course_plan_with_backup():
    pairs = [
        course("C", "6", ["H", "S"]), course("G", "7", ["H", "S"]),
        course("A", "3", ["H"]),
    ]
    primary, backup = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary == ["C"]
    assert backup == "G"


def test_multi_course_plan_uses_comprehensive_low_credit_backup():
    # F covers every concept but is below the credit floor: it can only back
    # up a pair, never be a primary course that reaches the floor on its own.
    pairs = [
        course("A", "3", ["H"]), course("B", "3", ["S"]),
        course("D", "3", ["H"]), course("E", "3", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, backup = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert set(primary) == {"A", "B"}
    assert backup == "F"
    credits = {"A": Decimal(3), "B": Decimal(3), "F": Decimal(2)}
    for dropped in primary:
        swapped = [code for code in primary if code != dropped] + [backup]
        assert sum(credits[code] for code in swapped) >= Decimal(5)
        assert len(swapped) == 2


def test_backup_must_cover_the_concept_lost_in_every_swap():
    # Only single-concept courses exist; none can replace a lost concept.
    pairs = [
        course("A", "3", ["H"]), course("B", "3", ["S"]),
        course("D", "3", ["H"]), course("E", "3", ["S"]),
    ]
    primary, backup = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary is None and backup is None


def test_fewer_courses_beats_lower_credits():
    pairs = [
        course("G", "9", ["H", "S"]), course("K", "9", ["H", "S"]),
        course("A", "4", ["H"]), course("B", "4", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, _ = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary == ["G"]


def test_equal_course_count_prefers_lower_total_credits():
    pairs = [
        course("A", "3", ["H"]), course("B", "5", ["S"]),
        course("D", "3", ["H"]), course("E", "6", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, _ = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert set(primary) == {"A", "B"}  # 8 credits versus D+E = 9


def test_courses_must_share_one_campus():
    pairs = [
        course("A", "3", ["H"], campus="Westmere"),
        course("B", "3", ["S"], campus="Hauterive"),
        course("D", "3", ["H"], campus="Westmere"),
        course("E", "3", ["S"], campus="Hauterive"),
        course("F", "2", ["H", "S"], campus="Hauterive"),
    ]
    primary, _ = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary is None


def test_closed_or_other_semester_courses_are_excluded():
    pairs = [
        course("A", "3", ["H"], open_=False),
        course("B", "3", ["S"]),
        course("D", "3", ["H"], semester="spring"),
        course("E", "3", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, _ = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary is None


def test_registered_closures_remove_courses_from_the_pool():
    pairs = [
        course("A", "3", ["H"]), course("B", "3", ["S"]),
        course("D", "3", ["H"]), course("E", "3", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, backup = build_plans(
        brief(), course_dicts(pairs), concept_map(pairs), closure_codes={"A"}
    )
    assert set(primary) == {"B", "D"} and backup == "F"

    primary, _ = build_plans(
        brief(), course_dicts(pairs), concept_map(pairs), closure_codes={"F"}
    )
    assert primary is None  # losing the shared backup invalidates every plan


def test_no_plan_when_swap_configurations_cannot_reach_credits():
    pairs = [
        course("A", "2", ["H"]), course("B", "2", ["S"]),
        course("D", "2", ["H"]), course("E", "2", ["S"]),
        course("F", "2", ["H", "S"]),
    ]
    primary, _ = build_plans(brief("8"), course_dicts(pairs), concept_map(pairs))
    assert primary is None


def test_missing_concept_coverage_fail():
    pairs = [
        course("A", "6", ["H"]), course("D", "6", ["H"]),
        course("F", "6", ["H"]),
    ]
    primary, _ = build_plans(brief(), course_dicts(pairs), concept_map(pairs))
    assert primary is None
