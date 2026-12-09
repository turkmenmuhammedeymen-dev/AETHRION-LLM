# AETHRION CONNECT identity setup

## Required secrets

Set these in the deployment secret manager, not in source control:

- `AETHRION_CONNECT_MASTER_KEY`: URL-safe base64 encoding of exactly 32 random bytes. Generate locally:
  `python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`
- `AETHRION_CONNECT_ADMIN_TOKEN`: a separate high-entropy random value used only to provision/revoke user tokens.
- `AETHRION_CONNECT_DATABASE`: optional persistent SQLite path. Default: `data/connect/connect.sqlite3`.

The master key encrypts provider credentials. The admin token authorizes user-token provisioning. Never reuse the same value for both.

## Provisioning a user token

An administrator calls:

```http
POST /connect/admin/users/{user_id}/tokens
X-AETHRION-CONNECT-ADMIN: <admin-secret>
Content-Type: application/json

{"label":"browser"}
```

The response contains a random `aethrion_connect_...` bearer token exactly once. Store it securely. The database stores only its SHA-256 hash; it cannot be retrieved later.

## User authentication

CONNECT endpoints use a per-user bearer token:

```http
Authorization: Bearer aethrion_connect_...
```

This token resolves to a `ConnectorPrincipal` and is separate from the shared `AETHRION_API_TOKEN` used by model endpoints. Never derive a user ID from the shared model API token.

Users can inspect their token metadata, revoke their own tokens, and grant/revoke exact connector operation/resource permissions. A user cannot inspect or revoke another user's tokens or grants.

## Current scope

The current API implements identity, token metadata and permission grant management. OAuth start/callback, provider adapters, mailbox operations, Calendar/Drive operations and the CONNECT management UI are still pending. The provider list is intentionally empty until a reviewed adapter is registered. Do not treat a connected identity token as a connected Gmail/Outlook account.
