"""Tenant-scoped @mention parsing and notification helpers."""

import html
import re
from typing import List

from sqlalchemy.orm import Session

from ..models import Notification, User
from .email import _send

MENTION_PATTERN = re.compile(r"@([\w.+-]+@[\w.-]+\.\w+|[\w.-]+)")


def extract_mentions(content: str) -> List[str]:
    if not content:
        return []
    return list(dict.fromkeys(MENTION_PATTERN.findall(content)))


def resolve_mentioned_users(
    db: Session,
    mentions: List[str],
    company_id: int | None = None,
) -> List[User]:
    """Resolve mention strings to active users within the same tenant company."""
    users: List[User] = []
    seen: set[int] = set()
    for mention in mentions:
        mention = mention.strip()
        q = db.query(User).filter(User.is_active == True)
        if company_id is not None:
            q = q.filter(User.company_id == company_id)
        if "@" in mention:
            user = q.filter(User.email.ilike(mention)).first()
        else:
            user = q.filter(User.full_name.ilike(f"%{mention}%")).first()
        if user and user.id not in seen:
            users.append(user)
            seen.add(user.id)
    return users


def notify_mentions(
    db: Session,
    *,
    content: str,
    author: User,
    entity_type: str,
    entity_id: int,
    link: str,
    company_id: int | None = None,
) -> None:
    mentions = extract_mentions(content)
    if not mentions:
        return
    scope_company = company_id if company_id is not None else author.company_id
    for user in resolve_mentioned_users(db, mentions, company_id=scope_company):
        if user.id == author.id:
            continue
        db.add(
            Notification(
                user_id=user.id,
                type="mention",
                title=f"{author.full_name} mentioned you",
                message=content[:200],
                link=link,
            )
        )
        _send(
            user.email,
            "You were mentioned in a discussion — Impact Grid",
            f"<p><strong>{html.escape(author.full_name)}</strong> mentioned you:</p>"
            f"<blockquote>{html.escape(content[:500])}</blockquote>"
            f"<p><a href='{html.escape(link)}'>View discussion</a></p>",
        )
    db.commit()
