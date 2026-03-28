# Step 5 — Storage Bucket Setup (Supabase Dashboard)

Supabase does not allow creating storage buckets or setting storage policies
via the SQL Editor (the `storage.*` tables are owned by Supabase's internal
service role). Do this manually in the Dashboard — it takes about 2 minutes.

---

## Create 3 Buckets

Go to **Storage** (left sidebar) → **New bucket** for each one below.

### Bucket 1: `chat-attachments`
| Setting | Value |
|---------|-------|
| Name | `chat-attachments` |
| Public bucket | **OFF** (private) |
| File size limit | `52428800` (50 MB) |
| Allowed MIME types | `image/jpeg, image/png, image/gif, image/webp, image/svg+xml, video/mp4, video/webm, video/quicktime, application/pdf, application/msword, application/vnd.openxmlformats-officedocument.wordprocessingml.document, application/vnd.ms-excel, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, text/plain, text/csv` |

### Bucket 2: `recipe-documents`
| Setting | Value |
|---------|-------|
| Name | `recipe-documents` |
| Public bucket | **OFF** (private) |
| File size limit | `104857600` (100 MB) |
| Allowed MIME types | `application/pdf, application/msword, application/vnd.openxmlformats-officedocument.wordprocessingml.document, application/vnd.ms-excel, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, text/plain, text/csv` |

### Bucket 3: `avatars`
| Setting | Value |
|---------|-------|
| Name | `avatars` |
| Public bucket | **OFF** (private) |
| File size limit | `5242880` (5 MB) |
| Allowed MIME types | `image/jpeg, image/png, image/webp` |

---

## Storage Policies (set per bucket via Dashboard)

After creating each bucket, click into it → **Policies** tab → **New policy**.

> **Note:** All file access in production goes through the FastAPI backend using
> the `service_role` key — so the backend can always read/write regardless of
> these policies. These policies are a safety net for any direct client access.

### For all 3 buckets — add this policy:

**Policy name:** `backend_full_access`
**Allowed operation:** ALL (SELECT, INSERT, UPDATE, DELETE)
**Target roles:** `service_role`
**Policy definition (USING):** `true`

This lets the FastAPI backend (which uses `SUPABASE_SERVICE_ROLE_KEY`) upload,
read, and delete files freely. No direct user access without a signed URL.

---

## Path Convention (enforced by FastAPI — never expose raw paths to frontend)

All paths MUST start with `{org_id}/` — this is what makes org isolation work.

```
chat-attachments/{org_id}/{conversation_hex_id}/{file_hex_id}_{original_name}
recipe-documents/{org_id}/{dataset_id}/{item_id}_{original_name}
avatars/{org_id}/{user_hex_id}/avatar.{ext}
```

The FastAPI backend constructs these paths when uploading and generates
short-lived signed URLs (default: 1 hour TTL) before returning file URLs
to the frontend. The frontend never sees raw bucket paths.

---

## Signed URL Pattern (FastAPI)

```python
from supabase import create_client

supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# Upload
supabase.storage.from_("chat-attachments").upload(
    path=f"{org_id}/{conversation_hex_id}/{file_hex_id}_{original_name}",
    file=file_bytes,
    file_options={"content-type": content_type}
)

# Generate signed URL (1 hour)
result = supabase.storage.from_("chat-attachments").create_signed_url(
    path=f"{org_id}/{conversation_hex_id}/{file_hex_id}_{original_name}",
    expires_in=3600
)
signed_url = result["signedURL"]
```

Cache the `signed_url` in `public.storage_files.signed_url` and refresh it
when `signed_url_expires < now()`.
