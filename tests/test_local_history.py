from datetime import date, timedelta
from unittest.mock import Mock

from nova.automation import PendingAction
from nova.chat import ChatSession
from nova.contracts import AgentResponse
from nova.journal import Journal, period_bounds
from nova.models import ModelManager
from nova.orchestrator import Orchestrator
from nova.settings import Settings


def runtime(tmp_path, **options):
    models = ModelManager(Settings(**options))
    models.chat = Mock()
    models.chat.generate.return_value = "Normal chat"
    app = Orchestrator(ChatSession(models))
    app.history_store.journal = Journal(
        tmp_path / "nova.sqlite3", models.settings.activity_retention_days
    )
    return app


def result(text, status="success"):
    return AgentResponse[str](status=status, result=text, needs_followup=False)


def test_opt_out_leaves_no_database(tmp_path):
    app = runtime(tmp_path)
    assert app.respond("/activity today").status == "error"
    assert app.respond("/profile show").status == "error"
    app.respond("/battery")
    app.respond("What is my name?")
    assert not app.history_store.journal.path.exists()


def test_activity_records_execution_and_outcomes_without_payload(tmp_path):
    app = runtime(tmp_path, activity_enabled=True, allow_web=True, allow_cloud=True)
    app.automation = Mock(routines={})
    app.automation.request.return_value = (
        result("Preview for private document"),
        PendingAction("move", "Private path"),
    )
    app.automation.execute.return_value = result("Private filename", "error")
    app._research = Mock(return_value=result("Private body", "partial"))

    app.respond("Private conversation")
    app.respond('/move "private path" to "archive"')
    assert app.respond("/cancel").status == "success"
    assert app.respond("/activity today").result == "No activity recorded for today."
    app.respond('/move "private path" to "archive"')
    app.respond("/confirm")
    app.respond("/web private query")
    listing = app.respond("What did you do this week?").result
    assert "2 operations" in listing
    assert "automation / move · error" in app.respond("/activity event #1").result
    assert "web / research · partial" in app.respond("/activity event 2").result
    assert "private" not in app.history_store.journal.path.read_bytes().lower().decode(
        "utf-8", errors="ignore"
    )
    assert app.respond("/activity event 3").status == "error"


def test_activity_expires_old_events_and_keeps_source_ids(tmp_path):
    app = runtime(tmp_path, activity_enabled=True, activity_retention_days=7)
    journal = app.history_store.journal
    with journal._connection() as db:
        for age in [7, 6]:
            day = (date.today() - timedelta(days=age)).isoformat()
            db.execute(
                "INSERT INTO activity(occurred_at,day,capability,action,outcome) VALUES (?, ?, ?, ?, ?)",
                (day, day, "automation", "open", "success"),
            )
    for _ in range(12):
        journal.record("automation", "volume", "success")
    assert journal.event(1) is None and "open" in journal.event(2)
    listing = app.respond("/activity today").result
    assert "12 operations" in listing and "/activity today 2" in listing
    assert "#3 ·" in app.respond("/activity today 2").result


def test_summaries_use_calendar_boundaries():
    today = date(2026, 1, 1)
    assert period_bounds("today", today) == (today, date(2026, 1, 2))
    assert period_bounds("week", today) == (date(2025, 12, 29), date(2026, 1, 5))
    assert period_bounds("last week", today) == (date(2025, 12, 22), date(2025, 12, 29))
    assert period_bounds("last month", today) == (date(2025, 12, 1), today)


def test_profile_persists_edits_and_removal_across_sessions(tmp_path):
    app = runtime(tmp_path, profile_enabled=True)
    assert app.respond("/profile set favourite tea = jasmine").status == "success"
    assert app.respond("/profile set editor = VS Code").status == "success"
    restarted = runtime(tmp_path, profile_enabled=True)
    assert restarted.respond("What is my favorite tea?").result == "Your favorite tea is jasmine."
    assert restarted.respond("/profile get editor").result == "VS Code"
    assert restarted.respond("/profile set favorite tea = mint").status == "success"
    assert "favorite tea: mint" in restarted.respond("/profile show").result
    assert restarted.respond("/profile forget fav tea").status == "success"
    assert "favorite tea" not in restarted.respond("/profile show").result
    assert "No saved profile" in restarted.respond("What is my favorite tea?").result
    assert restarted.respond("What is my name?").result == "Normal chat"
    assert app.respond("/profile get favorite tea").result == "No saved profile value."


def test_storage_failure_does_not_fail_a_windows_action(tmp_path, caplog):
    app = runtime(tmp_path, activity_enabled=True)
    app.automation = Mock(routines={})
    app.automation.request.return_value = result("Volume is 30%."), None
    app.history_store.journal.path.mkdir()
    assert app.respond("/volume 30").result == "Volume is 30%."
    assert "Could not save" in caplog.text
    assert app.respond("/activity").status == "error"
