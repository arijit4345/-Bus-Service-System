from datetime import date, timedelta
from pathlib import Path
import sqlite3

from flask import Flask, flash, g, redirect, render_template, request, url_for

from models import BookingService, TripRepository


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "bss.sqlite3"

app = Flask(__name__)
app.config["SECRET_KEY"] = "bss-student-prototype-change-before-deployment"
app.config["DATABASE"] = str(DATABASE)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS routes (
            route_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            destination TEXT NOT NULL,
            stops TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS buses (
            bus_id INTEGER PRIMARY KEY AUTOINCREMENT,
            registration_no TEXT NOT NULL UNIQUE,
            operator TEXT NOT NULL,
            capacity INTEGER NOT NULL CHECK (capacity > 0)
        );
        CREATE TABLE IF NOT EXISTS trips (
            trip_id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_id INTEGER NOT NULL REFERENCES routes(route_id),
            bus_id INTEGER NOT NULL REFERENCES buses(bus_id),
            travel_date TEXT NOT NULL,
            departure_time TEXT NOT NULL,
            arrival_time TEXT NOT NULL,
            fare REAL NOT NULL CHECK (fare >= 0),
            boarding_point TEXT NOT NULL,
            boarding_time TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Scheduled'
        );
        CREATE TABLE IF NOT EXISTS bookings (
            booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_code TEXT UNIQUE,
            trip_id INTEGER NOT NULL REFERENCES trips(trip_id),
            seat_no INTEGER NOT NULL,
            passenger_name TEXT NOT NULL,
            passenger_email TEXT NOT NULL,
            passenger_phone TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Confirmed',
            created_at TEXT NOT NULL DEFAULT ''
        );
    """)
    booking_columns = {row[1] for row in db.execute("PRAGMA table_info(bookings)")}
    if "booking_code" not in booking_columns:
        db.execute("ALTER TABLE bookings RENAME TO bookings_legacy")
        db.execute("""CREATE TABLE bookings (
            booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_code TEXT UNIQUE NOT NULL,
            trip_id INTEGER NOT NULL REFERENCES trips(trip_id),
            seat_no INTEGER NOT NULL,
            passenger_name TEXT NOT NULL,
            passenger_email TEXT NOT NULL,
            passenger_phone TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Confirmed',
            created_at TEXT NOT NULL DEFAULT ''
        )""")
        db.execute("""INSERT INTO bookings(booking_id,booking_code,trip_id,seat_no,passenger_name,
            passenger_email,passenger_phone,status,created_at)
            SELECT booking_id,'BSS-LEGACY-'||booking_id,trip_id,seat_no,passenger_name,
            passenger_email,'',status,'' FROM bookings_legacy""")
        db.execute("DROP TABLE bookings_legacy")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS ux_active_trip_seat
        ON bookings(trip_id,seat_no) WHERE status IN ('Pending','Confirmed')""")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS payments (
            payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER NOT NULL REFERENCES bookings(booking_id),
            amount REAL NOT NULL,
            method TEXT NOT NULL,
            status TEXT NOT NULL,
            transaction_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
    """)
    count = db.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
    if count == 0:
        today = date.today()
        routes = [
            ("Kolkata", "Durgapur", "Bardhaman, Panagarh"),
            ("Kolkata", "Siliguri", "Krishnanagar, Berhampore, Malda"),
            ("Durgapur", "Kolkata", "Panagarh, Bardhaman"),
        ]
        db.executemany("INSERT INTO routes(source,destination,stops) VALUES(?,?,?)", routes)
        buses = [
            ("WB-19A-4101", "North Bengal Express", 24),
            ("WB-19B-2280", "GreenLine Coaches", 28),
            ("WB-39C-9007", "CityLink Travels", 20),
        ]
        db.executemany("INSERT INTO buses(registration_no,operator,capacity) VALUES(?,?,?)", buses)
        route_ids = [row[0] for row in db.execute("SELECT route_id FROM routes ORDER BY route_id")]
        bus_ids = [row[0] for row in db.execute("SELECT bus_id FROM buses ORDER BY bus_id")]
        trips = [
            (route_ids[0], bus_ids[0], (today + timedelta(days=1)).isoformat(), "06:30", "10:15", 420, "Esplanade Bus Stand", "06:00", "Scheduled"),
            (route_ids[0], bus_ids[1], (today + timedelta(days=1)).isoformat(), "09:00", "12:45", 390, "Babughat Bus Stand", "08:30", "Scheduled"),
            (route_ids[1], bus_ids[1], (today + timedelta(days=2)).isoformat(), "20:15", "07:30", 950, "Esplanade Bus Stand", "19:45", "Scheduled"),
            (route_ids[2], bus_ids[2], (today + timedelta(days=1)).isoformat(), "15:00", "18:45", 410, "Durgapur City Centre", "14:30", "Scheduled"),
        ]
        db.executemany("""INSERT INTO trips(route_id,bus_id,travel_date,departure_time,
            arrival_time,fare,boarding_point,boarding_time,status) VALUES(?,?,?,?,?,?,?,?,?)""", trips)
        db.commit()
    db.close()


@app.get("/")
def index():
    source = request.args.get("source", "")
    destination = request.args.get("destination", "")
    travel_date = request.args.get("travel_date", "")
    searched = bool(source or destination or travel_date)
    trips = []
    if searched:
        if not source.strip() or not destination.strip():
            flash("Enter both a source and destination to search.", "error")
        elif travel_date and travel_date < date.today().isoformat():
            flash("Choose today or a future travel date.", "error")
        else:
            trips = TripRepository(get_db()).search(source, destination, travel_date or None)
            if not trips:
                flash("No buses match those search details.", "info")
    return render_template("index.html", trips=trips, source=source,
                           destination=destination, travel_date=travel_date,
                           today=date.today().isoformat(), searched=searched)


@app.get("/trip/<int:trip_id>")
def trip_details(trip_id):
    trip = TripRepository(get_db()).get(trip_id)
    if not trip:
        flash("That trip could not be found.", "error")
        return redirect(url_for("index"))
    booked = {row[0] for row in get_db().execute(
        "SELECT seat_no FROM bookings WHERE trip_id = ? AND status = 'Confirmed'", (trip_id,)
    ).fetchall()}
    return render_template("trip.html", trip=trip, booked=booked)


@app.post("/book/<int:trip_id>")
def create_booking(trip_id):
    db = get_db()
    trip = TripRepository(db).get(trip_id)
    if not trip:
        flash("That trip could not be found.", "error")
        return redirect(url_for("index"))
    try:
        code, paid, transaction_id = BookingService(db).submit(
            trip=trip,
            seat_no=int(request.form.get("seat_no", "0")),
            name=request.form.get("passenger_name", ""),
            email=request.form.get("passenger_email", ""),
            phone=request.form.get("passenger_phone", ""),
            simulated_result=request.form.get("payment_result", ""),
        )
    except (ValueError, sqlite3.IntegrityError) as exc:
        db.rollback()
        flash(str(exc) or "That seat is no longer available. Please choose another.", "error")
        return redirect(url_for("trip_details", trip_id=trip_id))
    if paid:
        return redirect(url_for("ticket", booking_code=code))
    return render_template("payment_result.html", trip=trip, paid=False,
                           booking_code=code, transaction_id=transaction_id)


@app.get("/ticket/<booking_code>")
def ticket(booking_code):
    row = get_db().execute(
        """SELECT bk.*, t.travel_date,t.departure_time,t.arrival_time,t.fare,
                  r.source,r.destination,r.stops,b.operator,b.registration_no,
                  t.boarding_point,t.boarding_time
           FROM bookings bk JOIN trips t USING(trip_id)
           JOIN routes r USING(route_id) JOIN buses b USING(bus_id)
           WHERE bk.booking_code = ? AND bk.status = 'Confirmed'""",
        (booking_code,),
    ).fetchone()
    if not row:
        flash("Confirmed ticket not found.", "error")
        return redirect(url_for("index"))
    payment = get_db().execute(
        "SELECT transaction_id FROM payments WHERE booking_id = ? AND status = 'Successful' ORDER BY payment_id DESC LIMIT 1",
        (row["booking_id"],),
    ).fetchone()
    return render_template("ticket.html", booking=row, transaction_id=payment[0] if payment else "")


@app.route("/admin", methods=["GET", "POST"])
def admin():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "route":
                source = request.form.get("source", "").strip()
                destination = request.form.get("destination", "").strip()
                stops = request.form.get("stops", "").strip()
                if not source or not destination:
                    raise ValueError("Route source and destination are required.")
                db.execute("INSERT INTO routes(source,destination,stops) VALUES(?,?,?)", (source, destination, stops))
            elif action == "bus":
                registration = request.form.get("registration_no", "").strip()
                operator = request.form.get("operator", "").strip()
                capacity = int(request.form.get("capacity", "0"))
                if not registration or not operator or capacity < 1:
                    raise ValueError("Enter a registration, operator, and positive seat capacity.")
                db.execute("INSERT INTO buses(registration_no,operator,capacity) VALUES(?,?,?)", (registration, operator, capacity))
            elif action == "trip":
                route_id = int(request.form.get("route_id", "0"))
                bus_id = int(request.form.get("bus_id", "0"))
                fare = float(request.form.get("fare", "-1"))
                required = [request.form.get(key, "").strip() for key in ("travel_date", "departure_time", "arrival_time", "boarding_point", "boarding_time")]
                if not all(required) or fare < 0:
                    raise ValueError("Complete all trip fields and enter a valid fare.")
                db.execute("""INSERT INTO trips(route_id,bus_id,travel_date,departure_time,arrival_time,
                    fare,boarding_point,boarding_time,status) VALUES(?,?,?,?,?,?,?,?, 'Scheduled')""",
                    (route_id, bus_id, *required[:1], *required[1:3], fare, *required[3:]))
            else:
                raise ValueError("Choose a valid management action.")
            db.commit()
            flash("Record added successfully.", "success")
        except (ValueError, sqlite3.IntegrityError) as exc:
            db.rollback()
            flash(str(exc) or "The record could not be saved; check for duplicates.", "error")
        return redirect(url_for("admin"))

    routes = db.execute("SELECT * FROM routes ORDER BY source,destination").fetchall()
    buses = db.execute("SELECT * FROM buses ORDER BY operator").fetchall()
    trips = db.execute("""SELECT t.*, r.source, r.destination, b.operator
                         FROM trips t JOIN routes r USING(route_id)
                         JOIN buses b USING(bus_id) ORDER BY t.travel_date,t.departure_time""").fetchall()
    return render_template("admin.html", routes=routes, buses=buses, trips=trips,
                           today=date.today().isoformat())


@app.cli.command("init-db")
def init_db_command():
    init_db()
    print(f"Initialized demo database: {DATABASE}")


init_db()

if __name__ == "__main__":
    app.run(debug=True)
