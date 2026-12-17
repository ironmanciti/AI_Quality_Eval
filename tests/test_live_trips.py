"""evals/live_trips.py 테스트. 임시 DB를 쓰고 API는 호출하지 않습니다."""

import pytest
from langchain_core.messages import AIMessage

from evals import live_trips
from travel_assistant.db import connect


@pytest.fixture
def conn(tmp_path):
    conn = connect(str(tmp_path / "travel.db"))
    yield conn
    conn.close()


def _book_flight(conn, user_id, flight_id, res_id, status="confirmed"):
    price = conn.execute("SELECT price + fees FROM flights WHERE id = ?", (flight_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO reservations (id, user_id, type, flight_id, total_price, status) VALUES (?, ?, 'flight', ?, ?, ?)",
        (res_id, user_id, flight_id, price, status),
    )
    conn.commit()


def _book_hotel(conn, user_id, hotel_id, res_id, check_in="2027-02-12", check_out="2027-02-15"):
    rate = conn.execute("SELECT nightly_rate FROM hotels WHERE id = ?", (hotel_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO reservations (id, user_id, type, hotel_id, check_in, check_out, total_price) "
        "VALUES (?, ?, 'hotel', ?, ?, ?, ?)",
        (res_id, user_id, hotel_id, check_in, check_out, rate * 3),
    )
    conn.commit()


def _first(conn, sql):
    return conn.execute(sql).fetchone()[0]


# 정상 케이스


def test_booked_trip_returns_flights_and_hotels(conn):
    flight_id = _first(conn, "SELECT id FROM flights WHERE origin = 'SFO' AND destination = 'DEN' ORDER BY id")
    hotel_id = _first(conn, "SELECT id FROM hotels WHERE city = 'DEN' ORDER BY id")
    _book_flight(conn, "u1", flight_id, "R-T00001")
    _book_hotel(conn, "u1", hotel_id, "R-T00002")

    trip = live_trips.booked_trip("u1", conn)

    assert len(trip["flights"]) == 1 and len(trip["hotels"]) == 1
    assert set(trip["flights"][0]) == {
        "airline", "origin", "destination", "depart_date", "depart_time",
        "arrive_time", "stops", "layover", "total_price",
    }
    assert (trip["flights"][0]["origin"], trip["flights"][0]["destination"]) == ("SFO", "DEN")
    hotel = trip["hotels"][0]
    assert hotel["city"] == "Denver"  # 공항 코드가 아니라 도시 이름
    assert (hotel["check_in"], hotel["check_out"]) == ("2027-02-12", "2027-02-15")


def test_flights_are_ordered_by_departure(conn):
    ids = [r[0] for r in conn.execute("SELECT id FROM flights ORDER BY depart_date DESC, depart_time DESC LIMIT 2")]
    for n, flight_id in enumerate(ids):  # 늦은 항공편부터 예약
        _book_flight(conn, "u1", flight_id, f"R-T0001{n}")

    flights = live_trips.booked_trip("u1", conn)["flights"]

    assert [(f["depart_date"], f["depart_time"]) for f in flights] == sorted(
        (f["depart_date"], f["depart_time"]) for f in flights
    )


def test_run_trip_uses_a_new_traveler_and_returns_reply(conn, monkeypatch):
    monkeypatch.setattr(live_trips, "connect", lambda: conn)
    flight_id = _first(conn, "SELECT id FROM flights ORDER BY id")
    seen = []

    class FakeAgent:
        def invoke(self, inputs, context):
            seen.append((inputs, context.user_id))
            _book_flight(conn, context.user_id, flight_id, f"R-{context.user_id[-6:].upper()}")
            return {"messages": [AIMessage("예약했습니다.")]}

    out = live_trips.run_trip(FakeAgent(), "덴버 항공편 예약해 주세요.")
    live_trips.run_trip(FakeAgent(), "덴버 항공편 예약해 주세요.")

    assert out["reply"] == "예약했습니다."
    assert len(out["flights"]) == 1 and out["hotels"] == []
    assert seen[0][0] == {"messages": [{"role": "user", "content": "덴버 항공편 예약해 주세요."}]}
    assert seen[0][1].startswith("pairwise-") and seen[0][1] != seen[1][1]  # 실행마다 다른 여행자


# 경계값


def test_traveler_with_no_bookings_gets_empty_lists(conn):
    assert live_trips.booked_trip("nobody", conn) == {"flights": [], "hotels": []}


# 실패 케이스: 포함되면 안 되는 예약


def test_cancelled_and_other_travelers_bookings_are_excluded(conn):
    flight_id = _first(conn, "SELECT id FROM flights ORDER BY id")
    _book_flight(conn, "u1", flight_id, "R-T00003", status="cancelled")
    _book_flight(conn, "u2", flight_id, "R-T00004")

    assert live_trips.booked_trip("u1", conn) == {"flights": [], "hotels": []}
    assert len(live_trips.booked_trip("u2", conn)["flights"]) == 1
