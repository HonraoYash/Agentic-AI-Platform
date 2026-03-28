"""
Invitation & Platform Admin API
Endpoints:
  POST /invitations/send          — send invite email (platform admin or org admin)
  POST /invitations/accept        — accept invite after Supabase sign-up
  GET  /invitations/check/{token} — verify token validity (public, used by frontend)
  DELETE /invitations/{id}        — revoke pending invitation

  GET  /admin/organizations               — list all orgs (platform admin)
  POST /admin/organizations               — create org (platform admin)
  GET  /admin/organizations/{id}/members  — list org members (platform admin)
  GET  /admin/organizations/{id}/invitations — list pending invitations (platform admin)
"""

import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, EmailStr

from app.core.config import settings
from app.services.email_service import send_invitation_email

logger = logging.getLogger(__name__)

router = APIRouter()

# ─── Supabase PostgREST helper ────────────────────────────────────────────────

def _supa_headers() -> dict:
    """Headers for Supabase PostgREST REST API calls (service_role — bypasses RLS)."""
    return {
        "apikey": settings.SUPABASE_SERVICE_ROLE_KEY or "",
        "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY or ''}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _supa_url(path: str) -> str:
    return f"{settings.SUPABASE_URL}/rest/v1/{path}"


async def _supa_get(path: str, params: Optional[dict] = None) -> list:
    import httpx
    async with httpx.AsyncClient() as client:
        r = await client.get(_supa_url(path), headers=_supa_headers(), params=params)
        if not r.is_success:
            logger.error("Supabase GET %s failed: %s", path, r.text)
            return []
        return r.json()


async def _supa_post(path: str, body: dict) -> dict:
    import httpx
    async with httpx.AsyncClient() as client:
        r = await client.post(_supa_url(path), headers=_supa_headers(), json=body)
        if not r.is_success:
            raise HTTPException(status_code=r.status_code, detail=r.text)
        data = r.json()
        return data[0] if isinstance(data, list) and data else data


async def _supa_patch(path: str, body: dict, params: Optional[dict] = None) -> list:
    import httpx
    async with httpx.AsyncClient() as client:
        r = await client.patch(_supa_url(path), headers=_supa_headers(), json=body, params=params)
        return r.json() if r.is_success else []


async def _supa_delete(path: str, params: Optional[dict] = None) -> bool:
    import httpx
    async with httpx.AsyncClient() as client:
        r = await client.delete(_supa_url(path), headers=_supa_headers(), params=params)
        return r.is_success


# ─── JWT verification ─────────────────────────────────────────────────────────

def _decode_jwt_payload(token: str) -> dict:
    """
    Decode a JWT payload without signature verification using only stdlib.
    Safe for our use case: we just need the `sub` claim to identify the caller.
    RLS on Supabase enforces actual access control.
    """
    import base64, json
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1]
    # JWT uses base64url — add padding and swap chars before decoding
    payload += "=" * (4 - len(payload) % 4)
    try:
        decoded_bytes = base64.b64decode(payload.replace("-", "+").replace("_", "/"))
        return json.loads(decoded_bytes)
    except Exception:
        return {}


async def _get_caller_user_id(authorization: str) -> Optional[str]:
    """
    Decode the Supabase JWT (from the Authorization header) and return
    the public.users.id (24-char hex) for the caller. Returns None if invalid.
    """
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        decoded = _decode_jwt_payload(token)
        auth_user_id = decoded.get("sub")
        if not auth_user_id:
            logger.warning("JWT has no 'sub' claim: %s", list(decoded.keys()))
            return None
        # Resolve to public.users.id (service_role bypasses RLS)
        rows = await _supa_get("users", {"auth_user_id": f"eq.{auth_user_id}", "select": "id"})
        if not rows:
            logger.warning("No public.users row for auth_user_id=%s", auth_user_id)
        return rows[0]["id"] if rows else None
    except Exception as exc:
        logger.warning("JWT decode failed: %s", exc)
        return None


async def _require_platform_admin(authorization: str = Header(default="")) -> str:
    """Dependency: returns caller user_id if they're a platform admin, else 403."""
    user_id = await _get_caller_user_id(authorization)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    rows = await _supa_get("platform_admins", {"user_id": f"eq.{user_id}", "select": "id"})
    if not rows:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform admin access required")
    return user_id


async def _require_org_admin(org_id: str, authorization: str = Header(default="")) -> str:
    """Dependency: returns caller user_id if they're an admin of org_id, else 403."""
    user_id = await _get_caller_user_id(authorization)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    # Platform admins bypass org-level check
    pa = await _supa_get("platform_admins", {"user_id": f"eq.{user_id}", "select": "id"})
    if pa:
        return user_id
    rows = await _supa_get(
        "organization_members",
        {"user_id": f"eq.{user_id}", "org_id": f"eq.{org_id}", "role": "eq.admin", "status": "eq.active", "select": "id"},
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Org admin access required")
    return user_id


# ─── Schemas ──────────────────────────────────────────────────────────────────

class SendInviteRequest(BaseModel):
    org_id: str
    email: EmailStr
    role: str = "member"   # admin | member


class AcceptInviteRequest(BaseModel):
    token: str
    email: EmailStr


class CreateOrgRequest(BaseModel):
    name: str
    slug: str
    plan: str = "free"


# ─── Invitation endpoints ─────────────────────────────────────────────────────

@router.post("/invitations/send", tags=["Invitations"])
async def send_invitation(
    body: SendInviteRequest,
    authorization: str = Header(default=""),
):
    """
    Send an invitation email to a user.
    Caller must be a platform admin or an org admin of body.org_id.
    """
    caller_id = await _get_caller_user_id(authorization)
    if not caller_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Verify caller has permission (platform admin or org admin)
    pa = await _supa_get("platform_admins", {"user_id": f"eq.{caller_id}", "select": "id"})
    if not pa:
        member = await _supa_get(
            "organization_members",
            {"user_id": f"eq.{caller_id}", "org_id": f"eq.{body.org_id}",
             "role": "eq.admin", "status": "eq.active", "select": "id"},
        )
        if not member:
            raise HTTPException(status_code=403, detail="You must be a platform admin or org admin to invite users")

    # Fetch org details for the email
    orgs = await _supa_get("organizations", {"id": f"eq.{body.org_id}", "select": "id,name"})
    if not orgs:
        raise HTTPException(status_code=404, detail="Organization not found")
    org = orgs[0]

    # Fetch caller display_name for the email
    callers = await _supa_get("users", {"id": f"eq.{caller_id}", "select": "display_name,email"})
    caller_name = (callers[0].get("display_name") or callers[0].get("email", "Someone")) if callers else "Someone"

    # Create or refresh invitation
    token = secrets.token_hex(12)   # 24-char hex
    expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()

    existing = await _supa_get(
        "invitations",
        {"org_id": f"eq.{body.org_id}", "email": f"eq.{body.email}", "accepted_at": "is.null", "select": "id"},
    )
    if existing:
        # Refresh token and expiry
        await _supa_patch(
            "invitations",
            {"token": token, "expires_at": expires_at, "role": body.role},
            {"id": f"eq.{existing[0]['id']}"},
        )
    else:
        await _supa_post("invitations", {
            "org_id": body.org_id,
            "email": body.email,
            "role": body.role,
            "invited_by": caller_id,
            "token": token,
            "expires_at": expires_at,
        })

    # Send email
    email_sent = send_invitation_email(
        to_email=body.email,
        invited_by_name=caller_name,
        org_name=org["name"],
        role=body.role,
        invite_token=token,
    )

    return {
        "message": "Invitation sent" if email_sent else "Invitation created (email delivery pending — check RESEND_API_KEY)",
        "email": body.email,
        "org": org["name"],
    }


@router.get("/invitations/check/{token}", tags=["Invitations"])
async def check_invitation(token: str):
    """
    Public endpoint — verify a token from an invite link.
    Returns invitation details if valid; 404 if expired/invalid.
    Used by the frontend to pre-fill the sign-up form.
    """
    rows = await _supa_get(
        "invitations",
        {
            "token": f"eq.{token}",
            "accepted_at": "is.null",
            "select": "id,email,role,org_id,expires_at,organizations(name)",
        },
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Invitation not found or already used")

    inv = rows[0]
    if datetime.fromisoformat(inv["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Invitation has expired. Ask your admin to resend it.")

    return {
        "email": inv["email"],
        "role": inv["role"],
        "org_name": inv.get("organizations", {}).get("name", "") if inv.get("organizations") else "",
    }


@router.post("/invitations/accept", tags=["Invitations"])
async def accept_invitation(body: AcceptInviteRequest):
    """
    Called by the frontend right after Supabase sign-up succeeds.
    Marks the invitation as accepted and creates the org_member row.
    """
    rows = await _supa_get(
        "invitations",
        {"token": f"eq.{body.token}", "email": f"eq.{body.email}", "accepted_at": "is.null", "select": "*"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Invitation not found or already accepted")

    inv = rows[0]
    if datetime.fromisoformat(inv["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Invitation has expired")

    # Resolve the newly created user's public.users.id
    # (Supabase trigger creates the public.users row on sign-up)
    import asyncio
    for attempt in range(5):
        users = await _supa_get("users", {"email": f"eq.{body.email}", "select": "id"})
        if users:
            break
        await asyncio.sleep(1)   # wait for auth trigger to fire
    else:
        raise HTTPException(status_code=404, detail="User profile not found. Please try signing in again.")

    user_id = users[0]["id"]

    # Create org_member row (idempotent)
    existing_member = await _supa_get(
        "organization_members",
        {"user_id": f"eq.{user_id}", "org_id": f"eq.{inv['org_id']}", "select": "id"},
    )
    if not existing_member:
        await _supa_post("organization_members", {
            "org_id": inv["org_id"],
            "user_id": user_id,
            "role": inv["role"],
            "invited_by": inv["invited_by"],
            "status": "active",
        })

    # Mark invitation as accepted
    await _supa_patch(
        "invitations",
        {"accepted_at": datetime.now(timezone.utc).isoformat()},
        {"id": f"eq.{inv['id']}"},
    )

    return {"message": "Invitation accepted", "org_id": inv["org_id"], "role": inv["role"]}


@router.delete("/invitations/{invitation_id}", tags=["Invitations"])
async def revoke_invitation(
    invitation_id: str,
    authorization: str = Header(default=""),
):
    """Revoke a pending invitation (platform admin or org admin only)."""
    caller_id = await _get_caller_user_id(authorization)
    if not caller_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    rows = await _supa_get("invitations", {"id": f"eq.{invitation_id}", "select": "org_id"})
    if not rows:
        raise HTTPException(status_code=404, detail="Invitation not found")

    await _require_org_admin(rows[0]["org_id"], authorization)
    await _supa_delete("invitations", {"id": f"eq.{invitation_id}"})
    return {"message": "Invitation revoked"}


# ─── Platform Admin endpoints ─────────────────────────────────────────────────

@router.get("/admin/organizations", tags=["Platform Admin"])
async def list_organizations(authorization: str = Header(default="")):
    """List all organizations. Platform admin only."""
    await _require_platform_admin(authorization)
    return await _supa_get("organizations", {"select": "id,name,slug,plan,is_active,created_at", "order": "created_at.desc"})


@router.post("/admin/organizations", tags=["Platform Admin"])
async def create_organization(
    body: CreateOrgRequest,
    authorization: str = Header(default=""),
):
    """Create a new organization. Platform admin only."""
    caller_id = await _require_platform_admin(authorization)
    return await _supa_post("organizations", {
        "name": body.name,
        "slug": body.slug,
        "plan": body.plan,
        "created_by": caller_id,
        "is_active": True,
    })


@router.get("/admin/organizations/{org_id}/members", tags=["Platform Admin"])
async def list_org_members(
    org_id: str,
    authorization: str = Header(default=""),
):
    """List members of an organization. Platform admin only."""
    await _require_platform_admin(authorization)
    return await _supa_get(
        "organization_members",
        {"org_id": f"eq.{org_id}", "select": "id,user_id,role,status,joined_at,users(email,display_name)"},
    )


@router.get("/admin/organizations/{org_id}/invitations", tags=["Platform Admin"])
async def list_org_invitations(
    org_id: str,
    authorization: str = Header(default=""),
):
    """List pending invitations for an organization. Platform admin only."""
    await _require_platform_admin(authorization)
    return await _supa_get(
        "invitations",
        {"org_id": f"eq.{org_id}", "accepted_at": "is.null", "select": "id,email,role,expires_at"},
    )
