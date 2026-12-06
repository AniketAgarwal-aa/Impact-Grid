"""Email utilities — Resend API with safe local development outbox (never leaks secrets)."""

import html
import logging
import os

import requests

from ..core.config import get_settings

logger = logging.getLogger(__name__)
APP_NAME = "Impact Grid"

# In-memory local dev capture list (non-secret summary only, for test inspection)
_local_dev_outbox: list[dict] = []


def get_local_dev_outbox() -> list[dict]:
    return list(_local_dev_outbox)


def clear_local_dev_outbox() -> None:
    _local_dev_outbox.clear()


def _send(to_email: str, subject: str, html_body: str, redact_log_token: bool = False) -> bool:
    settings = get_settings()
    api_key = os.getenv("RESEND_API_KEY") or settings.RESEND_API_KEY
    from_email = os.getenv("FROM_EMAIL") or settings.FROM_EMAIL

    if not api_key:
        _local_dev_outbox.append({"to": to_email, "subject": subject, "html": html_body})
        if len(_local_dev_outbox) > 100:
            _local_dev_outbox.pop(0)
        if not settings.is_production:
            logger.info("[DEV EMAIL OUTBOX] To=%s Subject=%s", to_email, subject)
            if not redact_log_token:
                logger.debug("[DEV EMAIL BODY] %s", html_body)
        else:
            logger.warning("RESEND_API_KEY not configured in production; email to %s skipped.", to_email)
        return False

    url = "https://api.resend.com/emails"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "from": from_email,
        "to": to_email,
        "subject": subject,
        "html": html_body,
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        if response.status_code in (200, 201):
            logger.info("Email sent '%s' to %s", subject, to_email)
            return True
        logger.warning("Email send failed (%s): %s", response.status_code, response.text[:200])
        return False
    except Exception as exc:
        logger.warning("Email delivery error: %s", exc)
        return False


def send_verification_email(email: str, token: str) -> bool:
    app_url = get_settings().APP_URL.rstrip("/")
    url = f"{app_url}/verify-email?token={html.escape(token)}"
    return _send(
        email,
        f"Verify Your {APP_NAME} Account",
        f"<h2>Verify Your Email</h2>"
        f"<p><strong>Your verification code:</strong> <span style='font-size: 24px; font-weight: bold;'>{html.escape(token)}</span></p>"
        f"<p>Or verify via link: <a href='{url}'>Verify email</a></p>"
        f"<p>Expires in 15 minutes.</p>",
        redact_log_token=True,
    )


def send_password_reset_email(email: str, token: str) -> bool:
    return _send(
        email,
        f"Reset Your {APP_NAME} Password",
        f"<h2>Password Reset</h2>"
        f"<p><strong>Your reset code:</strong> {html.escape(token)}</p>"
        f"<p>Enter this code on the reset password page. Expires in 10 minutes.</p>",
        redact_log_token=True,
    )


def send_welcome_email(email: str, name: str) -> bool:
    app_url = get_settings().APP_URL.rstrip("/")
    return _send(
        email,
        f"Welcome to {APP_NAME}!",
        f"<h2>Welcome, {html.escape(name)}!</h2><p>Your account is verified. <a href='{app_url}/login'>Login now</a>.</p>",
    )


def send_approval_email(email: str, change_id: int, description: str, risk_level: str) -> bool:
    app_url = get_settings().APP_URL.rstrip("/")
    color = "red" if risk_level in ("high", "critical") else "orange"
    return _send(
        email,
        f"Action Required: Change Request #{change_id}",
        f"<h2>Approval Required</h2><p>{html.escape(description)}</p>"
        f"<p>Risk: <strong style='color:{color}'>{html.escape(risk_level.upper())}</strong></p>"
        f"<p><a href='{app_url}/pm/approvals'>Review Now</a></p>",
    )


def send_decision_email(
    email: str, change_id: int, description: str, decision: str, comment: str = ""
) -> bool:
    app_url = get_settings().APP_URL.rstrip("/")
    safe_comment = html.escape(comment) if comment else ""
    return _send(
        email,
        f"Change Request #{change_id} — {decision.upper()}",
        f"<h2>Change Request {html.escape(decision.upper())}</h2><p>{html.escape(description)}</p>"
        f"{'<p>Comment: ' + safe_comment + '</p>' if safe_comment else ''}"
        f"<p><a href='{app_url}/results/{change_id}'>View Details</a></p>",
    )
