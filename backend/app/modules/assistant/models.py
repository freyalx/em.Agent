from app.db.base import Base
from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    next_seq: Mapped[int] = mapped_column(default=1)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq"),
        UniqueConstraint("conversation_id", "client_id", "role"),
    )
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    seq: Mapped[int]
    client_id: Mapped[str]
    role: Mapped[str]
    text: Mapped[str]
    status: Mapped[str]
    context: Mapped[dict]
    citations: Mapped[list] = mapped_column(default=list)


class Action(Base):
    __tablename__ = "assistant_actions"
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id"), index=True)
    kind: Mapped[str]
    target_id: Mapped[str]
    base_revision: Mapped[int | None]
    old_value: Mapped[object] = mapped_column(JSON)
    proposed: Mapped[object] = mapped_column(JSON)
    edited: Mapped[object | None] = mapped_column(JSON)
    reason: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    receipt: Mapped[dict | None] = mapped_column(JSON)
