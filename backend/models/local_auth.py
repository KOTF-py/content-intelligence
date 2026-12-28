"""Private installations have one workspace with a single initial owner."""

from sqlalchemy import Column, DateTime, ForeignKey, String

from models.domain import Base


class LocalAccount(Base):
    __tablename__ = "local_accounts"
    id = Column(String(48), primary_key=True)
    email = Column(String(254), unique=True, nullable=False)
    org_id = Column(String(64), nullable=False)
    workspace = Column(String(120), nullable=False)
    role = Column(String(24), nullable=False)
    generation = Column(String(110))
    password_hash = Column(String(512))
    invitation = Column(String(64))
    invite_until = Column(DateTime)


class LocalSession(Base):
    __tablename__ = "local_sessions"
    digest = Column(String(64), primary_key=True)
    account_id = Column(
        String(48),
        ForeignKey("local_accounts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    expires = Column(DateTime, nullable=False, index=True)
