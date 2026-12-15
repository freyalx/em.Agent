from datetime import datetime

from app.db.base import Base
from app.modules.plans.models import UTCDateTime
from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column


class User(Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(unique=True)
    nickname: Mapped[str]
    password_hash: Mapped[str]


class LoginSession(Base):
    __tablename__ = "sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    digest: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
