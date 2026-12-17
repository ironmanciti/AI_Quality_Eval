"""evals/budget.py와 evals/threads.py 테스트. judge는 가짜 함수로 바꾸고 API는 호출하지 않습니다."""

import itertools
from datetime import datetime, timedelta

import pytest

from evals import budget
from evals.threads import load_threads

TRAFFIC = "traces/3.2_production_traffic.json"


@pytest.fixture(scope="module")
def threads():
    return load_threads(TRAFFIC)


def fake_judge(thread):
    # 호텔을 예약한 대화만 실패시키는 가짜 judge
    return {"within_budget": not thread.booked_hotel, "reasoning": "fake"}


def test_load_threads_reads_all_conversations(threads):
    assert len(threads) == 58
    assert sum(t.turns for t in threads) == 101
    assert all(t.messages[0]["role"] == "user" for t in threads)


def test_arrival_schedule_orders_turns(threads):
    events = budget.arrival_schedule(threads)
    assert len(events) == sum(t.turns for t in threads)
    assert events == sorted(events)
    # 같은 대화의 턴은 1~5분 간격으로 순서대로 들어온다.
    for i, thread in enumerate(threads):
        times = [at for at, j, _ in events if j == i]
        assert len(times) == thread.turns
        assert all(timedelta(minutes=1) <= b - a <= timedelta(minutes=5) for a, b in itertools.pairwise(times))


def test_arrival_schedule_is_reproducible(threads):
    assert budget.arrival_schedule(threads) == budget.arrival_schedule(threads)
    assert budget.arrival_schedule(threads, seed=1) != budget.arrival_schedule(threads)


def test_simulate_online_grades_each_thread_once_after_idle(threads):
    logs = []
    results = budget.simulate_online(threads, fake_judge, idle_minutes=10, log=logs.append)
    assert sorted(r["thread"] for r in results) == list(range(len(threads)))
    assert all(r["traveler"] == threads[r["thread"]].traveler for r in results)

    last_turn = {}
    for at, i, _ in budget.arrival_schedule(threads):
        last_turn[i] = at
    for r in results:
        # 마지막 턴에서 정확히 유휴 시간이 지난 뒤에 채점한다.
        assert datetime.fromisoformat(r["closed_at"]) == last_turn[r["thread"]] + timedelta(minutes=10)

    assert [r["closed_at"] for r in results] == sorted(r["closed_at"] for r in results)
    # 처음 5개만 자세히 출력하고 나머지는 한 줄로 요약한다.
    assert len(logs) == 6
    assert logs[-1].startswith("... 나머지 53개")


def test_simulate_online_passes_judge_result(threads):
    results = budget.simulate_online(threads, fake_judge, log=lambda _: None)
    for r in results:
        assert r["within_budget"] is (not threads[r["thread"]].booked_hotel)
        assert r["reasoning"] == "fake"


def test_grade_threads_repeats(threads):
    grades = budget.grade_threads(threads[:4], fake_judge, repetitions=3)
    assert set(grades) == {t.traveler for t in threads[:4]}
    assert all(len(runs) == 3 for runs in grades.values())


def test_agreement_counts_every_repetition():
    grades = {
        "a": [{"within_budget": True}, {"within_budget": True}],
        "b": [{"within_budget": True}, {"within_budget": False}],
    }
    rate, disagreements = budget.agreement(grades, {"a": True, "b": False})
    assert rate == 0.75
    assert disagreements == {"b": [{"within_budget": True}]}


def test_resolve_labels_uses_ours_when_empty():
    ours = budget.load_our_labels()
    labels, source = budget.resolve_labels({t: None for t in ours})
    assert source == "ours"
    assert labels == {t: v["within_budget"] for t, v in ours.items()}


def test_resolve_labels_uses_mine():
    labels, source = budget.resolve_labels({"a": "pass", "b": "fail"})
    assert source == "mine"
    assert labels == {"a": True, "b": False}


def test_resolve_labels_rejects_partial_labels():
    with pytest.raises(ValueError, match="Missing: b"):
        budget.resolve_labels({"a": "pass", "b": None})


def test_resolve_labels_rejects_unknown_values():
    with pytest.raises(ValueError, match="pass"):
        budget.resolve_labels({"a": "yes"})


def test_our_labels_cover_hotel_threads(threads):
    ours = budget.load_our_labels()
    by_traveler = {t.traveler: t for t in threads}
    assert len(ours) == 20
    assert all(by_traveler[t].booked_hotel for t in ours)
    assert sum(not v["within_budget"] for v in ours.values()) == 9


def test_hotel_summary_shows_budget_and_booking(threads):
    thread = next(t for t in threads if t.traveler == "user_6aac01")
    summary = budget.hotel_summary(thread)
    assert "1박 $150" in summary
    assert "max_price_per_night=150" in summary
    assert "예약된 호텔: Mile High Inn, 1박 $129" in summary


def test_make_judge_needs_placeholder():
    with pytest.raises(ValueError, match="all_messages"):
        budget.make_judge("Grade this.")
