from collections import defaultdict
from decimal import Decimal

from domain.catalog import exclusions
from domain.lexical import matched_concepts, occurs, units


def evaluate(brief, courses, approved_aliases):
    """Score every course and expose which glossary concepts each one hits."""
    source_aliases = [entry for entry in approved_aliases if entry["locale"] == brief["locale"]]
    concepts = matched_concepts(brief["search_text"], source_aliases)
    by_locale = defaultdict(list)
    for alias in approved_aliases:
        if alias["concept"] in concepts:
            by_locale[alias["locale"]].append((alias["concept"], alias["phrase"], units(alias["phrase"])))

    rows = []
    for course in courses:
        title, overview = units(course["title"]), units(course["overview"])
        evidence = {}
        for concept, label, phrase in by_locale[course["locale"]]:
            title_hit = occurs(title, phrase)
            weight = 3 if title_hit else 1 if occurs(overview, phrase) else 0
            if weight and (concept not in evidence or weight > evidence[concept]["weight"]):
                evidence[concept] = {
                    "source": concepts[concept], "translation": label,
                    "field": "title" if title_hit else "overview", "weight": weight,
                }
        # Same-locale titles can also match exact words outside the glossary.
        if not evidence and course["locale"] == brief["locale"]:
            query = units(brief["search_text"])
            if occurs(title, query):
                evidence["literal"] = {
                    "source": brief["search_text"], "field": "title", "weight": 1,
                }
        rows.append({
            "course": course,
            "evidence": evidence,
            "concepts": sorted(code for code in evidence if code != "literal"),
            "exclusions": exclusions(course, brief),
        })
    return concepts, rows


def matches_from_rows(concepts, rows):
    denominator = 3 * max(len(concepts), 1)
    matches = []
    for row in rows:
        if not row["evidence"]:
            continue
        relevance = Decimal(
            sum(item["weight"] for item in row["evidence"].values())
        ) / Decimal(denominator)
        matches.append({
            "course_code": row["course"]["code"],
            "score": relevance.quantize(Decimal("0.001")),
            "evidence": row["evidence"],
            "exclusions": row["exclusions"],
        })
    return sorted(matches, key=lambda row: (bool(row["exclusions"]), -row["score"], row["course_code"]))


def score(brief, courses, approved_aliases):
    concepts, rows = evaluate(brief, courses, approved_aliases)
    return matches_from_rows(concepts, rows)
