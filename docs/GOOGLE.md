# Google Workspace integration

Bark can read Gmail, manage Calendar, search Drive, and work with Docs and Sheets. Email send goes through the Telegram approval flow.

## What you need

1. A [Google Cloud project](https://console.cloud.google.com/) with these APIs enabled:
   - Gmail API
   - Google Calendar API
   - Google Drive API
   - Google Docs API
   - Google Sheets API

2. An **OAuth 2.0 Client ID** of type **Desktop app** (Credentials → Create credentials → OAuth client ID).

3. If the app is in **Testing** mode, add your Google account under OAuth consent screen → Test users.

## Option A — Browser OAuth (recommended)

1. Download the client JSON from Google Cloud Console and save it locally, e.g. `google-client-secrets.json` (gitignored).

2. Run the auth helper:

   ```bash
   uv run bark-cli google-auth --client-secrets google-client-secrets.json
   ```

   This opens a browser, completes OAuth, and writes `google-credentials.json`.

3. Point Bark at the token file in `.env`:

   ```bash
   GOOGLE_CREDENTIALS_PATH=google-credentials.json
   ```

4. Verify:

   ```bash
   uv run bark-cli google-status
   ```

On a Pi or VPS, run `google-auth` on your laptop, then copy `google-credentials.json` to the server and mount it read-only (see README).

## Option B — Env vars (BarkPack migration)

If you already have a refresh token from BarkPack:

```bash
GOOGLE_CLIENT_ID=your_client_id
GOOGLE_CLIENT_SECRET=your_client_secret
GOOGLE_REFRESH_TOKEN=your_refresh_token
```

Optional: materialize a credentials file:

```bash
uv run bark-cli google-auth --from-env -o google-credentials.json
```

## Docker / Pi

Add a volume mount under `bark.volumes` in `docker-compose.yml`:

```yaml
- ./google-credentials.json:/app/secrets/google-credentials.json:ro
```

And in `.env`:

```bash
GOOGLE_CREDENTIALS_PATH=/app/secrets/google-credentials.json
```

## Available tools

### Gmail

| Tool | Description | Approval |
|------|-------------|----------|
| `read_gmail_messages` | Search/list recent mail (includes message IDs) | No |
| `read_gmail_message` | Read full message body | No |
| `draft_gmail` | Create a draft | No |
| `draft_gmail_reply` | Create a reply draft | No |
| `send_gmail` | Send email | **Yes** |
| `send_gmail_reply` | Send a reply in-thread | **Yes** |
| `modify_gmail_labels` | Archive, star, mark read/unread, etc. | No |
| `trash_gmail_message` | Move message to trash | **Yes** |

### Calendar

| Tool | Description | Approval |
|------|-------------|----------|
| `list_calendar_events` | List events in a time range (includes event IDs) | No |
| `get_calendar_event` | Event details | No |
| `create_calendar_event` | Create an event | No |
| `update_calendar_event` | Update summary, times, location, etc. | No |
| `delete_calendar_event` | Delete an event | **Yes** |
| `find_calendar_freebusy` | Free/busy query | No |

### Drive

| Tool | Description | Approval |
|------|-------------|----------|
| `search_drive_files` | Drive search (includes file IDs) | No |
| `read_drive_file` | Export/read file as text | No |
| `create_drive_folder` | New folder | No |
| `upload_drive_file` | Upload a text file | No |
| `rename_drive_file` | Rename file or folder | No |
| `move_drive_file` | Move to another folder | No |
| `share_drive_file` | Share with an email address | **Yes** |
| `delete_drive_file` | Permanently delete | **Yes** |

### Docs

| Tool | Description | Approval |
|------|-------------|----------|
| `read_google_doc` | Read as plain text | No |
| `create_google_doc` | Create empty doc | No |
| `create_google_doc_with_content` | Create with initial text | No |
| `append_google_doc` | Append to end | No |
| `insert_text_into_google_doc` | Insert at index | No |
| `replace_text_in_google_doc` | Find and replace all | No |
| `delete_text_in_google_doc` | Delete index range | No |
| `rename_google_doc` | Rename title | No |

### Sheets

| Tool | Description | Approval |
|------|-------------|----------|
| `read_google_sheet` | Read a range | No |
| `get_google_sheet_info` | Metadata and tab names | No |
| `create_google_sheet` | New spreadsheet | No |
| `update_google_sheet` | Overwrite a range | No |
| `append_google_sheet_rows` | Append rows | No |
| `clear_google_sheet_range` | Clear values in range | No |

**Re-authorize after scope changes:** if Drive write tools fail with insufficient permissions, run `bark-cli google-auth` again so the full Drive scope is granted.

Set `DIGEST_CRON` (e.g. `0 7 * * *`) for a daily morning digest that summarizes calendar and email themes.

## Troubleshooting

- **"Google credentials are not configured"** — run `bark-cli google-status` and fix `.env`.
- **Token expired** — Bark refreshes automatically; if refresh fails, re-run `google-auth`.
- **Access blocked / app not verified** — add yourself as a test user while the OAuth app is in Testing mode.
- **Insufficient scopes** — re-authorize with `bark-cli google-auth` so all Workspace scopes are granted.
