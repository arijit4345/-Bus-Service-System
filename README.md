# Bus Service System prototype

This is Increment 1 of the BSS prototype: a Python/Flask web app with SQLite persistence, sample route and schedule data, passenger bus search, trip detail/boarding information, and administrator entry for buses, routes, and schedules.

## Run locally

1. Install Python 3.10 or later.
2. From this folder, create/activate a virtual environment if desired.
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Start the app: `python app.py`
5. Open `http://127.0.0.1:5000`.

The database is created and seeded automatically on first run. Sample data is for demonstration only. Authentication and seat booking/payment are scheduled for later increments. The administrator page is intentionally open in this prototype because login is excluded from the assignment's prototype implementation requirement.

## Increment plan

- Increment 1: bus search, trip details, and management of buses/routes/schedules.
- Increment 2: seat selection, booking, ticket generation, and payment simulation.
- Increment 3: cancellation/refund handling, driver trip updates, and operational reports.
- Increment 4: integration, usability refinement, and test-plan execution.

The final demo will cover at least six of the eleven non-login functional requirements. The exact requirement coverage will be tracked in the SRS/test-plan mapping.
