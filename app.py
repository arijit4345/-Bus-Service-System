from datetime import date, timedelta
import os

import mysql.connector
from flask import Flask, flash, g, redirect, render_template, request, url_for

from database import MySQLDatabase
from models import BookingService, TripRepository


DATABASE = MySQLDatabase()
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("BSS_SECRET_KEY", "development-only-change-this-key")


def get_db():
    if "db" not in g:
        g.db = DATABASE.connect()
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = DATABASE.connect()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS routes (
            route_id INT AUTO_INCREMENT PRIMARY KEY,
            source VARCHAR(120) NOT NULL,
            destination VARCHAR(120) NOT NULL,
            stops TEXT NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        CREATE TABLE IF NOT EXISTS buses (
            bus_id INT AUTO_INCREMENT PRIMARY KEY,
            registration_no VARCHAR(40) NOT NULL UNIQUE,
            operator VARCHAR(120) NOT NULL,
            capacity INT NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        CREATE TABLE IF NOT EXISTS trips (
            trip_id INT AUTO_INCREMENT PRIMARY KEY,
            route_id INT NOT NULL,
            bus_id INT NOT NULL,
            travel_date DATE NOT NULL,
            departure_time VARCHAR(5) NOT NULL,
            arrival_time VARCHAR(5) NOT NULL,
            fare DECIMAL(10,2) NOT NULL,
            boarding_point VARCHAR(180) NOT NULL,
            boarding_time VARCHAR(5) NOT NULL,
            status VARCHAR(30) NOT NULL DEFAULT 'Scheduled',
            CONSTRAINT fk_trip_route FOREIGN KEY(route_id) REFERENCES routes(route_id),
            CONSTRAINT fk_trip_bus FOREIGN KEY(bus_id) REFERENCES buses(bus_id),
            INDEX ix_trip_search(route_id, travel_date, status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        CREATE TABLE IF NOT EXISTS bookings (
            booking_id INT AUTO_INCREMENT PRIMARY KEY,
            booking_code VARCHAR(32) NOT NULL UNIQUE,
            trip_id INT NOT NULL,
            seat_no INT NOT NULL,
            passenger_name VARCHAR(120) NOT NULL,
            passenger_email VARCHAR(254) NOT NULL,
            passenger_phone VARCHAR(30) NOT NULL,
            status VARCHAR(30) NOT NULL DEFAULT 'Pending',
            created_at DATETIME NOT NULL,
            CONSTRAINT fk_booking_trip FOREIGN KEY(trip_id) REFERENCES trips(trip_id),
            INDEX ix_booking_trip_status(trip_id, status),
            INDEX ix_booking_seat(trip_id, seat_no)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        CREATE TABLE IF NOT EXISTS payments (
            payment_id INT AUTO_INCREMENT PRIMARY KEY,
            booking_id INT NOT NULL,
            amount DECIMAL(10,2) NOT NULL,
            method VARCHAR(40) NOT NULL,
            status VARCHAR(30) NOT NULL,
            transaction_id VARCHAR(40) NOT NULL,
            created_at DATETIME NOT NULL,
            CONSTRAINT fk_payment_booking FOREIGN KEY(booking_id) REFERENCES bookings(booking_id),
            INDEX ix_payment_booking(booking_id, status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)
    count = db.execute("SELECT COUNT(*) AS trip_count FROM trips").fetchone()["trip_count"]
    if count == 0:
        today = date.today()
        db.executemany(
            "INSERT INTO routes(source,destination,stops) VALUES(?,?,?)",
            [
                ("Kolkata", "Durgapur", "Bardhaman, Panagarh"),
                ("Kolkata", "Siliguri", "Krishnanagar, Berhampore, Malda"),
                ("Durgapur", "Kolkata", "Panagarh, Bardhaman"),
            ],
        )
        db.executemany(
            "INSERT INTO buses(registration_no,operator,capacity) VALUES(?,?,?)",
            [
                ("WB-19A-4101", "North Bengal Express", 24),
                ("WB-19B-2280", "GreenLine Coaches", 28),
                ("WB-39C-9007", "CityLink Travels", 20),
            ],
        )
        route_ids = [row["route_id"] for row in db.execute("SELECT route_id FROM routes ORDER BY route_id").fetchall()]
        bus_ids = [row["bus_id"] for row in db.execute("SELECT bus_id FROM buses ORDER BY bus_id").fetchall()]
        db.executemany(
            """INSERT INTO trips(route_id,bus_id,travel_date,departure_time,arrival_time,
               fare,boarding_point,boarding_time,status) VALUES(?,?,?,?,?,?,?,?,?)""",
            [
                (route_ids[0], bus_ids[0], today + timedelta(days=1), "06:30", "10:15", 420, "Esplanade Bus Stand", "06:00", "Scheduled"),
                (route_ids[0], bus_ids[1], today + timedelta(days=1), "09:00", "12:45", 390, "Babughat Bus Stand", "08:30", "Scheduled"),
                (route_ids[1], bus_ids[1], today + timedelta(days=2), "20:15", "07:30", 950, "Esplanade Bus Stand", "19:45", "Scheduled"),
                (route_ids[2], bus_ids[2], today + timedelta(days=1), "15:00", "18:45", 410, "Durgapur City Centre", "14:30", "Scheduled"),
            ],
        )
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
    booked = {row["seat_no"] for row in get_db().execute(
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
    except (ValueError, mysql.connector.Error) as exc:
        db.rollback()
        flash(str(exc) or "That seat is no longer available. Please choose another.", "error")
        return redirect(url_for("trip_details", trip_id=trip_id))
    if paid:
        return redirect(url_for("ticket", booking_code=code))
    return render_template("payment_result.html", trip=trip, paid=False,
                           booking_code=code, transaction_id=transaction_id)


@app.get("/ticket/<booking_code>")
def ticket(booking_code):
    db = get_db()
    row = db.execute(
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
    payment = db.execute(
        "SELECT transaction_id FROM payments WHERE booking_id = ? AND status = 'Successful' ORDER BY payment_id DESC LIMIT 1",
        (row["booking_id"],),
    ).fetchone()
    return render_template("ticket.html", booking=row,
                           transaction_id=payment["transaction_id"] if payment else "")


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
        except (ValueError, mysql.connector.Error) as exc:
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
    print("Initialized the Bus Service System MySQL schema and demo data.")


init_db()

if __name__ == "__main__":
    app.run(debug=True)
