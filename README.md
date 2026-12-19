# Bus Service System prototype

This is the BSS web prototype: a Python/Flask application backed by a MySQL-compatible database, with role-based passenger/driver/admin accounts, passenger search and multi-seat booking, simulated payments, ticketing, cancellation/refunds, driver trip updates, operational reports, and administrator service management.

## Web Application URL: https://bus-service-system-y8ym.onrender.com
## Run locally

1. Install Python 3.10 or later and MySQL Server.
2. In MySQL Workbench, run `database.sql` to create the `bss_db` database.
3. From this folder, create/activate a virtual environment if desired.
4. Install dependencies: `python -m pip install -r requirements.txt`
5. Set the database environment variables for your MySQL server (see below).
6. Start the app: `python app.py`
7. Open `http://127.0.0.1:5000`.

Required configuration is read from environment variables: `BSS_DB_HOST`, `BSS_DB_PORT`, `BSS_DB_NAME`, `BSS_DB_USER`, and `BSS_DB_PASSWORD`. `BSS_SECRET_KEY` should also be set to a random secret. For hosted deployment, set these in the host's secret/environment settings; do not commit passwords or production secrets. Set `BSS_DB_SSL_CA` if the database provider requires a CA certificate. The app creates its tables and demonstration data on first startup after the database exists.

Example PowerShell setup for a local MySQL server (replace the password with your local MySQL password):

```powershell
$env:BSS_DB_HOST = "127.0.0.1"
$env:BSS_DB_PORT = "3306"
$env:BSS_DB_NAME = "bss_db"
$env:BSS_DB_USER = "root"
$env:BSS_DB_PASSWORD = "your-local-mysql-password"
$env:BSS_SECRET_KEY = "a-long-random-development-secret"
```

Tables and sample data are created automatically on first run, after `bss_db` exists. Existing single-seat bookings are migrated into the seat detail table automatically. Passenger registration is self-service. On first deployment, create the initial administrator at `/setup/admin`; that page closes after the first admin is created. Administrators can create driver and additional admin accounts. Passengers choose multiple seats and are charged `fare × selected seat count`; a booking has one bill and one ticket reference. Sample schedules and simulated payment/refund outcomes are for demonstration only; no card or bank details are collected.

## Increment plan

- Increment 1: bus search, trip details, and management of buses/routes/schedules.
- Increment 2: seat selection, booking, ticket generation, and payment simulation.
- Increment 3: cancellation/refund handling, driver trip updates, and operational reports.
- Increment 4: role-based sign-in, passenger registration, account management, multi-seat booking, and billing refinement.

The final demo will cover at least six of the eleven non-login functional requirements. The exact requirement coverage will be tracked in the SRS/test-plan mapping.

For deployment, use a production WSGI server and a managed or hosted MySQL instance. The application reads database and secret settings from environment variables so credentials are not stored in source files.
