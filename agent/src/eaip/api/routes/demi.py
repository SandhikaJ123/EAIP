"""
Demi agent API.

  GET    /api/v1/demi/sessions                    -> the user's recent sessions
  POST   /api/v1/demi/sessions                    -> start a session
  GET    /api/v1/demi/sessions/{id}               -> transcript + pending action
  POST   /api/v1/demi/sessions/{id}/messages      -> {text}; runs Demi
  POST   /api/v1/demi/sessions/{id}/confirm       -> {approve}; Send or Cancel
  DELETE /api/v1/demi/sessions/{id}
"""

from typing import Annotated

import anthropic
import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...agents.demi import answer_pending_action, send_user_message, session_view
from ...db.database import get_db
from ...db.models import DemiSession
from .auth import UserContext, get_current_user

logger = structlog.get_logger()
router = APIRouter(prefix="/demi", tags=["Demi Agent"])


class MessageIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)


class ConfirmIn(BaseModel):
    approve: bool


def _own_session(db: Session, user: UserContext, session_id: str) -> DemiSession:
    sess = db.get(DemiSession, session_id)
    if not sess or sess.user_id != user.user_id:
        raise HTTPException(status_code=404, detail="Session not found")
    return sess


async def _run(coro):
    try:
        return await coro
    except anthropic.RateLimitError:
        raise HTTPException(status_code=429, detail="Demi is busy right now. Please try again in a moment.")
    except anthropic.APIConnectionError:
        raise HTTPException(status_code=502, detail="Could not reach the AI service. Please try again.")
    except anthropic.APIStatusError as e:
        logger.error("demi_llm_error", status=e.status_code, request_id=getattr(e, "request_id", None),
                     message=str(e.message)[:300])
        raise HTTPException(status_code=502, detail="The AI service returned an error. Please try again.")


@router.get("/sessions")
async def list_sessions(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.execute(
        select(DemiSession)
        .where(DemiSession.user_id == user.user_id)
        .order_by(DemiSession.updated_at.desc())
        .limit(30)
    ).scalars().all()
    return [{"id": s.id, "title": s.title or "New chat",
             "updated_at": s.updated_at.isoformat() if s.updated_at else None} for s in rows]


@router.post("/sessions")
async def create_session(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    sess = DemiSession(user_id=user.user_id, messages=[], display=[])
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return session_view(sess)


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return session_view(_own_session(db, user, session_id))


@router.post("/sessions/{session_id}/messages")
async def post_message(
    session_id: str,
    body: MessageIn,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    sess = _own_session(db, user, session_id)
    await _run(send_user_message(db, user, sess, body.text))
    return session_view(sess)


@router.post("/sessions/{session_id}/confirm")
async def confirm_action(
    session_id: str,
    body: ConfirmIn,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    sess = _own_session(db, user, session_id)
    if not sess.pending_action:
        raise HTTPException(status_code=409, detail="Nothing is waiting for confirmation.")
    await _run(answer_pending_action(db, user, sess, body.approve))
    return session_view(sess)


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    sess = _own_session(db, user, session_id)
    db.delete(sess)
    db.commit()
    return {"deleted": True}
