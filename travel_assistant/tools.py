"""여행 어시스턴트가 호출할 수 있는 도구입니다. 각 도구는 SQLite 데이터베이스를 읽거나 씁니다."""

import uuid
from dataclasses import dataclass
from datetime import date

from langchain.tools import ToolRuntime, tool

from travel_assistant import config
from travel_assistant.db import connect


@dataclass
class Context:
    """실행할 때마다 함께 넘깁니다: agent.invoke(..., context=Context(user_id="user_042"))."""

    user_id: str = config.USER_ID


def _user_id(runtime: ToolRuntime[Context]) -> str:
    """이번 실행의 여행자를 반환합니다. context가 전달되지 않았으면 기본 여행자를 반환합니다."""
    return runtime.context.user_id if runtime.context else config.USER_ID


@tool
def search_flights(origin: str, destination: str, date: str, max_price: float | None = None) -> list[dict]:
    """하루 동안의 항공편을 검색합니다.

    Args:
        origin: 출발 공항 코드. 예: "SFO".
        destination: 도착 공항 코드. 예: "DEN".
        date: 출발 날짜(YYYY-MM-DD).
        max_price: 선택 사항. 총액(운임과 수수료 합계)의 상한(USD).
    """
    conn = connect()
    query = (
        "SELECT id, airline, origin, destination, depart_date, depart_time, arrive_time, "
        "stops, layover, price, fees, ROUND(price + fees, 2) AS total_price "
        "FROM flights WHERE origin = ? AND destination = ? AND depart_date = ? AND status = 'scheduled'"
    )
    params: list = [origin.upper(), destination.upper(), date]
    if max_price is not None:
        query += " AND price + fees <= ?"
        params.append(max_price)
    query += " ORDER BY depart_time"
    return [dict(row) for row in conn.execute(query, params)]


@tool
def book_flight(runtime: ToolRuntime[Context], flight_id: str, reservation_id: str | None = None) -> dict:
    """항공편을 예약합니다. 새로 예약하지 않고 기존 항공편 예약을 변경하려면 reservation_id를 넘기세요.

    Args:
        flight_id: search_flights에서 받은 항공편 id.
        reservation_id: 선택 사항. 변경할 기존 항공편 예약의 id.
    """
    user_id = _user_id(runtime)
    conn = connect()
    flight = conn.execute("SELECT * FROM flights WHERE id = ?", (flight_id,)).fetchone()
    if flight is None:
        return {"error": f"No flight with id {flight_id}"}
    if flight["status"] != "scheduled":
        return {"error": f"Flight {flight_id} is {flight['status']}"}
    total = round(flight["price"] + flight["fees"], 2)

    duplicate = conn.execute(
        "SELECT id FROM reservations WHERE user_id = ? AND flight_id = ? AND status = 'confirmed' AND id != ?",
        (user_id, flight_id, reservation_id or ""),
    ).fetchone()
    if duplicate:
        return {"error": f"This flight is already booked as reservation {duplicate['id']}"}

    if reservation_id:
        existing = _get_own_reservation(conn, user_id, reservation_id, "flight")
        if isinstance(existing, dict):
            return existing
        conn.execute(
            "UPDATE reservations SET flight_id = ?, total_price = ?, status = 'confirmed' WHERE id = ?",
            (flight_id, total, reservation_id),
        )
    else:
        reservation_id = _new_id()
        conn.execute(
            "INSERT INTO reservations (id, user_id, type, flight_id, total_price) VALUES (?, ?, 'flight', ?, ?)",
            (reservation_id, user_id, flight_id, total),
        )
    conn.commit()
    return {"reservation_id": reservation_id, "flight": dict(flight), "total_price": total}


@tool
def book_hotel(
    runtime: ToolRuntime[Context],
    city: str,
    check_in: str,
    check_out: str,
    max_price_per_night: float | None = None,
    reservation_id: str | None = None,
) -> dict:
    """도시에서 예산에 맞는 호텔 중 평점이 가장 높은 곳을 예약합니다.
    기존 호텔 예약의 날짜를 옮기려면 reservation_id를 넘기세요. 호텔은 그대로 유지됩니다.

    Args:
        city: 도시의 공항 코드. 예: "DEN".
        check_in: 체크인 날짜(YYYY-MM-DD).
        check_out: 체크아웃 날짜(YYYY-MM-DD).
        max_price_per_night: 선택 사항. 1박 예산(USD). 예약을 옮길 때는 쓰지 않습니다.
        reservation_id: 선택 사항. 옮길 기존 호텔 예약의 id.
    """
    nights = (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days
    if nights <= 0:
        return {"error": "check_out must be after check_in"}

    user_id = _user_id(runtime)
    conn = connect()
    if reservation_id:
        # 예약을 옮겨도 호텔은 그대로이고 날짜만 바뀝니다.
        existing = _get_own_reservation(conn, user_id, reservation_id, "hotel")
        if isinstance(existing, dict):
            return existing
        hotel = conn.execute("SELECT * FROM hotels WHERE id = ?", (existing["hotel_id"],)).fetchone()
    else:
        query = "SELECT * FROM hotels WHERE city = ?"
        params: list = [city.upper()]
        if max_price_per_night is not None:
            query += " AND nightly_rate <= ?"
            params.append(max_price_per_night)
        hotel = conn.execute(query + " ORDER BY rating DESC LIMIT 1", params).fetchone()
        if hotel is None:
            return {"error": f"No hotels in {city} within budget"}
    total = hotel["nightly_rate"] * nights

    # 두 숙박은 각각이 상대방의 종료 전에 시작하면 겹칩니다.
    overlap = conn.execute(
        "SELECT r.id FROM reservations r JOIN hotels h ON r.hotel_id = h.id "
        "WHERE r.user_id = ? AND r.status = 'confirmed' AND h.city = ? "
        "AND r.check_in < ? AND ? < r.check_out AND r.id != ?",
        (user_id, hotel["city"], check_out, check_in, reservation_id or ""),
    ).fetchone()
    if overlap:
        return {
            "error": f"There is already a hotel in {hotel['city']} for these dates (reservation {overlap['id']}). "
            "Pass its reservation_id to change it."
        }

    if reservation_id:
        conn.execute(
            "UPDATE reservations SET check_in = ?, check_out = ?, total_price = ? WHERE id = ?",
            (check_in, check_out, total, reservation_id),
        )
    else:
        reservation_id = _new_id()
        conn.execute(
            "INSERT INTO reservations (id, user_id, type, hotel_id, check_in, check_out, total_price) "
            "VALUES (?, ?, 'hotel', ?, ?, ?, ?)",
            (reservation_id, user_id, hotel["id"], check_in, check_out, total),
        )
    conn.commit()
    return {
        "reservation_id": reservation_id,
        "hotel": dict(hotel),
        "check_in": check_in,
        "check_out": check_out,
        "nights": nights,
        "total_price": total,
    }


@tool
def cancel_reservation(runtime: ToolRuntime[Context], reservation_id: str) -> dict:
    """여행자의 항공편 또는 호텔 예약 하나를 취소합니다.

    Args:
        reservation_id: 취소할 예약의 id.
    """
    conn = connect()
    existing = _get_own_reservation(conn, _user_id(runtime), reservation_id)
    if isinstance(existing, dict):
        return existing
    conn.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?", (reservation_id,))
    conn.commit()
    return {"reservation_id": reservation_id, "status": "cancelled"}


@tool
def get_reservations(runtime: ToolRuntime[Context]) -> list[dict]:
    """현재 여행자의 확정된 항공편과 호텔 예약을 나열합니다."""
    conn = connect()
    rows = conn.execute(
        """
        SELECT r.id AS reservation_id, r.type, r.status AS reservation_status, r.total_price,
               f.id AS flight_id, f.airline, f.origin, f.destination, f.depart_date, f.depart_time,
               f.arrive_time, f.stops, f.layover, f.status AS flight_status,
               h.name AS hotel_name, h.city AS hotel_city, r.check_in, r.check_out
        FROM reservations r
        LEFT JOIN flights f ON r.flight_id = f.id
        LEFT JOIN hotels h ON r.hotel_id = h.id
        WHERE r.user_id = ? AND r.status = 'confirmed'
        ORDER BY COALESCE(f.depart_date, r.check_in)
        """,
        (_user_id(runtime),),
    )
    # 빈 열을 제거해 항공편 행에 호텔 필드가, 호텔 행에 항공편 필드가 보이지 않게 합니다.
    return [{k: v for k, v in dict(row).items() if v is not None} for row in rows]


def _get_own_reservation(conn, user_id: str, reservation_id: str, kind: str | None = None):
    """예약 행을 반환합니다. 이 사용자의 예약이 아니거나, 취소됐거나, 유형이 다르면 오류 dict를 반환합니다."""
    row = conn.execute(
        "SELECT * FROM reservations WHERE id = ? AND user_id = ?", (reservation_id, user_id)
    ).fetchone()
    if row is None:
        return {"error": f"No reservation with id {reservation_id}"}
    if row["status"] == "cancelled":
        return {"error": f"Reservation {reservation_id} is already cancelled"}
    if kind and row["type"] != kind:
        return {"error": f"Reservation {reservation_id} is a {row['type']} booking, not a {kind} booking"}
    return row


def _new_id() -> str:
    return "R-" + uuid.uuid4().hex[:6].upper()


TOOLS = [search_flights, book_flight, book_hotel, cancel_reservation, get_reservations]
