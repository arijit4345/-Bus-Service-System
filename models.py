"""Domain objects and read operations for the Bus Service System prototype."""

from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class Route:
    route_id: int
    source: str
    destination: str
    stops: str


@dataclass(frozen=True)
class Bus:
    bus_id: int
    registration_no: str
    operator: str
    capacity: int


@dataclass(frozen=True)
class Trip:
    trip_id: int
    route: Route
    bus: Bus
    travel_date: date
    departure_time: str
    arrival_time: str
    fare: float
    boarding_point: str
    boarding_time: str
    status: str
    booked_seats: int = 0

    @property
    def available_seats(self) -> int:
        return max(0, self.bus.capacity - self.booked_seats)


class TripRepository:
    """Queries trips and converts persisted rows into domain objects."""

    def __init__(self, connection):
        self.connection = connection

    def search(self, source: str, destination: str, travel_date: Optional[str] = None):
        sql = """
            SELECT t.*, r.source, r.destination, r.stops,
                   b.registration_no, b.operator, b.capacity,
                   (SELECT COUNT(*) FROM bookings bk
                    WHERE bk.trip_id = t.trip_id AND bk.status = 'Confirmed') AS booked_seats
            FROM trips t
            JOIN routes r ON r.route_id = t.route_id
            JOIN buses b ON b.bus_id = t.bus_id
            WHERE lower(r.source) LIKE lower(?)
              AND lower(r.destination) LIKE lower(?)
              AND t.status = 'Scheduled'
        """
        values = [f"%{source.strip()}%", f"%{destination.strip()}%"]
        if travel_date:
            sql += " AND t.travel_date = ?"
            values.append(travel_date)
        sql += " ORDER BY t.travel_date, t.departure_time"
        rows = self.connection.execute(sql, values).fetchall()
        return [self._to_trip(row) for row in rows]

    def get(self, trip_id: int):
        row = self.connection.execute(
            """SELECT t.*, r.source, r.destination, r.stops,
                      b.registration_no, b.operator, b.capacity,
                      (SELECT COUNT(*) FROM bookings bk
                       WHERE bk.trip_id = t.trip_id AND bk.status = 'Confirmed') AS booked_seats
               FROM trips t JOIN routes r ON r.route_id = t.route_id
               JOIN buses b ON b.bus_id = t.bus_id WHERE t.trip_id = ?""",
            (trip_id,),
        ).fetchone()
        return self._to_trip(row) if row else None

    @staticmethod
    def _to_trip(row):
        return Trip(
            trip_id=row["trip_id"],
            route=Route(row["route_id"], row["source"], row["destination"], row["stops"]),
            bus=Bus(row["bus_id"], row["registration_no"], row["operator"], row["capacity"]),
            travel_date=date.fromisoformat(row["travel_date"]),
            departure_time=row["departure_time"],
            arrival_time=row["arrival_time"],
            fare=row["fare"],
            boarding_point=row["boarding_point"],
            boarding_time=row["boarding_time"],
            status=row["status"],
            booked_seats=row["booked_seats"],
        )
