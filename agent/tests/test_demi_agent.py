"""
Tests for the Demi agent loop (Teams send with confirmation).

Claude and Microsoft Graph are faked: no network calls, nothing is sent.
Run with pytest, or directly:  python agent/tests/test_demi_agent.py
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from anthropic.types.beta import BetaMessage  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from eaip.agents.demi import agent as demi_agent  # noqa: E402
from eaip.agents.demi import tools as demi_tools  # noqa: E402
from eaip.db.database import Base  # noqa: E402
from eaip.db.models import AuditLog, DemiSession, User  # noqa: E402
from eaip.services.m365 import M365NotConnected  # noqa: E402

USER = SimpleNamespace(user_id="user-1", department="IT", email="me@contoso.com")


# ─── fakes ───────────────────────────────────────────────────────────────────

def _msg(content, stop_reason):
    return BetaMessage.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
    })


def text(t):
    return {"type": "text", "text": t}


def tool_use(id_, name, input_):
    return {"type": "tool_use", "id": id_, "name": name, "input": input_}


class FakeMessages:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    async def create(self, **kwargs):
        # snapshot messages: the session list is reassigned, not mutated
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.script.pop(0)


class FakeAnthropic:
    def __init__(self, script):
        self.beta = SimpleNamespace(messages=FakeMessages(script))


class FakeGraph:
    sent: list = []

    def __init__(self, token):
        pass

    async def search_users(self, query, top=6):
        return [{"id": "u-ravi", "displayName": "Ravi Kumar", "mail": "ravi@contoso.com",
                 "jobTitle": "Analyst", "department": "Finance"}]

    async def get_user(self, user_id):
        assert user_id == "u-ravi"
        return {"id": "u-ravi", "displayName": "Ravi Kumar", "mail": "ravi@contoso.com",
                "jobTitle": "Analyst", "department": "Finance"}

    async def get_or_create_one_on_one_chat(self, me, other):
        return f"chat:{me}:{other}"

    async def send_chat_message(self, chat_id, body):
        FakeGraph.sent.append((chat_id, body))
        return {"id": "m1"}


def setup(script, connected=True):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(User(id="user-1", email="me@contoso.com", hashed_password="x", name="Me", department="IT",
                role_title="User", role_level=1, access_level="L1"))
    sess = DemiSession(user_id="user-1", messages=[], display=[])
    db.add(sess)
    db.commit()

    fake = FakeAnthropic(script)
    demi_agent._client = fake
    FakeGraph.sent = []
    demi_tools.GraphClient = FakeGraph

    async def fake_token(_db, _uid):
        if not connected:
            raise M365NotConnected("Microsoft 365 is not connected for this user.")
        return "tok", SimpleNamespace(ms_user_id="u-me")

    demi_tools.get_access_token = fake_token
    return db, sess, fake.beta.messages


def check_history(messages):
    """Roles alternate and every tool_use is answered in the next user message."""
    assert messages[0]["role"] == "user"
    for prev, cur in zip(messages, messages[1:]):
        assert prev["role"] != cur["role"], "roles must alternate"
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        ids = {b["id"] for b in m["content"] if b["type"] == "tool_use"}
        if ids and i + 1 < len(messages):
            answered = {b["tool_use_id"] for b in messages[i + 1]["content"] if b.get("type") == "tool_result"}
            assert ids == answered, f"unanswered tool_use: {ids - answered}"


# ─── scenarios ───────────────────────────────────────────────────────────────

SEND_SCRIPT = [
    _msg([tool_use("t1", "find_person", {"query": "Ravi"})], "tool_use"),
    _msg([text("I'll send this to Ravi Kumar."),
          tool_use("t2", "send_teams_message", {"recipient_user_id": "u-ravi", "message": "The report is ready"})],
         "tool_use"),
]


def test_send_waits_for_confirmation_then_sends():
    db, sess, msgs = setup([*SEND_SCRIPT, _msg([text("Sent to Ravi.")], "end_turn")])

    asyncio.run(demi_agent.send_user_message(db, USER, sess, "Tell Ravi the report is ready"))
    assert FakeGraph.sent == [], "nothing may be sent before the user clicks Send"
    assert sess.pending_action["action"]["recipient"]["name"] == "Ravi Kumar"
    assert sess.display[-1]["role"] == "action" and sess.display[-1]["status"] == "pending"
    # find_person result went back to Claude
    second_call_last = msgs.calls[1]["messages"][-1]["content"][0]
    assert second_call_last["type"] == "tool_result" and "u-ravi" in second_call_last["content"]
    # request shape
    call = msgs.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert all(t["strict"] for t in call["tools"])

    asyncio.run(demi_agent.answer_pending_action(db, USER, sess, approve=True))
    assert FakeGraph.sent == [("chat:u-me:u-ravi", "The report is ready")]
    assert sess.pending_action is None
    statuses = [d.get("status") for d in sess.display if d["role"] == "action"]
    assert statuses == ["sent"]
    assert sess.display[-1] == {**sess.display[-1], "role": "assistant", "text": "Sent to Ravi."}
    assert db.query(AuditLog).filter_by(action="demi_teams_chat_sent").count() == 1
    check_history(sess.messages)


def test_cancel_sends_nothing():
    db, sess, msgs = setup([*SEND_SCRIPT, _msg([text("OK, not sent.")], "end_turn")])
    asyncio.run(demi_agent.send_user_message(db, USER, sess, "Tell Ravi the report is ready"))
    asyncio.run(demi_agent.answer_pending_action(db, USER, sess, approve=False))
    assert FakeGraph.sent == []
    last_user = sess.messages[-2]["content"][-1]
    assert last_user["type"] == "tool_result" and "Cancel" in last_user["content"]
    assert db.query(AuditLog).filter_by(action="demi_teams_chat_cancelled").count() == 1
    check_history(sess.messages)


def test_new_message_while_pending_cancels_the_send():
    db, sess, msgs = setup([*SEND_SCRIPT, _msg([text("Sure, what should it say instead?")], "end_turn")])
    asyncio.run(demi_agent.send_user_message(db, USER, sess, "Tell Ravi the report is ready"))
    asyncio.run(demi_agent.send_user_message(db, USER, sess, "Actually make it more formal"))
    assert FakeGraph.sent == []
    assert sess.pending_action is None
    user_msg = sess.messages[-2]["content"]
    assert user_msg[0]["type"] == "tool_result" and user_msg[-1] == {"type": "text", "text": "Actually make it more formal"}
    assert [d.get("status") for d in sess.display if d["role"] == "action"] == ["cancelled"]
    check_history(sess.messages)


def test_not_connected_is_reported_to_claude():
    db, sess, msgs = setup([
        _msg([tool_use("t1", "find_person", {"query": "Ravi"})], "tool_use"),
        _msg([text("Please connect Microsoft 365 first.")], "end_turn"),
    ], connected=False)
    asyncio.run(demi_agent.send_user_message(db, USER, sess, "Message Ravi hi"))
    result = msgs.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "Connect Microsoft 365" in result["content"]
    assert sess.pending_action is None
    check_history(sess.messages)


def test_refusal_is_handled():
    db, sess, msgs = setup([_msg([], "refusal")])
    asyncio.run(demi_agent.send_user_message(db, USER, sess, "something"))
    assert "can't help" in sess.display[-1]["text"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
