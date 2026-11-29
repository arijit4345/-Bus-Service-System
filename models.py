"""Domain objects and read operations for the Bus Service System prototype."""

from dataclasses import dataclass
from datetime import date, datetime
import secrets
from typing import Optional
from werkzeug.security import check_password_hash, generate_password_hash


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
                   (SELECT COUNT(*) FROM booking_seats bs JOIN bookings bk USING(booking_id)
                    WHERE bs.trip_id = t.trip_id AND bk.status = 'Confirmed') AS booked_seats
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
                      (SELECT COUNT(*) FROM booking_seats bs JOIN bookings bk USING(booking_id)
                       WHERE bs.trip_id = t.trip_id AND bk.status = 'Confirmed') AS booked_seats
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


class AccountService:
    """Creates and authenticates role-specific application accounts."""

    ROLES = {"passenger", "driver", "admin"}

    def __init__(self, connection):
        self.connection = connection

    def create_user(self, name: str, email: str, phone: str, password: str, role: str):
        name, email, phone = name.strip(), email.strip().lower(), phone.strip()
        if not name or len(name) > 120:
            raise ValueError("Enter a name up to 120 characters.")
        if not email or len(email) > 254 or "@" not in email:
            raise ValueError("Enter a valid email address.")
        if role not in self.ROLES:
            raise ValueError("Choose a valid account role.")
        if role == "passenger" and not phone:
            raise ValueError("Enter a phone number for the passenger account.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        exists = self.connection.execute("SELECT user_id FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            raise ValueError("An account with that email already exists.")
        self.connection.execute(
            """INSERT INTO users(name,email,phone,password_hash,role,is_active,created_at)
               VALUES(?,?,?,?,?,1,?)""",
            (name, email, phone, generate_password_hash(password), role, datetime.now()),
        )

    def authenticate(self, email: str, password: str, role: str):
        if role not in self.ROLES:
            return None
        user = self.connection.execute(
            """SELECT user_id,name,email,phone,password_hash,role FROM users
               WHERE email = ? AND role = ? AND is_active = 1""",
            (email.strip().lower(), role),
        ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            return user
        return None


class BookingService:
    """Creates bookings and records simulated gateway payment outcomes."""

    def __init__(self, connection):
        self.connection = connection

    def submit(self, trip: Trip, seat_nos: list, name: str, email: str, phone: str,
               simulated_result: str):
        try:
            requested_seats = [int(seat_no) for seat_no in seat_nos]
        except (TypeError, ValueError):
            raise ValueError("Choose one or more valid seats.")
        if not requested_seats:
            raise ValueError("Choose at least one seat.")
        if len(set(requested_seats)) != len(requested_seats):
            raise ValueError("A seat can only be selected once.")
        if any(seat_no < 1 or seat_no > trip.bus.capacity for seat_no in requested_seats):
            raise ValueError("Choose valid seat numbers for this bus.")
        requested_seats.sort()
        if not name.strip() or not email.strip() or not phone.strip():
            raise ValueError("Your passenger profile needs a name, email, and phone number.")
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
            placeholders = ",".join("?" for _ in requested_seats)
            existing = db.execute(
                f"""SELECT bs.seat_no FROM booking_seats bs JOIN bookings bk USING(booking_id)
                    WHERE bs.trip_id = ? AND bs.seat_no IN ({placeholders})
                      AND bk.status IN ('Pending','Confirmed')""",
                [trip.trip_id, *requested_seats],
            ).fetchall()
            if existing:
                occupied = ", ".join(str(row["seat_no"]) for row in existing)
                raise ValueError(f"Seat(s) {occupied} were just booked. Please select again.")

            code = "BSS-" + datetime.now().strftime("%y%m%d") + "-" + secrets.token_hex(3).upper()
            total_amount = trip.fare * len(requested_seats)
            cursor = db.execute(
                """INSERT INTO bookings(booking_code,trip_id,seat_no,passenger_name,passenger_email,
                       passenger_phone,status,created_at) VALUES(?,?,?,?,?,?, 'Pending',?)""",
                (code, trip.trip_id, requested_seats[0], name.strip(), email.strip(), phone.strip(), datetime.now()),
            )
            booking_id = cursor.lastrowid
            db.executemany(
                "INSERT INTO booking_seats(booking_id,trip_id,seat_no) VALUES(?,?,?)",
                [(booking_id, trip.trip_id, seat_no) for seat_no in requested_seats],
            )
            paid = simulated_result == "success"
            payment_status = "Successful" if paid else "Failed"
            transaction_id = "SIM-" + secrets.token_hex(4).upper()
            db.execute(
                """INSERT INTO payments(booking_id,amount,method,status,transaction_id,created_at)
                   VALUES(?,?,'Demo gateway',?,?,?)""",
                (booking_id, total_amount, payment_status, transaction_id, datetime.now()),
            )
            final_status = "Confirmed" if paid else "Payment Failed"
            db.execute("UPDATE bookings SET status = ? WHERE booking_id = ?", (final_status, booking_id))
            db.commit()
            return code, paid, transaction_id, total_amount
        except Exception:
            db.rollback()
            raise

    def cancel(self, booking_code: str):
        db = self.connection
        db.commit()
        db.start_transaction()
        try:
            booking = db.execute(
                """SELECT bk.booking_id,bk.status,t.travel_date,t.departure_time,t.fare
                   FROM bookings bk JOIN trips t USING(trip_id)
                   WHERE bk.booking_code = ? FOR UPDATE""",
                (booking_code,),
            ).fetchone()
            if not booking:
                raise ValueError("Booking reference not found.")
            if booking["status"] != "Confirmed":
                raise ValueError("Only confirmed bookings can be cancelled.")

            departure = datetime.combine(
                booking["travel_date"] if isinstance(booking["travel_date"], date)
                else date.fromisoformat(booking["travel_date"]),
                datetime.strptime(booking["departure_time"], "%H:%M").time(),
            )
            if departure <= datetime.now():
                raise ValueError("Cancellation is available only before the trip departs.")

            payment = db.execute(
                """SELECT payment_id,amount FROM payments WHERE booking_id = ? AND status = 'Successful'
                   ORDER BY payment_id DESC LIMIT 1 FOR UPDATE""",
                (booking["booking_id"],),
            ).fetchone()
            if not payment:
                raise ValueError("No successful payment was found for this booking.")

            transaction_id = "SIM-RF-" + secrets.token_hex(4).upper()
            db.execute("UPDATE bookings SET status = 'Cancelled' WHERE booking_id = ?",
                       (booking["booking_id"],))
            db.execute(
                """INSERT INTO refunds(booking_id,payment_id,amount,status,transaction_id,created_at)
                   VALUES(?,?,?,'Successful',?,?)""",
                (booking["booking_id"], payment["payment_id"], payment["amount"],
                 transaction_id, datetime.now()),
            )
            db.commit()
            return payment["amount"], transaction_id
        except Exception:
            db.rollback()
            raise


class TripUpdateService:
    """Validates and stores driver-submitted trip progress updates."""

    STATUSES = ("On time", "Delayed", "Boarding", "Departed", "Arrived", "Service issue")

    def __init__(self, connection):
        self.connection = connection

    def submit(self, trip_id: int, driver_name: str, bus_status: str, current_location: str):
        driver_name = driver_name.strip()
        current_location = current_location.strip()
        if not driver_name or len(driver_name) > 120:
            raise ValueError("Enter the driver's name (up to 120 characters).")
        if bus_status not in self.STATUSES:
            raise ValueError("Choose a valid bus status.")
        if not current_location or len(current_location) > 180:
            raise ValueError("Enter the current location (up to 180 characters).")
        trip = self.connection.execute(
            "SELECT status FROM trips WHERE trip_id = ?", (trip_id,)
        ).fetchone()
        if not trip or trip["status"] in {"Cancelled", "Completed"}:
            raise ValueError("Choose an active trip.")
        self.connection.execute(
            """INSERT INTO trip_updates(trip_id,driver_name,bus_status,current_location,update_time)
               VALUES(?,?,?,?,?)""",
            (trip_id, driver_name, bus_status, current_location, datetime.now()),
        )


class OperationalReportRepository:
    """Builds summary and trip-level data for the administrator report page."""

    def __init__(self, connection):
        self.connection = connection

    def generate(self):
        booking_summary = self.connection.execute(
            """SELECT COUNT(*) AS total_bookings,
                      COALESCE(SUM(CASE WHEN status='Confirmed' THEN 1 ELSE 0 END),0) AS confirmed,
                      COALESCE(SUM(CASE WHEN status='Cancelled' THEN 1 ELSE 0 END),0) AS cancelled,
                      COALESCE(SUM(CASE WHEN status='Payment Failed' THEN 1 ELSE 0 END),0) AS payment_failed
               FROM bookings"""
        ).fetchone()
        gross_revenue = self.connection.execute(
            "SELECT COALESCE(SUM(amount),0) AS total FROM payments WHERE status='Successful'"
        ).fetchone()["total"]
        refunds = self.connection.execute(
            "SELECT COALESCE(SUM(amount),0) AS total FROM refunds WHERE status='Successful'"
        ).fetchone()["total"]
        summary = dict(booking_summary)
        summary.update(
            gross_revenue=gross_revenue,
            refunds=refunds,
            net_revenue=gross_revenue - refunds,
        )

        trips = self.connection.execute(
            """SELECT t.trip_id,t.travel_date,t.departure_time,t.status,
                      r.source,r.destination,b.operator,b.capacity,
                      (SELECT COUNT(*) FROM booking_seats bs JOIN bookings bk USING(booking_id)
                       WHERE bs.trip_id=t.trip_id AND bk.status='Confirmed') AS confirmed_bookings
               FROM trips t JOIN routes r USING(route_id) JOIN buses b USING(bus_id)
               ORDER BY t.travel_date DESC,t.departure_time"""
        ).fetchall()
        updates = self.connection.execute(
            """SELECT u.trip_id,u.driver_name,u.bus_status,u.current_location,u.update_time
               FROM trip_updates u ORDER BY u.update_time DESC,u.update_id DESC"""
        ).fetchall()
        latest = {}
        for update in updates:
            latest.setdefault(update["trip_id"], update)
        for trip in trips:
            trip["latest_update"] = latest.get(trip["trip_id"])
        return summary, trips, updates[:30]

