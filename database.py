"""Small MySQL connection/session wrapper used by the Flask application."""

import os

import mysql.connector


class MySQLSession:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def _sql(statement):
        # Application queries use qmark placeholders so SQL reads consistently.
        return statement.replace("?", "%s")

    def execute(self, statement, params=()):
        cursor = self.connection.cursor(dictionary=True, buffered=True)
        cursor.execute(self._sql(statement), params)
        return cursor

    def executemany(self, statement, rows):
        cursor = self.connection.cursor()
        cursor.executemany(self._sql(statement), rows)
        return cursor

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def start_transaction(self):
        self.connection.start_transaction(isolation_level="READ COMMITTED")

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


class MySQLDatabase:
    def __init__(self):
        self.config = {
            "host": os.getenv("BSS_DB_HOST", "127.0.0.1"),
            "port": int(os.getenv("BSS_DB_PORT", "3306")),
            "user": os.getenv("BSS_DB_USER", "root"),
            "password": os.getenv("BSS_DB_PASSWORD", ""),
            "database": os.getenv("BSS_DB_NAME", "bss_db"),
            "connection_timeout": int(os.getenv("BSS_DB_TIMEOUT", "5")),
            "autocommit": False,
        }
        ssl_ca = os.getenv("BSS_DB_SSL_CA")
        if ssl_ca:
            self.config.update(
                ssl_ca=ssl_ca,
                ssl_verify_cert=True,
                ssl_verify_identity=True,
            )

    def connect(self):
        try:
            connection = mysql.connector.connect(**self.config)
        except mysql.connector.Error as exc:
            raise RuntimeError(
                "Could not connect to MySQL. Create the bss_db database, start MySQL, "
                "set BSS_DB_* environment variables, and install requirements.txt. "
                f"Details: {exc}"
            ) from exc
        return MySQLSession(connection)
