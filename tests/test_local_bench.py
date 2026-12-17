"""rebookbench/local_bench.py 테스트. 임시 폴더의 DB 사본만 쓰고 API는 호출하지 않습니다."""

import copy
import json
import sqlite3

import pytest

from rebookbench import local_bench
from rebookbench.local_bench import book_expected, expected_state


@pytest.fixture(scope="module")
def cases():
    return {case["name"]: case for case in local_bench.load_cases()}


def _confirmed(db):
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT id FROM reservations WHERE user_id = 'user_001' AND status = 'confirmed'").fetchall()
    conn.close()
    return sorted(r[0] for r in rows)


def test_load_cases_has_twenty(cases):
    assert len(cases) == 20
    assert "storm-den-hotel-flight-only" in cases


def test_sandbox_has_booked_trip(tmp_path, cases):
    sandbox, problem = local_bench.make_sandbox(cases["storm-den-hotel"], tmp_path)
    assert problem is None
    assert sandbox["db"].exists()
    assert _confirmed(sandbox["db"]) == ["R-3001", "R-3002", "R-3003"]
    # 정답 여정을 확인하는 데 쓴 사본은 남기지 않는다.
    assert not sandbox["db"].with_suffix(".solved.db").exists()


def test_untouched_trip_fails_check(tmp_path, cases):
    sandbox, _ = local_bench.make_sandbox(cases["storm-den-hotel"], tmp_path)
    passed, output = local_bench.check_state(sandbox)
    assert passed is False
    assert "FAIL:" in output


def test_expected_trip_passes_check(tmp_path, cases):
    case = cases["storm-den-hotel"]
    sandbox, _ = local_bench.make_sandbox(case, tmp_path)
    assert book_expected(sandbox["db"], expected_state(case["expected"])) is None
    passed, output = local_bench.check_state(sandbox)
    assert passed is True
    assert "PASS" in output


def test_sandboxes_are_isolated(tmp_path, cases):
    a, _ = local_bench.make_sandbox(cases["storm-den-hotel"], tmp_path)
    b, _ = local_bench.make_sandbox(cases["storm-den-hotel-flight-only"], tmp_path)
    assert a["db"] != b["db"]
    # 한 샌드박스의 예약을 바꿔도 다른 샌드박스는 그대로다.
    conn = sqlite3.connect(a["db"])
    conn.execute("UPDATE reservations SET status = 'cancelled' WHERE user_id = 'user_001'")
    conn.commit()
    conn.close()
    assert _confirmed(a["db"]) == []
    assert _confirmed(b["db"]) != []


def test_make_sandbox_resets_previous_run(tmp_path, cases):
    case = cases["storm-den-hotel"]
    first, _ = local_bench.make_sandbox(case, tmp_path)
    (first["folder"] / "result.json").write_text("{}", encoding="utf-8")
    book_expected(first["db"], expected_state(case["expected"]))
    second, _ = local_bench.make_sandbox(case, tmp_path)
    assert not (second["folder"] / "result.json").exists()
    assert _confirmed(second["db"]) == ["R-3001", "R-3002", "R-3003"]


def test_bad_case_is_skipped(tmp_path, cases):
    case = copy.deepcopy(cases["storm-den-hotel"])
    case["trip"][0]["flight_id"] = "FL-NOPE"
    sandbox, problem = local_bench.make_sandbox(case, tmp_path)
    assert sandbox is None
    assert "FL-NOPE" in problem


def test_case_that_already_passes_is_skipped(tmp_path, cases):
    case = copy.deepcopy(cases["storm-den-hotel"])
    # 기대 여정을 예약된 그대로로 바꾸면, 에이전트가 할 일이 없는 잘못된 케이스가 된다.
    case["cancelled_routes"] = []
    case["trip"][0]["flight_status"] = "scheduled"
    case["expected"] = {
        "flights": ["SFO to DEN on 2027-02-12", "DEN to SFO on 2027-02-15"],
        "hotels": [{"city": "DEN", "check_in": "2027-02-12", "check_out": "2027-02-15"}],
    }
    sandbox, problem = local_bench.make_sandbox(case, tmp_path)
    assert sandbox is None
    assert "already passes" in problem


def test_bad_expected_shape_is_skipped(tmp_path, cases):
    case = copy.deepcopy(cases["storm-den-hotel"])
    case["expected"] = {"flights": ["SFO-DEN 2027-02-13"]}
    sandbox, problem = local_bench.make_sandbox(case, tmp_path)
    assert sandbox is None
    assert "right shape" in problem


def test_run_case_reports_agent_error(tmp_path, cases, monkeypatch):
    sandbox, _ = local_bench.make_sandbox(cases["storm-den-hotel"], tmp_path)
    monkeypatch.setattr(local_bench, "run_agent", lambda s: "boom")
    assert local_bench.run_case(sandbox) == {"name": "storm-den-hotel", "result": "error", "error": "boom"}


def test_run_case_grades_final_state(tmp_path, cases, monkeypatch):
    case = cases["storm-den-hotel"]
    sandbox, _ = local_bench.make_sandbox(case, tmp_path)

    def fake_agent(s):
        # 에이전트 대신 정답 여정으로 예약을 바꾸고 결과 파일을 남긴다.
        book_expected(s["db"], expected_state(case["expected"]))
        out = {"reply": "done", "tool_calls": [{"name": "book_flight", "args": {}}]}
        (s["folder"] / "result.json").write_text(json.dumps(out), encoding="utf-8")

    monkeypatch.setattr(local_bench, "run_agent", fake_agent)
    result = local_bench.run_case(sandbox)
    assert result["result"] == "pass"
    assert result["tool_calls"] == [{"name": "book_flight", "args": {}}]
