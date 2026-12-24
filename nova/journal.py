"""Local activity metadata and explicit profile values."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PAGE_SIZE = 10


def period_bounds(period: str, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today + timedelta(days=1)
    if period in {"week", "last week"}:
        monday = today - timedelta(days=today.weekday())
        if period == "last week":
            monday -= timedelta(days=7)
        return monday, monday + timedelta(days=7)
    if period in {"month", "last month"}:
        first = today.replace(day=1)
        if period == "last month":
            return (first - timedelta(days=1)).replace(day=1), first
        return first, (first + timedelta(days=32)).replace(day=1)
    raise ValueError("Unknown activity period.")


class Journal:
    def __init__(self, path: Path, retention_days: int):
        self.path = path
        self.retention_days = retention_days

    @contextmanager
    def _connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            with db:
                db.execute("PRAGMA secure_delete = ON")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS activity (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        occurred_at TEXT NOT NULL, day TEXT NOT NULL,
                        capability TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL
                    )
                """)
                db.execute("CREATE INDEX IF NOT EXISTS activity_day ON activity(day, id)")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS profile (
                        key TEXT PRIMARY KEY, value TEXT
                    )
                """)
                yield db

    def _prune(self, db: sqlite3.Connection, today: date) -> None:
        cutoff = today - timedelta(days=self.retention_days - 1)
        db.execute("DELETE FROM activity WHERE day < ?", (cutoff.isoformat(),))

    def record(self, capability: str, action: str, outcome: str) -> None:
        now = datetime.now().astimezone()
        with self._connection() as db:
            self._prune(db, now.date())
            db.execute(
                "INSERT INTO activity (occurred_at, day, capability, action, outcome) VALUES (?, ?, ?, ?, ?)",
                (
                    now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                    now.date().isoformat(),
                    capability,
                    action,
                    outcome,
                ),
            )

    def summary(self, period: str, page: int) -> str:
        today = date.today()
        first, end = period_bounds(period, today)
        bounds = (first.isoformat(), end.isoformat())
        with self._connection() as db:
            self._prune(db, today)
            totals = db.execute(
                """
                SELECT outcome, COUNT(*) AS n FROM activity WHERE day >= ? AND day < ?
                GROUP BY outcome ORDER BY outcome
            """,
                bounds,
            ).fetchall()
            breakdown = db.execute(
                """
                SELECT capability, action, outcome, COUNT(*) AS n FROM activity
                WHERE day >= ? AND day < ? GROUP BY capability, action, outcome
                ORDER BY capability, action, outcome
            """,
                bounds,
            ).fetchall()
            events = db.execute(
                """
                SELECT * FROM activity WHERE day >= ? AND day < ? ORDER BY day DESC, id DESC
                LIMIT ? OFFSET ?
            """,
                (*bounds, PAGE_SIZE, (page - 1) * PAGE_SIZE),
            ).fetchall()
        if not totals:
            return f"No activity recorded for {period}."
        total = sum(row["n"] for row in totals)
        counts = ", ".join(f"{row['n']} {row['outcome']}" for row in totals)
        lines = [
            f"Activity {first} to {end - timedelta(days=1)}",
            f"{total} operations ({counts}).",
        ]
        lines.extend(
            f"- {row['capability']} / {row['action']} · {row['n']} {row['outcome']}"
            for row in breakdown
        )
        lines.extend(
            f"#{row['id']} · {row['day']} · {row['capability']} / {row['action']} · {row['outcome']}"
            for row in events
        )
        if not events:
            lines.append("No events on this page.")
        elif page * PAGE_SIZE < total:
            lines.append(f"More events with /activity {period} {page + 1}")
        return "\n".join(lines)

    def event(self, event_id: int) -> str | None:
        with self._connection() as db:
            self._prune(db, date.today())
            row = db.execute("SELECT * FROM activity WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            return None
        return (
            f"Activity #{row['id']} · {row['occurred_at']}\n"
            f"{row['capability']} / {row['action']} · {row['outcome']}"
        )

    def profile(self) -> dict[str, str]:
        with self._connection() as db:
            return {
                row["key"]: row["value"]
                for row in db.execute(
                    "SELECT key, value FROM profile WHERE value IS NOT NULL ORDER BY key"
                )
            }

    def fact(self, key: str) -> tuple[bool, str | None]:
        with self._connection() as db:
            row = db.execute("SELECT value FROM profile WHERE key = ?", (key,)).fetchone()
        return (False, None) if row is None else (True, row["value"])

    def set_fact(self, key: str, value: str | None) -> None:
        with self._connection() as db:
            db.execute(
                """
                INSERT INTO profile(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
                (key, value),
            )
