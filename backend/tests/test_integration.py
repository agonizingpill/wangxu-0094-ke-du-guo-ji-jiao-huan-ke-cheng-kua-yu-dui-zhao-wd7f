from tests.conftest import run_compare


def test_viewer_can_read_catalog(client, viewer_headers, seeded):
    response = client.get("/catalog", headers=viewer_headers)
    assert response.status_code == 200
    codes = {row["code"] for row in response.json()}
    assert {"EN-108", "EN-240", "EN-330", "FR-208"} <= codes


def test_compare_persists_concepts_and_match_sheet(client, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=operator_headers).json()
    assert detail["brief"]["concepts"] == ["HYDRO", "SIM", "SURVEY"]
    assert detail["courses"], "the comparison sheet must keep scored candidates"
    assert {entry["course_code"] for entry in detail["courses"]} >= {"FR-208", "EN-240"}


def test_plan_recommends_same_campus_same_semester_covering_group(client, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    plan = client.get("/equivalencies/EX-31", headers=operator_headers).json()["plan"]
    assert plan["feasible"]
    primary = plan["primary"]
    campuses = {row["campus"] for row in primary}
    semesters = {row["semester"] for row in primary}
    assert campuses == {"Westmere"} and semesters == {"autumn"}
    assert all(row["exchange_open"] for row in primary)
    assert plan["total_credits"] >= 8
    assert plan["course_count"] == 2
    assert plan["backup"] is not None


def test_any_backup_swap_is_a_valid_submission(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]
    backup = detail["plan"]["backup"]["code"]

    for dropped in primary:
        swapped = sorted(code for code in primary if code != dropped) + [backup]
        response = client.post(
            "/equivalencies/EX-31/submit-group",
            headers=admin_headers, json={"course_codes": swapped},
        )
        assert response.status_code in (200, 409), response.text
        if response.status_code == 200:
            assert response.json()["state"] == "submitted"
            break
        # A rejected swap must leave the request in review for another attempt.
        assert client.get("/equivalencies/EX-31", headers=admin_headers).json()["brief"]["state"] == "review"
    else:
        raise AssertionError("no backup swap configuration was accepted")


def test_arbitrary_course_group_is_rejected(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    response = client.post(
        "/equivalencies/EX-31/submit-group",
        headers=admin_headers, json={"course_codes": ["EN-109", "EN-240"]},
    )
    assert response.status_code == 409
    assert client.get("/equivalencies/EX-31", headers=admin_headers).json()["brief"]["state"] == "review"


def test_closure_then_submit_fails_and_sheet_stays_in_review(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]

    closure = client.post(
        "/closures", headers=admin_headers,
        json={"course_code": primary[0], "reason": "partner cancelled the module"},
    )
    assert closure.status_code == 201
    assert client.get("/closures", headers=admin_headers).json()[0]["course_code"] == primary[0]

    response = client.post(
        "/equivalencies/EX-31/submit-group",
        headers=admin_headers, json={"course_codes": primary},
    )
    assert response.status_code == 409
    assert "course_closure_registered" in response.json()["detail"]
    assert client.get("/equivalencies/EX-31", headers=admin_headers).json()["brief"]["state"] == "review"


def test_duplicate_codes_and_oversized_groups_are_rejected(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]
    response = client.post(
        "/equivalencies/EX-31/submit-group",
        headers=admin_headers, json={"course_codes": primary * 2},
    )
    assert response.status_code == 422

    response = client.post(
        "/equivalencies/EX-31/submit-group",
        headers=admin_headers, json={"course_codes": [f"EN-{i}" for i in range(100, 107)]},
    )
    assert response.status_code == 422


def test_role_permissions_for_closures_and_group_submit(client, viewer_headers, operator_headers, seeded):
    assert client.post(
        "/closures", headers=viewer_headers,
        json={"course_code": "EN-108", "reason": "x"},
    ).status_code == 403
    assert client.post(
        "/closures", headers=operator_headers,
        json={"course_code": "EN-108", "reason": "x"},
    ).status_code == 403
    run_compare(client, operator_headers, "EX-27")
    assert client.post(
        "/equivalencies/EX-27/submit-group",
        headers=operator_headers, json={"course_codes": ["EN-330"]},
    ).status_code == 403


def test_ex27_single_course_plan_with_shared_backup(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-27")
    plan = client.get("/equivalencies/EX-27", headers=operator_headers).json()["plan"]
    assert plan["feasible"]
    assert [row["code"] for row in plan["primary"]] == ["EN-330"]
    assert plan["backup"]["code"] == "EN-331"

    response = client.post(
        "/equivalencies/EX-27/submit-group",
        headers=admin_headers, json={"course_codes": ["EN-331"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "submitted" and body["selected_courses"] == ["EN-331"]


def test_legacy_single_course_submit_still_enforces_live_eligibility(client, admin_headers, operator_headers, seeded):
    run_compare(client, operator_headers, "EX-27")
    # EN-108 is on the sheet but its 3 credits miss the 5-credit floor.
    response = client.post(
        "/equivalencies/EX-27/submit",
        headers=admin_headers, json={"course_code": "EN-108"},
    )
    assert response.status_code == 409 and "insufficient_credits" in response.json()["detail"]


def test_concurrent_closure_commit_before_submit_blocks_the_plan(client, admin_headers, operator_headers, seeded):
    """Simulate the ordering rule: a closure landing first invalidates submission."""
    run_compare(client, operator_headers, "EX-27")
    detail = client.get("/equivalencies/EX-27", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]

    from core.db import transaction
    from domain import match_sheet

    with transaction() as conn:
        match_sheet.register_closure(conn, primary[0], "late partner notice", "admin")

    response = client.post(
        "/equivalencies/EX-27/submit-group",
        headers=admin_headers, json={"course_codes": primary},
    )
    assert response.status_code == 409
    assert client.get("/equivalencies/EX-27", headers=admin_headers).json()["brief"]["state"] == "review"
