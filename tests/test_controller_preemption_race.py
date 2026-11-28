"""E17 finding: a preemption during path installation must not be undone by the controller.

The controller's database sync installs queues and rules for an admitted intent,
which takes time.  If the intent API preempts (or withdraws) that intent while
the install is running, the controller used to save its stale in-memory record
with state ACTIVE, resurrecting the victim.  Live E17 runs showed 26 Mbit/s of
guarantees on a 20 Mbit/s link as a result.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.common import db as dbm
from src.common.models import IntentState
from src.enforcement import controller
from tests.test_enforcement import _controller_for_db_sync, make_intent, make_plan


def _setup(tmp_path, monkeypatch):
    db_path = tmp_path / "state.db"
    real_connect = dbm.connect
    conn = real_connect(db_path)
    dbm.init_db(conn)
    intent = make_intent()
    intent.state = IntentState.ADMITTED
    plan = make_plan(("s1", "s2", "s3", "s7"))
    dbm.save_intent(conn, intent)
    dbm.save_path(conn, plan)
    conn.close()

    instance = _controller_for_db_sync(plan.switches)
    warnings = []
    instance.logger = SimpleNamespace(
        info=lambda *a: None,
        error=lambda *a: None,
        exception=lambda *a: None,
        warning=lambda *a: warnings.append(a),
    )
    removed = []
    monkeypatch.setattr(controller.dbm, "connect", lambda: real_connect(db_path))
    monkeypatch.setattr(instance, "remove_intent", lambda intent_id: removed.append(intent_id) or 8)
    return db_path, real_connect, intent, instance, removed, warnings


def _state(real_connect, db_path, intent_id):
    check = real_connect(db_path)
    try:
        return dbm.load_intent(check, intent_id).state
    finally:
        check.close()


@pytest.mark.parametrize("concurrent_state", [IntentState.PREEMPTED, IntentState.WITHDRAWN])
def test_intent_changed_during_install_is_not_resurrected(tmp_path, monkeypatch, concurrent_state):
    db_path, real_connect, intent, instance, removed, warnings = _setup(tmp_path, monkeypatch)

    def install_while_api_changes_state(found_plan, found_intent):
        # The API process changes the intent's state mid-install.
        api = real_connect(db_path)
        victim = dbm.load_intent(api, found_intent.id)
        victim.state = concurrent_state
        dbm.save_intent(api, victim)
        api.close()
        return 8  # every expected rule was installed

    monkeypatch.setattr(instance, "install_plan", install_while_api_changes_state)

    instance._sync_intents_from_db()

    assert _state(real_connect, db_path, intent.id) is concurrent_state
    assert removed == [intent.id]  # rules installed during the race are rolled back
    assert intent.id not in instance._installed_plans
    assert warnings


def test_unchanged_intent_is_still_activated(tmp_path, monkeypatch):
    db_path, real_connect, intent, instance, removed, _ = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(instance, "install_plan", lambda found_plan, found_intent: 8)

    instance._sync_intents_from_db()

    assert _state(real_connect, db_path, intent.id) is IntentState.ACTIVE
    assert removed == []
    assert intent.id in instance._installed_plans
