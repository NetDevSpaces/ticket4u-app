"""Database migrations: python -m app.migrate

EN: Safe to run twice, and safe if two copies start at once (advisory lock).
FR: Peut être lancé deux fois, et même deux copies en parallèle (verrou consultatif).
"""
from __future__ import annotations

import logging
import sys

import psycopg

from app import config, logs

SCHEMA_VERSION = 2

STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS schema_version (version INT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS events (
        id          SERIAL PRIMARY KEY,
        slug        TEXT UNIQUE NOT NULL,
        artist      TEXT NOT NULL,
        city        TEXT NOT NULL,
        venue       TEXT NOT NULL,
        starts_at   TIMESTAMPTZ NOT NULL,
        price_cents INT NOT NULL CHECK (price_cents >= 0),
        capacity    INT NOT NULL CHECK (capacity > 0),
        sold        INT NOT NULL DEFAULT 0 CHECK (sold >= 0 AND sold <= capacity))""",
    """CREATE TABLE IF NOT EXISTS orders (
        id         UUID PRIMARY KEY,
        event_id   INT NOT NULL REFERENCES events(id),
        quantity   INT NOT NULL CHECK (quantity BETWEEN 1 AND 10),
        email      TEXT NOT NULL,
        status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
        reason     TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS tickets (
        code     TEXT PRIMARY KEY,
        order_id UUID NOT NULL REFERENCES orders(id))""",
    """CREATE INDEX IF NOT EXISTS tickets_order_idx ON tickets(order_id)""",
]

# EN: Fictional artists and venues. FR: Artistes et salles fictifs.
EVENTS = [
    ("kin-2027-03", "Les Étoiles du Fleuve", "Kinshasa", "Arène du Fleuve", "2027-03-20T20:00:00+01:00", 2500, 500),
    ("goma-2027-04", "Kivu Sound System", "Goma", "Esplanade du Lac", "2027-04-10T19:00:00+02:00", 1500, 300),
    ("tor-2027-05", "Northern Lights Orchestra", "Toronto", "Harbour Hall", "2027-05-08T19:30:00-04:00", 6500, 400),
    ("mtl-2027-06", "Les Voix du Plateau", "Montréal", "Salle Saint-Laurent", "2027-06-24T20:00:00-04:00", 5500, 350),
    ("kin-2027-07", "Rumba Nova", "Kinshasa", "Salle Mosaïque", "2027-07-02T20:30:00+01:00", 3000, 200),
]


def run(dsn: str) -> None:
    log = logging.getLogger("migrate")
    with psycopg.connect(dsn) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(4242)")
        for sql in STATEMENTS:
            conn.execute(sql)
        conn.cursor().executemany(
            """INSERT INTO events (slug, artist, city, venue, starts_at, price_cents, capacity)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (slug) DO NOTHING""",
            EVENTS,
        )
        conn.execute("DELETE FROM schema_version")
        conn.execute("INSERT INTO schema_version (version) VALUES (%s)", (SCHEMA_VERSION,))
    log.info("migrations applied", extra={"schema_version": SCHEMA_VERSION})


def main() -> int:
    settings = config.load()
    logs.setup(settings.log_level)
    try:
        run(settings.dsn)
    except psycopg.Error as exc:
        logging.getLogger("migrate").error("migration failed", extra={"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
