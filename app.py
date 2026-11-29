from datetime import date, timedelta
from pathlib import Path
import sqlite3

from flask import Flask, flash, g, redirect, render_template, request, url_for

from models import TripRepository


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
            trip_id INTEGER NOT NULL REFERENCES trips(trip_id),
            seat_no INTEGER NOT NULL,
            passenger_name TEXT NOT NULL,
            passenger_email TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Confirmed',
            UNIQUE (trip_id, seat_no)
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
    return render_template("trip.html", trip=trip)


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
