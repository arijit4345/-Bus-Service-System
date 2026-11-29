"""Domain objects and read operations for the Bus Service System prototype."""

from dataclasses import dataclass
from datetime import date, datetime
import secrets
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
            travel_date=(row["travel_date"] if isinstance(row["travel_date"], date)
                         else date.fromisoformat(row["travel_date"])),
            departure_time=row["departure_time"],
            arrival_time=row["arrival_time"],
            fare=row["fare"],
            boarding_point=row["boarding_point"],
            boarding_time=row["boarding_time"],
            status=row["status"],
            booked_seats=row["booked_seats"],
        )


@dataclass(frozen=True)
class Booking:
    booking_id: int
    booking_code: str
    trip_id: int
    seat_no: int
    passenger_name: str
    passenger_email: str
    passenger_phone: str
    status: str


class BookingService:
    """Creates bookings and records simulated gateway payment outcomes."""

    def __init__(self, connection):
        self.connection = connection

    def submit(self, trip: Trip, seat_no: int, name: str, email: str, phone: str,
               simulated_result: str):
        if seat_no < 1 or seat_no > trip.bus.capacity:
            raise ValueError("Choose a valid seat number.")
        if not name.strip() or not email.strip() or not phone.strip():
            raise ValueError("Enter the passenger name, email, and phone number.")
        if simulated_result not in {"success", "failure"}:
            raise ValueError("Choose a payment outcome for the demo.")

        db = self.connection
        # End the request's earlier read transaction before starting the booking transaction.
        db.commit()
        db.start_transaction()
        try:
            # Lock the trip row so two simultaneous requests cannot book the same seat.
            db.execute("SELECT trip_id FROM trips WHERE trip_id = ? FOR UPDATE", (trip.trip_id,)).fetchone()
            current = TripRepository(db).get(trip.trip_id)
            if not current or current.status != "Scheduled" or current.travel_date < date.today():
                raise ValueError("This trip is no longer available for booking.")
            existing = db.execute(
                "SELECT 1 FROM bookings WHERE trip_id = ? AND seat_no = ? AND status IN ('Pending','Confirmed')",
                (trip.trip_id, seat_no),
            ).fetchone()
            if existing:
                raise ValueError("That seat has just been booked. Please choose another seat.")

            code = "BSS-" + datetime.now().strftime("%y%m%d") + "-" + secrets.token_hex(3).upper()
            cursor = db.execute(
                """INSERT INTO bookings(booking_code,trip_id,seat_no,passenger_name,passenger_email,
                       passenger_phone,status,created_at) VALUES(?,?,?,?,?,?, 'Pending',?)""",
                (code, trip.trip_id, seat_no, name.strip(), email.strip(), phone.strip(), datetime.now()),
            )
            booking_id = cursor.lastrowid
            paid = simulated_result == "success"
            payment_status = "Successful" if paid else "Failed"
            transaction_id = "SIM-" + secrets.token_hex(4).upper()
            db.execute(
                """INSERT INTO payments(booking_id,amount,method,status,transaction_id,created_at)
                   VALUES(?,?,'Demo gateway',?,?,?)""",
                (booking_id, trip.fare, payment_status, transaction_id, datetime.now()),
            )
            final_status = "Confirmed" if paid else "Payment Failed"
            db.execute("UPDATE bookings SET status = ? WHERE booking_id = ?", (final_status, booking_id))
            db.commit()
            return code, paid, transaction_id
        except Exception:
            db.rollback()
            raise
