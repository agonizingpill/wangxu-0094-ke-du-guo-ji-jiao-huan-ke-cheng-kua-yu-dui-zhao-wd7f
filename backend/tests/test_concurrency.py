"""True cross-transaction ordering tests for the closure-vs-submit rule."""
import threading

import psycopg
from psycopg.rows import dict_row

from core.config import DATABASE_URL
from core.db import transaction
from domain import briefs, match_sheet, submission
from tests.conftest import run_compare


def _connect():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=False)


def test_closure_committed_first_blocks_submission_and_keeps_review(
    client, admin_headers, operator_headers, seeded
):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]
    target = primary[0]

    closure_conn = _connect()
    submit_conn = _connect()
    barrier = threading.Barrier(2)
    outcome = {}

    def register_first():
        with closure_conn.transaction():
            with closure_conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO course_closure(course_code,reason,registered_by) "
                    "VALUES (%s,%s,%s)", (target, "partner shutdown", "admin"),
                )
            barrier.wait()
        closure_conn.close()

    def submit_after():
        barrier.wait()  # closure commit is guaranteed to land first
        try:
            with submit_conn.transaction():
                outcome["result"] = submission.submit_group(
                    submit_conn, "EX-31", list(primary)
                )
        except Exception as exc:  # noqa: BLE001 - asserted below
            outcome["error"] = exc
        finally:
            submit_conn.close()

    threads = [threading.Thread(target=register_first), threading.Thread(target=submit_after)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert "result" not in outcome
    assert "course_closure_registered" in outcome["error"].detail
    with transaction() as conn:
        row = briefs.find(conn, "EX-31")
        assert row["state"] == "review"
        assert conn.execute(
            "SELECT 1 FROM equivalency_selection WHERE request_id=%s", (row["id"],),
        ).fetchone() is None


def test_interleaved_closure_commit_wins_over_in_flight_submission(
    client, admin_headers, operator_headers, seeded
):
    """Both transactions are open together; the closure transaction commits first."""
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]
    target = primary[0]

    closure_conn = _connect()
    closure_conn.autocommit = False
    # 1) Closure transaction opens first and holds the partner_course row lock.
    with closure_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO course_closure(course_code,reason,registered_by) "
            "VALUES (%s,%s,%s)", (target, "interleaved shutdown", "admin"),
        )

    submit_conn = _connect()
    outcome = {}

    def submit_in_flight():
        try:
            outcome["result"] = submission.submit_group(submit_conn, "EX-31", list(primary))
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = exc
        finally:
            submit_conn.close()

    submit_thread = threading.Thread(target=submit_in_flight)
    submit_thread.start()

    # 2) The submission is now blocked on the closure's row lock.
    deadline = 0
    while deadline < 50:
        blocked = closure_conn.execute(
            "SELECT count(*) AS n FROM pg_stat_activity "
            "WHERE datname=current_database() AND wait_event_type='Lock' "
            "AND pid <> pg_backend_pid()"
        ).fetchone()["n"]
        if blocked:
            break
        deadline += 1
        threading.Event().wait(0.1)
    assert deadline < 50, "submission never blocked on the closure lock"

    # 3) Closure commits first; the waiting submission must then be rejected.
    closure_conn.commit()
    closure_conn.close()
    submit_thread.join(timeout=15)

    assert "result" not in outcome
    assert "course_closure_registered" in outcome["error"].detail
    with transaction() as conn:
        assert briefs.find(conn, "EX-31")["state"] == "review"


def test_submission_committed_first_survives_a_racing_closure(
    client, admin_headers, operator_headers, seeded
):
    run_compare(client, operator_headers, "EX-31")
    detail = client.get("/equivalencies/EX-31", headers=admin_headers).json()
    primary = [row["code"] for row in detail["plan"]["primary"]]
    target = primary[0]

    submit_conn = _connect()
    closure_conn = _connect()
    submitted = threading.Event()
    outcome = {}

    def submit_first():
        with submit_conn.transaction():
            outcome["result"] = submission.submit_group(submit_conn, "EX-31", list(primary))
        submitted.set()
        submit_conn.close()

    def closure_races_after():
        submitted.wait(timeout=20)
        try:
            with closure_conn.transaction():
                with closure_conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO course_closure(course_code,reason,registered_by) "
                        "VALUES (%s,%s,%s)", (target, "late notice", "admin"),
                    )
            outcome["closure"] = "registered"
        except Exception as exc:  # noqa: BLE001
            outcome["closure_error"] = exc
        finally:
            closure_conn.close()

    threads = [threading.Thread(target=submit_first), threading.Thread(target=closure_races_after)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcome["result"]["state"] == "submitted"
    with transaction() as conn:
        assert briefs.find(conn, "EX-31")["state"] == "submitted"
        assert match_sheet.plan_codes(conn, briefs.find(conn, "EX-31")["id"])[0]
