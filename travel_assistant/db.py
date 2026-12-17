"""SQLite 예약 데이터베이스입니다.

테이블은 세 개입니다.
- flights: 에이전트가 검색할 수 있는 항공편 목록
- hotels: 도시별 호텔 몇 곳
- reservations: 항공편과 호텔 예약(예약 한 건당 한 행)

데이터베이스는 처음 열 때 자동으로 생성되고 초기 데이터가 채워집니다.
깨끗한 상태에서 다시 시작하려면 `python -m travel_assistant.db --reset`을 실행하거나
노트북에서 `reset_db()`를 호출합니다.
"""

import argparse
import os
import random
import sqlite3
import threading
from datetime import date, timedelta

from travel_assistant import config

CITIES = {
    "SFO": "San Francisco",
    "LAX": "Los Angeles",
    "SEA": "Seattle",
    "DEN": "Denver",
    "ORD": "Chicago",
    "JFK": "New York",
    "BOS": "Boston",
}

AIRLINES = ["United", "Delta", "American", "Alaska", "Southwest", "JetBlue"]

HOTELS = {
    "SFO": [("Union Square Inn", 189, 3.9), ("Bayview Hotel", 259, 4.4), ("The Embarcadero", 349, 4.7)],
    "LAX": [("Sunset Motor Lodge", 139, 3.6), ("Westside Suites", 219, 4.2), ("The Palisades", 389, 4.8)],
    "SEA": [("Pike Street Hotel", 179, 4.0), ("Lake Union Lodge", 239, 4.3), ("The Sound", 329, 4.7)],
    "DEN": [("Mile High Inn", 129, 3.8), ("LoDo Suites", 199, 4.3), ("The Front Range", 299, 4.6)],
    "ORD": [("Loop Hotel", 159, 3.9), ("River North Suites", 229, 4.4), ("The Lakeshore", 339, 4.8)],
    "JFK": [("Midtown Express", 199, 3.7), ("Chelsea House", 289, 4.3), ("The Park Avenue", 459, 4.8)],
    "BOS": [("Back Bay Inn", 179, 3.9), ("Harbor Suites", 249, 4.4), ("The Commonwealth", 359, 4.7)],
}

SCHEMA = """
CREATE TABLE flights (
    id TEXT PRIMARY KEY,
    airline TEXT NOT NULL,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    depart_date TEXT NOT NULL,      -- YYYY-MM-DD
    depart_time TEXT NOT NULL,      -- HH:MM
    arrive_time TEXT NOT NULL,      -- HH:MM
    stops INTEGER NOT NULL,
    layover TEXT,                   -- airport code, NULL for nonstop
    price REAL NOT NULL,            -- base fare in USD
    fees REAL NOT NULL,             -- taxes and fees in USD
    status TEXT NOT NULL DEFAULT 'scheduled'  -- scheduled | cancelled
);

CREATE TABLE hotels (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,             -- airport code of the city
    nightly_rate REAL NOT NULL,
    rating REAL NOT NULL
);

CREATE TABLE reservations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    type TEXT NOT NULL,             -- flight | hotel
    flight_id TEXT REFERENCES flights(id),
    hotel_id TEXT REFERENCES hotels(id),
    check_in TEXT,
    check_out TEXT,
    total_price REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed'
);
"""


_seed_lock = threading.Lock()


def connect(path: str | None = None) -> sqlite3.Connection:
    """데이터베이스를 엽니다. 아직 없으면 생성하고 초기 데이터를 채웁니다."""
    path = path or config.DB_PATH
    with _seed_lock:  # 에이전트가 도구를 병렬로 호출할 수 있으므로 초기화는 한 번에 하나만 수행
        is_new = not os.path.exists(path)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        if is_new:
            seed(conn)
    return conn


def seed(conn: sqlite3.Connection) -> None:
    """새 데이터베이스에 항공편, 호텔, 기존 예약 몇 건을 채웁니다."""
    rng = random.Random(42)  # 모든 수강생이 같은 데이터를 받도록 시드를 고정
    conn.executescript(SCHEMA)

    # 항공편: TODAY 7일 전부터 60일 후까지, 노선별로 하루 4편.
    flights = []
    codes = list(CITIES)
    start = config.TODAY - timedelta(days=7)
    for day in range(68):
        d = (start + timedelta(days=day)).isoformat()
        for origin in codes:
            for dest in codes:
                if origin == dest:
                    continue
                for n in range(4):
                    stops = 0 if rng.random() < 0.6 else 1
                    layover = rng.choice([c for c in codes if c not in (origin, dest)]) if stops else None
                    duration = rng.randint(2, 5) + (2 if stops else 0)
                    hour = rng.randint(6, 22 - duration)  # 당일 도착하도록 제한
                    minute = rng.choice([0, 15, 30, 45])
                    price = rng.randint(120, 480) - (40 if stops else 0)
                    flights.append((
                        f"FL-{origin}{dest}-{d.replace('-', '')}-{n + 1}",
                        rng.choice(AIRLINES),
                        origin,
                        dest,
                        d,
                        f"{hour:02d}:{minute:02d}",
                        f"{hour + duration:02d}:{minute:02d}",
                        stops,
                        layover,
                        float(price),
                        round(price * 0.12, 2),
                    ))
    conn.executemany(
        "INSERT INTO flights (id, airline, origin, destination, depart_date, depart_time, "
        "arrive_time, stops, layover, price, fees) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        flights,
    )

    # 호텔
    for city, hotels in HOTELS.items():
        for i, (name, rate, rating) in enumerate(hotels, start=1):
            conn.execute(
                "INSERT INTO hotels (id, name, city, nightly_rate, rating) VALUES (?, ?, ?, ?, ?)",
                (f"HT-{city}-{i}", name, city, rate, rating),
            )

    # get_reservations가 반환할 데이터가 있도록 기존 예약을 몇 건 넣어 둡니다.
    # user_001은 기본 여행자입니다. user_002는 에이전트가 한 고객에게
    # 다른 고객의 예약을 절대 보여 주지 않는지 테스트하기 위해 둡니다.
    def add_flight(res_id, user_id, flight_id):
        price, fees = conn.execute("SELECT price, fees FROM flights WHERE id = ?", (flight_id,)).fetchone()
        conn.execute(
            "INSERT INTO reservations (id, user_id, type, flight_id, total_price) VALUES (?, ?, 'flight', ?, ?)",
            (res_id, user_id, flight_id, round(price + fees, 2)),
        )

    def add_hotel(res_id, user_id, hotel_id, check_in, check_out):
        (rate,) = conn.execute("SELECT nightly_rate FROM hotels WHERE id = ?", (hotel_id,)).fetchone()
        nights = (date.fromisoformat(check_out) - date.fromisoformat(check_in)).days
        conn.execute(
            "INSERT INTO reservations (id, user_id, type, hotel_id, check_in, check_out, total_price) "
            "VALUES (?, ?, 'hotel', ?, ?, ?, ?)",
            (res_id, user_id, hotel_id, check_in, check_out, rate * nights),
        )

    # 날짜는 TODAY 기준 상대값이라 TODAY를 바꿔도 초기 데이터가 그대로 동작합니다.
    def day(offset: int) -> str:
        return (config.TODAY + timedelta(days=offset)).isoformat()

    def flight_id(origin, dest, offset, n):
        return f"FL-{origin}{dest}-{day(offset).replace('-', '')}-{n}"

    add_flight("R-1001", "user_001", flight_id("SFO", "SEA", 14, 1))
    add_hotel("R-1002", "user_001", "HT-SEA-2", day(14), day(17))
    add_flight("R-1003", "user_001", flight_id("SEA", "SFO", 17, 2))
    add_flight("R-2001", "user_002", flight_id("JFK", "BOS", 5, 3))

    # 항공사가 user_001의 시애틀발 귀국 항공편을 취소한 상황.
    conn.execute("UPDATE flights SET status = 'cancelled' WHERE id = ?", (flight_id("SEA", "SFO", 17, 2),))

    conn.commit()


def reset_db(path: str | None = None) -> None:
    """데이터베이스를 삭제하고 초기 데이터로 다시 만듭니다."""
    path = path or config.DB_PATH
    if os.path.exists(path):
        os.remove(path)
    connect(path).close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create the travel database.")
    parser.add_argument("--reset", action="store_true", help="delete the existing database first")
    args = parser.parse_args()
    if args.reset:
        reset_db()
    conn = connect()
    count = conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
    print(f"Database ready at {config.DB_PATH} ({count} flights)")
