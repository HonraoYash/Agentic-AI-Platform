"""
Email service — powered by Resend (https://resend.com).
Free tier: 3,000 emails/month, 100/day.
Python SDK: pip install resend

To use:
  1. Sign up at https://resend.com
  2. Create an API key
  3. Add RESEND_API_KEY to backend/.env
  4. Verify your sending domain in the Resend dashboard
     (or use onboarding@resend.dev for testing)
"""

import logging
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


def _get_resend():
    """Lazy-import resend so missing the package doesn't crash the whole app."""
    try:
        import resend  # type: ignore
        return resend
    except ImportError:
        logger.error("resend package not installed. Run: pip install resend==2.5.0")
        return None


def _from_address() -> str:
    """Return the verified sending address from settings, with a safe fallback."""
    return getattr(settings, "RESEND_FROM_EMAIL", "noreply@resend.dev")


def send_invitation_email(
    *,
    to_email: str,
    invited_by_name: str,
    org_name: str,
    role: str,
    invite_token: str,
) -> bool:
    """
    Send an org invitation email via Resend.
    Returns True on success, False on failure (never raises).
    """
    resend = _get_resend()
    if not resend:
        return False

    api_key = getattr(settings, "RESEND_API_KEY", None)
    if not api_key:
        logger.warning("RESEND_API_KEY not set. Invitation email not sent to %s", to_email)
        return False

    resend.api_key = api_key

    frontend_url = getattr(settings, "FRONTEND_URL", "http://localhost:5173")
    accept_url = (
        f"{frontend_url}/auth"
        f"?token={invite_token}"
        f"&email={to_email}"
        f"&org={org_name}"
    )

    role_label = "Admin" if role == "admin" else "Member"

    html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>You're invited to {org_name}</title>
</head>
<body style="margin:0;padding:0;background:#0a0a0f;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#0a0a0f;padding:40px 20px;">
    <tr>
      <td align="center">
        <table width="560" cellpadding="0" cellspacing="0"
               style="background:#0d0d1a;border:1px solid rgba(255,255,255,0.08);border-radius:16px;overflow:hidden;">

          <!-- Header -->
          <tr>
            <td style="background:linear-gradient(135deg,#111130,#1a0a2e);padding:32px 40px;text-align:center;">
              <div style="display:inline-flex;align-items:center;gap:10px;">
                <div style="width:36px;height:36px;background:#6366f1;border-radius:10px;display:inline-flex;
                            align-items:center;justify-content:center;font-size:18px;">🤖</div>
                <span style="color:#fff;font-size:16px;font-weight:600;">Agentic AI Platform</span>
              </div>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:40px 40px 32px;">
              <h1 style="color:#fff;font-size:22px;font-weight:700;margin:0 0 8px;">
                You've been invited
              </h1>
              <p style="color:rgba(255,255,255,0.5);font-size:14px;margin:0 0 28px;line-height:1.6;">
                <strong style="color:rgba(255,255,255,0.8);">{invited_by_name}</strong>
                invited you to join
                <strong style="color:rgba(255,255,255,0.8);">{org_name}</strong>
                as a <strong style="color:#818cf8;">{role_label}</strong>.
              </p>

              <!-- CTA Button -->
              <div style="text-align:center;margin-bottom:32px;">
                <a href="{accept_url}"
                   style="display:inline-block;background:#6366f1;color:#fff;text-decoration:none;
                          font-size:14px;font-weight:600;padding:14px 32px;border-radius:12px;
                          box-shadow:0 4px 24px rgba(99,102,241,0.4);">
                  Accept Invitation →
                </a>
              </div>

              <p style="color:rgba(255,255,255,0.3);font-size:12px;text-align:center;margin:0;">
                This invitation expires in 7 days. If you didn't expect this email, you can safely ignore it.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding:20px 40px;border-top:1px solid rgba(255,255,255,0.06);
                       text-align:center;color:rgba(255,255,255,0.2);font-size:11px;">
              © {__import__('datetime').date.today().year} Agentic AI Platform · If the button doesn't work, copy this link:
              <br />
              <a href="{accept_url}" style="color:#6366f1;word-break:break-all;">{accept_url}</a>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""

    try:
        params = {
            "from": _from_address(),
            "to": [to_email],
            "subject": f"You're invited to join {org_name} on Agentic AI Platform",
            "html": html,
        }
        resend.Emails.send(params)
        logger.info("Invitation email sent to %s for org %s", to_email, org_name)
        return True
    except Exception as exc:
        logger.error("Failed to send invitation email to %s: %s", to_email, exc)
        return False


def send_password_reset_email(*, to_email: str, reset_url: str) -> bool:
    """
    Supabase handles password reset emails natively (via auth.resetPasswordForEmail).
    This function is a manual fallback if you need a custom template.
    """
    resend = _get_resend()
    if not resend:
        return False

    api_key = getattr(settings, "RESEND_API_KEY", None)
    if not api_key:
        return False

    resend.api_key = api_key

    html = f"""
<html><body style="font-family:sans-serif;background:#0a0a0f;color:#fff;padding:40px;">
  <h2>Reset your password</h2>
  <p style="color:rgba(255,255,255,0.6);">Click the button below to reset your Agentic AI Platform password.</p>
  <a href="{reset_url}" style="display:inline-block;background:#6366f1;color:#fff;padding:12px 28px;
     border-radius:10px;text-decoration:none;font-weight:600;margin-top:16px;">Reset Password</a>
  <p style="color:rgba(255,255,255,0.3);font-size:12px;margin-top:24px;">
    This link expires in 1 hour. If you didn't request this, ignore this email.
  </p>
</body></html>
"""

    try:
        resend.Emails.send({
            "from": _from_address(),
            "to": [to_email],
            "subject": "Reset your Agentic AI Platform password",
            "html": html,
        })
        return True
    except Exception as exc:
        logger.error("Failed to send password reset email: %s", exc)
        return False
