from datetime import date, timedelta
from functools import wraps
import os
import secrets
import hmac

import mysql.connector
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

from database import MySQLDatabase
from models import AccountService, BookingService, OperationalReportRepository, TripRepository, TripUpdateService


DATABASE = MySQLDatabase()
app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("BSS_SECRET_KEY", "development-only-change-this-key")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
)


def get_db():
    if "db" not in g:
        g.db = DATABASE.connect()
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def role_required(*roles):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not getattr(g, "current_user", None):
                flash("Please sign in to continue.", "info")
                return redirect(url_for("login"))
            if roles and g.current_user["role"] not in roles:
                flash("Your account does not have access to that page.", "error")
                return redirect(url_for("index"))
            return view(*args, **kwargs)
        return wrapped
    return decorate


@app.before_request
def load_current_user_and_check_csrf():
    g.current_user = None
    if request.endpoint == "static":
        return
    user_id = session.get("user_id")
    if user_id:
        g.current_user = get_db().execute(
            "SELECT user_id,name,email,phone,role FROM users WHERE user_id=? AND is_active=1",
            (user_id,),
        ).fetchone()
        if not g.current_user:
            session.clear()
    if request.method == "POST":
        provided = request.form.get("_csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not hmac.compare_digest(provided, expected):
            abort(400, description="The form expired. Refresh the page and try again.")


@app.context_processor
def expose_template_helpers():
    def csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_urlsafe(32)
        return session["_csrf_token"]
    return {"csrf_token": csrf_token, "current_user": g.current_user}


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
        CREATE TABLE IF NOT EXISTS users (
            user_id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(120) NOT NULL,
            email VARCHAR(254) NOT NULL UNIQUE,
            phone VARCHAR(30) NOT NULL DEFAULT '',
            password_hash VARCHAR(255) NOT NULL,
            role VARCHAR(20) NOT NULL,
            is_active TINYINT NOT NULL DEFAULT 1,
            created_at DATETIME NOT NULL,
            INDEX ix_users_role(role,is_active)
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
        CREATE TABLE IF NOT EXISTS booking_seats (
            seat_booking_id INT AUTO_INCREMENT PRIMARY KEY,
            booking_id INT NOT NULL,
            trip_id INT NOT NULL,
            seat_no INT NOT NULL,
            CONSTRAINT fk_booking_seat_booking FOREIGN KEY(booking_id) REFERENCES bookings(booking_id),
            CONSTRAINT fk_booking_seat_trip FOREIGN KEY(trip_id) REFERENCES trips(trip_id),
            UNIQUE KEY uq_booking_trip_seat(booking_id,trip_id,seat_no),
            INDEX ix_booking_seat_trip_status(trip_id,seat_no)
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
        CREATE TABLE IF NOT EXISTS refunds (
            refund_id INT AUTO_INCREMENT PRIMARY KEY,
            booking_id INT NOT NULL,
            payment_id INT NOT NULL,
            amount DECIMAL(10,2) NOT NULL,
            status VARCHAR(30) NOT NULL,
            transaction_id VARCHAR(40) NOT NULL,
            created_at DATETIME NOT NULL,
            CONSTRAINT fk_refund_booking FOREIGN KEY(booking_id) REFERENCES bookings(booking_id),
            CONSTRAINT fk_refund_payment FOREIGN KEY(payment_id) REFERENCES payments(payment_id),
            INDEX ix_refund_booking(booking_id, status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        CREATE TABLE IF NOT EXISTS trip_updates (
            update_id INT AUTO_INCREMENT PRIMARY KEY,
            trip_id INT NOT NULL,
            driver_name VARCHAR(120) NOT NULL,
            bus_status VARCHAR(30) NOT NULL,
            current_location VARCHAR(180) NOT NULL,
            update_time DATETIME NOT NULL,
            CONSTRAINT fk_trip_update_trip FOREIGN KEY(trip_id) REFERENCES trips(trip_id),
            INDEX ix_trip_update_latest(trip_id, update_time)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)
    db.execute(
        """INSERT INTO booking_seats(booking_id,trip_id,seat_no)
           SELECT bk.booking_id,bk.trip_id,bk.seat_no FROM bookings bk
           WHERE NOT EXISTS (SELECT 1 FROM booking_seats bs WHERE bs.booking_id=bk.booking_id)"""
    )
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


def has_admin_account(db):
    return bool(db.execute(
        "SELECT user_id FROM users WHERE role='admin' AND is_active=1 LIMIT 1"
    ).fetchone())


def default_destination(user):
    if user["role"] == "admin":
        return url_for("admin")
    if user["role"] == "driver":
        return url_for("driver_updates")
    return url_for("index")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(default_destination(g.current_user))
    if request.method == "POST":
        user = AccountService(get_db()).authenticate(
            request.form.get("email", ""),
            request.form.get("password", ""),
            request.form.get("role", ""),
        )
        if not user:
            flash("Those sign-in details do not match an active account and selected role.", "error")
        else:
            session.clear()
            session["user_id"] = user["user_id"]
            flash(f"Welcome, {user['name']}.", "success")
            return redirect(default_destination(user))
    return render_template("login.html", admin_setup_available=not has_admin_account(get_db()))


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.current_user:
        return redirect(default_destination(g.current_user))
    if request.method == "POST":
        db = get_db()
        try:
            AccountService(db).create_user(
                request.form.get("name", ""), request.form.get("email", ""),
                request.form.get("phone", ""), request.form.get("password", ""), "passenger",
            )
            db.commit()
            flash("Passenger account created. You can now sign in.", "success")
            return redirect(url_for("login"))
        except (ValueError, mysql.connector.Error) as exc:
            db.rollback()
            flash(str(exc) or "Account could not be created.", "error")
    return render_template("register.html")


@app.route("/setup/admin", methods=["GET", "POST"])
def setup_admin():
    db = get_db()
    if has_admin_account(db):
        flash("An administrator account is already set up.", "info")
        return redirect(url_for("login"))
    if request.method == "POST":
        try:
            AccountService(db).create_user(
                request.form.get("name", ""), request.form.get("email", ""),
                request.form.get("phone", ""), request.form.get("password", ""), "admin",
            )
            db.commit()
            flash("Administrator account created. Sign in with the administrator role.", "success")
            return redirect(url_for("login"))
        except (ValueError, mysql.connector.Error) as exc:
            db.rollback()
            flash(str(exc) or "Administrator account could not be created.", "error")
    return render_template("setup_admin.html")


@app.post("/logout")
def logout():
    session.clear()
    flash("You have signed out.", "info")
    return redirect(url_for("index"))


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
        """SELECT bs.seat_no FROM booking_seats bs JOIN bookings bk USING(booking_id)
           WHERE bs.trip_id = ? AND bk.status = 'Confirmed'""", (trip_id,)
    ).fetchall()}
    update = get_db().execute(
        """SELECT driver_name,bus_status,current_location,update_time FROM trip_updates
           WHERE trip_id = ? ORDER BY update_time DESC,update_id DESC LIMIT 1""",
        (trip_id,),
    ).fetchone()
    return render_template("trip.html", trip=trip, booked=booked, update=update)


@app.post("/book/<int:trip_id>")
@role_required("passenger")
def create_booking(trip_id):
    db = get_db()
    trip = TripRepository(db).get(trip_id)
    if not trip:
        flash("That trip could not be found.", "error")
        return redirect(url_for("index"))
    try:
        code, paid, transaction_id, total_amount = BookingService(db).submit(
            trip=trip,
            seat_nos=request.form.getlist("seat_nos"),
            name=g.current_user["name"],
            email=g.current_user["email"],
            phone=g.current_user["phone"],
            simulated_result=request.form.get("payment_result", ""),
        )
    except (ValueError, mysql.connector.Error) as exc:
        db.rollback()
        flash(str(exc) or "That seat is no longer available. Please choose another.", "error")
        return redirect(url_for("trip_details", trip_id=trip_id))
    if paid:
        return redirect(url_for("ticket", booking_code=code))
    return render_template("payment_result.html", trip=trip, paid=False,
                           booking_code=code, transaction_id=transaction_id,
                           total_amount=total_amount)


@app.get("/ticket/<booking_code>")
@role_required("passenger")
def ticket(booking_code):
    db = get_db()
    row = db.execute(
        """SELECT bk.*, t.travel_date,t.departure_time,t.arrival_time,t.fare,
                  r.source,r.destination,r.stops,b.operator,b.registration_no,
                  t.boarding_point,t.boarding_time
           FROM bookings bk JOIN trips t USING(trip_id)
           JOIN routes r USING(route_id) JOIN buses b USING(bus_id)
           WHERE bk.booking_code = ? AND bk.passenger_email = ?
             AND bk.status IN ('Confirmed','Cancelled')""",
        (booking_code, g.current_user["email"]),
    ).fetchone()
    if not row:
        flash("Confirmed ticket not found.", "error")
        return redirect(url_for("index"))
    payment = db.execute(
        "SELECT transaction_id,amount FROM payments WHERE booking_id = ? AND status = 'Successful' ORDER BY payment_id DESC LIMIT 1",
        (row["booking_id"],),
    ).fetchone()
    seats = db.execute(
        "SELECT seat_no FROM booking_seats WHERE booking_id=? ORDER BY seat_no",
        (row["booking_id"],),
    ).fetchall()
    refund = db.execute(
        "SELECT status,amount,transaction_id FROM refunds WHERE booking_id = ? ORDER BY refund_id DESC LIMIT 1",
        (row["booking_id"],),
    ).fetchone()
    return render_template("ticket.html", booking=row,
                           transaction_id=payment["transaction_id"] if payment else "",
                           total_amount=payment["amount"] if payment else 0,
                           seat_nos=[seat["seat_no"] for seat in seats],
                           refund=refund)


@app.post("/cancel/<booking_code>")
@role_required("passenger")
def cancel_booking(booking_code):
    db = get_db()
    owner = db.execute(
        "SELECT passenger_email FROM bookings WHERE booking_code=?", (booking_code,)
    ).fetchone()
    if not owner or owner["passenger_email"] != g.current_user["email"]:
        abort(404)
    try:
        refund_amount, transaction_id = BookingService(db).cancel(booking_code)
    except (ValueError, mysql.connector.Error) as exc:
        db.rollback()
        return render_template("cancellation_result.html", success=False,
                               booking_code=booking_code, error=str(exc))
    return render_template("cancellation_result.html", booking_code=booking_code,
                           success=True, refund_amount=refund_amount,
                           transaction_id=transaction_id)


@app.route("/admin", methods=["GET", "POST"])
@role_required("admin")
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


@app.route("/driver/updates", methods=["GET", "POST"])
@role_required("driver")
def driver_updates():
    db = get_db()
    if request.method == "POST":
        try:
            TripUpdateService(db).submit(
                trip_id=int(request.form.get("trip_id", "0")),
                driver_name=g.current_user["name"],
                bus_status=request.form.get("bus_status", ""),
                current_location=request.form.get("current_location", ""),
            )
            db.commit()
            flash("Trip update saved.", "success")
        except (ValueError, mysql.connector.Error) as exc:
            db.rollback()
            flash(str(exc) or "The trip update could not be saved.", "error")
        return redirect(url_for("driver_updates"))

    trips = db.execute(
        """SELECT t.trip_id,t.travel_date,t.departure_time,t.status,r.source,r.destination,b.operator
           FROM trips t JOIN routes r USING(route_id) JOIN buses b USING(bus_id)
           WHERE t.travel_date >= ? AND t.status NOT IN ('Cancelled','Completed')
           ORDER BY t.travel_date,t.departure_time""",
        (date.today(),),
    ).fetchall()
    updates = db.execute(
        """SELECT u.trip_id,u.driver_name,u.bus_status,u.current_location,u.update_time,
                  r.source,r.destination,b.operator
           FROM trip_updates u JOIN trips t USING(trip_id)
           JOIN routes r USING(route_id) JOIN buses b USING(bus_id)
           ORDER BY u.update_time DESC,u.update_id DESC LIMIT 30"""
    ).fetchall()
    return render_template("driver_updates.html", trips=trips, updates=updates,
                           statuses=TripUpdateService.STATUSES)


@app.get("/admin/reports")
@role_required("admin")
def admin_reports():
    summary, trips, updates = OperationalReportRepository(get_db()).generate()
    return render_template("reports.html", summary=summary, trips=trips, updates=updates)


@app.route("/admin/accounts", methods=["GET", "POST"])
@role_required("admin")
def admin_accounts():
    db = get_db()
    if request.method == "POST":
        try:
            role = request.form.get("role", "")
            if role not in {"driver", "admin"}:
                raise ValueError("Choose Driver or Administrator / manager.")
            AccountService(db).create_user(
                request.form.get("name", ""), request.form.get("email", ""),
                request.form.get("phone", ""), request.form.get("password", ""), role,
            )
            db.commit()
            flash(f"{role.title()} account created.", "success")
        except (ValueError, mysql.connector.Error) as exc:
            db.rollback()
            flash(str(exc) or "The account could not be created.", "error")
        return redirect(url_for("admin_accounts"))
    users = db.execute(
        """SELECT name,email,phone,role,created_at FROM users
           WHERE role IN ('driver','admin') ORDER BY role,name"""
    ).fetchall()
    return render_template("admin_accounts.html", users=users)


@app.cli.command("init-db")
def init_db_command():
    init_db()
    print("Initialized the Bus Service System MySQL schema and demo data.")


init_db()

if __name__ == "__main__":
    app.run(debug=True)
