# AETHRION CONNECT OAuth configuration

## Providers in the current OAuth foundation

The PKCE manager supports official OAuth 2.0 authorization-code flows for:
- Gmail
- Google Calendar
- Google Drive
- Microsoft Outlook (Microsoft Graph)

It does not yet provide IMAP/SMTP protocol adapters or execute provider API operations. OAuth account connection and tool execution are separate stages.

## Environment variables

Configure these as deployment secrets/variables:

### Google Cloud OAuth client

- `AETHRION_GOOGLE_CLIENT_ID`
- `AETHRION_GOOGLE_CLIENT_SECRET`
- `AETHRION_GOOGLE_GMAIL_REDIRECT_URI`
- `AETHRION_GOOGLE_CALENDAR_REDIRECT_URI`
- `AETHRION_GOOGLE_DRIVE_REDIRECT_URI`

Register all three exact redirect URIs in the Google OAuth client. Each connector has a distinct callback path and environment variable. The app requests only the selected connector's scopes:
- Gmail: `gmail.readonly`, `gmail.compose`, `gmail.send`
- Calendar: `calendar.events`
- Drive: `drive.file`

Google may require OAuth consent-screen configuration and verification before public users can grant sensitive scopes.

### Microsoft Entra application

- `AETHRION_MICROSOFT_CLIENT_ID`
- `AETHRION_MICROSOFT_CLIENT_SECRET`
- `AETHRION_MICROSOFT_OUTLOOK_REDIRECT_URI`

Register the exact Outlook callback URI and delegated Microsoft Graph permissions:
- `offline_access`
- `User.Read`
- `Mail.ReadWrite`
- `Mail.Send`

The current Microsoft configuration is for Outlook mail. It does not yet connect Microsoft Calendar or OneDrive.

## Security behavior

- Authorization Code + PKCE S256 is used.
- State is random, hashed at rest, one-time, expires after 10 minutes and is bound to the authenticated user, provider and exact redirect URI.
- The PKCE verifier is encrypted with AES-256-GCM in the CONNECT SQLite store.
- OAuth client secrets and tokens never enter model prompts or audit records.
- Token payload type, lifetime, refresh token and granted scopes are validated.
- Provider tokens are stored encrypted; API responses expose only connection metadata.
- Disconnect removes local credentials and grants. Google token revocation is attempted; Microsoft app consent must also be removed in the user's Microsoft account settings.

## Important limitations

This foundation does not yet expose OAuth start/callback routes, a UI, Gmail/Graph API adapters, mailbox polling, event subscriptions, Drive operations or IMAP/SMTP. Do not describe a provider as usable until its OAuth flow, adapter, permission mapping and end-to-end tests are all connected.
