"""Local activity metadata and explicit profile values."""

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .authorization import Rejected, _Permit, require_permit
from .local_paths import require_local_path

PAGE_SIZE = 10


@dataclass(frozen=True)
class FactSnapshot:
    path: Path
    identity: tuple[int, int]
    present: bool
    value: str | None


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
    def __init__(self, path: Path, retention_days: int, summary_months: int = 24):
        self.path = path
        self.retention_days = retention_days
        self.summary_months = summary_months

    @contextmanager
    def _connection(self):
        try:
            require_local_path(self.path.absolute())
        except Rejected as exc:
            raise OSError(str(exc)) from None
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

    def _summary_cutoff(self, today: date) -> date:
        month_index = today.year * 12 + today.month - self.summary_months
        year, month = divmod(month_index, 12)
        return date(year, month + 1, 1)

    def _roll_up_and_prune(self, db: sqlite3.Connection, today: date) -> None:
        """Fold each new raw event once, then publish coarser buckets before pruning."""
        db.execute("""
            CREATE TABLE IF NOT EXISTS activity_summary (
                tier TEXT NOT NULL, start TEXT NOT NULL,
                capability TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL,
                n INTEGER NOT NULL,
                PRIMARY KEY (tier, start, capability, action, outcome)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS activity_rollup_state (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                last_event_id INTEGER NOT NULL
            )
        """)
        state = db.execute(
            "SELECT last_event_id FROM activity_rollup_state WHERE singleton = 1"
        ).fetchone()
        last_event_id = state[0] if state else 0
        pending = db.execute(
            "SELECT MIN(day), MAX(id) FROM activity WHERE id > ?", (last_event_id,)
        ).fetchone()
        if pending[1] is not None:
            db.execute(
                """
                INSERT INTO activity_summary
                SELECT 'day', day, capability, action, outcome, COUNT(*)
                FROM activity WHERE id > ? GROUP BY day, capability, action, outcome
                ON CONFLICT(tier, start, capability, action, outcome)
                DO UPDATE SET n = activity_summary.n + excluded.n
            """,
                (last_event_id,),
            )
            # Split a calendar week at month boundaries. A weekly report reads
            # both slices, and each monthly report includes only its own slices.
            affected_month = pending[0][:7] + "-01"
            db.execute(
                "DELETE FROM activity_summary WHERE tier IN ('week','month') AND start >= ?",
                (affected_month,),
            )
            db.execute(
                """
                INSERT INTO activity_summary
                SELECT 'week', MAX(date(start, '-6 days', 'weekday 1'), date(start, 'start of month')),
                       capability, action, outcome, SUM(n)
                FROM activity_summary WHERE tier = 'day' AND start >= ?
                GROUP BY 2, capability, action, outcome
            """,
                (affected_month,),
            )
            db.execute(
                """
                INSERT INTO activity_summary
                SELECT 'month', date(start, 'start of month'), capability, action, outcome, SUM(n)
                FROM activity_summary WHERE tier = 'week' AND start >= ?
                GROUP BY 2, capability, action, outcome
            """,
                (affected_month,),
            )
            db.execute(
                """
                INSERT INTO activity_rollup_state VALUES (1, ?)
                ON CONFLICT(singleton) DO UPDATE SET last_event_id = excluded.last_event_id
            """,
                (pending[1],),
            )
        db.execute(
            "DELETE FROM activity WHERE day < ?",
            ((today - timedelta(days=self.retention_days - 1)).isoformat(),),
        )
        db.execute(
            "DELETE FROM activity_summary WHERE start < ?",
            (self._summary_cutoff(today).isoformat(),),
        )

    def record(self, capability: str, action: str, outcome: str) -> None:
        now = datetime.now().astimezone()
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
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

            self._roll_up_and_prune(db, now.date())

    def summary(self, period: str, page: int, *, anchor: date | None = None) -> str:
        today = date.today()
        first, end = period_bounds(period, anchor or today)
        tier = "day" if period == "today" else period.split()[-1]
        bounds = (max(first, self._summary_cutoff(today)).isoformat(), end.isoformat())
        command = period
        if anchor is not None:
            label = anchor.isoformat()[:7] if tier == "month" else anchor.isoformat()
            command = f"{tier} {label}"
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_up_and_prune(db, today)
            breakdown = db.execute(
                """
                SELECT capability, action, outcome, SUM(n) AS n FROM activity_summary
                WHERE tier = ? AND start >= ? AND start < ?
                GROUP BY capability, action, outcome ORDER BY capability, action, outcome
            """,
                (tier, *bounds),
            ).fetchall()
            retained_count = db.execute(
                "SELECT COUNT(*) FROM activity WHERE day >= ? AND day < ?", bounds
            ).fetchone()[0]
            events = db.execute(
                """
                SELECT * FROM activity WHERE day >= ? AND day < ? ORDER BY day DESC, id DESC
                LIMIT ? OFFSET ?
            """,
                (*bounds, PAGE_SIZE, (page - 1) * PAGE_SIZE),
            ).fetchall()
        if not breakdown:
            return f"No activity recorded for {command}."
        totals: dict[str, int] = {}
        for row in breakdown:
            totals[row["outcome"]] = totals.get(row["outcome"], 0) + row["n"]
        total = sum(totals.values())
        counts = ", ".join(f"{n} {outcome}" for outcome, n in sorted(totals.items()))
        noun = "operation" if total == 1 else "operations"
        lines = [
            f"Activity {first} to {end - timedelta(days=1)}",
            f"{total} {noun} ({counts}).",
        ]
        lines.extend(
            f"- {row['capability']} / {row['action']} · {row['n']} {row['outcome']}"
            for row in breakdown
        )
        lines.extend(
            f"#{row['id']} · {row['day']} · {row['capability']} / {row['action']} · {row['outcome']}"
            for row in events
        )
        if retained_count < total:
            lines.append(
                f"{total - retained_count} older operations are available only in the summary."
            )
        if not events and retained_count:
            lines.append("No events on this page.")
        elif page * PAGE_SIZE < retained_count:
            lines.append(f"More events with /activity {command} {page + 1}")
        return "\n".join(lines)

    def event(self, event_id: int) -> str | None:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_up_and_prune(db, date.today())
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
            return self._fact(db, key)

    @staticmethod
    def _fact(db: sqlite3.Connection, key: str) -> tuple[bool, str | None]:
        row = db.execute("SELECT value FROM profile WHERE key = ?", (key,)).fetchone()
        return (False, None) if row is None else (True, row["value"])

    def _profile_location(self) -> tuple[Path, tuple[int, int]]:
        path = self.path.resolve(strict=True)
        info = path.stat()
        return path, (info.st_dev, info.st_ino)

    def fact_snapshot(self, key: str) -> FactSnapshot:
        with self._connection() as db:
            return FactSnapshot(*self._profile_location(), *self._fact(db, key))

    def set_fact(
        self, key: str, value: str | None, expected: FactSnapshot | None = None, *,
        permit: _Permit | None = None,
    ) -> str:
        permit = require_permit(permit, self.set_fact, key, value, expected)
        if expected is None or self._profile_location() != (expected.path, expected.identity):
            raise Rejected("The profile storage changed. Request a fresh preview.")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if FactSnapshot(*self._profile_location(), *self._fact(db, key)) != expected:
                raise Rejected("The saved profile value changed. Request a fresh preview.")
            permit.checkpoint()
            db.execute(
                """
                INSERT INTO profile(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
                (key, value),
            )
        if value is None:
            return "Removed profile value. Conversation transcripts are stored separately."
        return "Saved profile value."
