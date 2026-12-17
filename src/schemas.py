"""JSON-Schema definitions for all 52 nextcloud-tools.

One dict per tool: ``{"description": ..., "parameters": {"type": "object", ...}}``.
Descriptions teach the model when to call each tool.
"""


def _s(description, properties, required=()):
    return {
        "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(required)},
    }


PATH = {"type": "string", "description": "Server-side path, e.g. '/Documents/report.pdf'."}
CAL = {
    "type": "string",
    "description": "Calendar DAV directory name (NOT the display name). Shared calendars: '<name>_shared_by_<Owner>'.",
}
BOOK = {"type": "string", "description": "Address book DAV directory name."}

# date-only, or date + time with optional seconds/fraction and optional Z/±HH:MM offset
ISO_DT = r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:\d{2})?)?$"

# --- files (WebDAV) ----------------------------------------------------------

NC_FILE_LIST = _s(
    "List entries of a folder: depth 0 = the entry itself, 1 (default) = direct children, recursive=true = the whole subtree.",
    {
        "path": {**PATH, "default": "/"},
        "depth": {"anyOf": [{"type": "integer", "enum": [0, 1]}, {"type": "string", "enum": ["0", "1", "infinity"]}], "default": 1, "description": "0 = the entry itself, 1 = direct children (default). Integer or legacy string form both accepted; 'infinity'/recursive=true = whole subtree."},
        "recursive": {"type": "boolean", "default": False, "description": "true = whole subtree (Depth: infinity) — cap with limit; equivalent to the legacy depth='infinity'."},
        "limit": {"type": "integer", "default": 200, "description": "Max entries returned."},
    },
)
NC_FILE_GET = _s(
    "Download a file. Text comes back as `content`, binary as `content_base64`; cap the size with max_bytes (default 100000, 0 = unlimited).",
    {
        "path": PATH,
        "raw": {"type": "boolean", "default": False, "description": "Force base64 even for text."},
        "max_bytes": {"type": "integer", "default": 100000, "description": "Max bytes returned; 0 = unlimited."},
    },
    ["path"],
)
NC_FILE_PUT = _s(
    "Create or overwrite a file. Use `content` for text or `content_base64` for binary; empty writes need allow_empty=true.",
    {
        "path": PATH,
        "content": {"type": "string", "default": "", "description": "Text content (utf-8)."},
        "content_base64": {"type": "string", "default": "", "description": "Base64-encoded binary content."},
        "content_type": {"type": "string", "default": "", "description": "Optional Content-Type header."},
        "allow_empty": {"type": "boolean", "default": False, "description": "Allow a 0-byte write; without it, empty content/content_base64 is rejected so an existing file is never clobbered to 0 bytes."},
    },
    ["path"],
)
NC_FILE_MKDIR = _s(
    "Create a folder.",
    {"path": PATH},
    ["path"],
)
NC_FILE_MOVE = _s(
    "Move or rename a file or folder to a new full path (`destination`).",
    {
        "source": {**PATH, "description": "Current path."},
        "destination": {**PATH, "description": "New full path."},
        "overwrite": {"type": "boolean", "default": True, "description": "Overwrite an existing destination (default true)."},
    },
    ["source", "destination"],
)

NC_FILE_COPY = _s(
    "Copy a file to a new full path (`destination`). Folders are not copied — use nc_file_move.",
    {
        "source": {**PATH, "description": "Current path."},
        "destination": {**PATH, "description": "New full path."},
        "overwrite": {"type": "boolean", "default": True, "description": "Overwrite an existing destination."},
    },
    ["source", "destination"],
)
NC_FILE_DELETE = _s(
    "Delete a file or folder (moves it to the trashbin).",
    {"path": PATH},
    ["path"],
)

# --- search ------------------------------------------------------------------

NC_SEARCH = _s(
    "Search across apps (files, file contents, Talk, calendar, tasks, contacts, notes) with one term.",
    {
        "term": {"type": "string", "description": "Search term."},
        "providers": {
            "type": "array",
            "items": {"type": "string"},
            "default": [],
            "description": "Provider ids; empty = settings default_search_providers.",
        },
        "limit": {"type": "integer", "default": 0, "description": "Per-provider limit; 0 = settings max_results."},
    },
    ["term"],
)
NC_FILE_SEARCH = _s(
    "Search filenames inside a folder subtree (case-insensitive).",
    {
        "term": {"type": "string", "description": "Filename substring to match (case-insensitive)."},
        "path": {**PATH, "default": "/"},
        "limit": {"type": "integer", "default": 100, "description": "Max entries returned."},
        "recursive": {"type": "boolean", "default": True, "description": "Walk the whole subtree via iterative depth-1 PROPFINDs (default true); false = only the folder itself. Never sends Depth: infinity."},
        "max_folders": {"type": "integer", "default": 200, "description": "Max folders scanned by the recursive walk; clamped to 1-1000."},
    },
    ["term"],
)

# --- shares ------------------------------------------------------------------

NC_SHARE_LIST = _s(
    "List shares, optionally filtered to one path.",
    {"path": {**PATH, "default": ""}},
)
NC_SHARE_CREATE = _s(
    "Share a file or folder with a user/group (share_type 0) or as a public link (share_type 3).",
    {
        "path": PATH,
        "share_with": {"type": "string", "description": "User or group name (shareType 0)."},
        "share_type": {"type": "integer", "default": 0, "description": "0 = user/group, 3 = public link."},
        "permissions": {"type": "integer", "default": 1, "description": "Permission bitmask; 1 = read-only (default), 31 = all — pass explicitly."},
        "note": {"type": "string", "default": "", "description": "Optional note attached to the share."},
    },
    ["path", "share_with"],
)
NC_SHARE_DELETE = _s(
    "Delete a share by id.",
    {"id": {"type": "integer", "description": "Share id (from nc_share_list)."}},
    ["id"],
)

NC_SHARE_EDIT = _s(
    "Change an existing share: permissions, and for public links also password, expiry or note.",
    {
        "id": {"type": "integer", "description": "Share id (from nc_share_list)."},
        "permissions": {"type": "integer", "description": "Permission bitmask; 1 = read-only, 31 = all."},
        "password": {"type": "string", "description": "Link password (public links); '' clears."},
        "expire_date": {"type": "string", "description": "Expiry YYYY-MM-DD (public links); '' clears."},
        "note": {"type": "string", "description": "Share note; '' clears."},
    },
    ["id"],
)

# --- talk --------------------------------------------------------------------

NC_TALK_ROOMS = _s(
    "List Talk rooms (1:1 DMs only when talk_include_dms is enabled).",
    {"limit": {"type": "integer", "default": 50, "description": "Max rooms returned."}},
)
NC_TALK_MESSAGES = _s(
    "Read recent messages of a Talk room; paginate with last_known_message_id.",
    {
        "token": {"type": "string", "description": "Room token."},
        "limit": {"type": "integer", "default": 50, "description": "Max messages returned."},
        "last_known_message_id": {"type": "integer", "default": 0, "description": "Only messages after this id."},
    },
    ["token"],
)
NC_TALK_SEND = _s(
    "Send a message to a Talk room, optionally as a reply.",
    {
        "token": {"type": "string", "description": "Room token (from nc_talk_rooms)."},
        "message": {"type": "string", "description": "Message text to send."},
        "reply_to": {"type": "integer", "default": 0, "description": "Message id to reply to; 0 = top-level."},
    },
    ["token", "message"],
)
NC_TALK_DELETE = _s(
    "Delete a message from a Talk room.",
    {"token": {"type": "string", "description": "Room token."}, "message_id": {"type": "integer", "description": "Message id to delete."}},
    ["token", "message_id"],
)
NC_TALK_REACT = _s(
    "Add or remove an emoji reaction on a Talk message.",
    {
        "token": {"type": "string", "description": "Room token."},
        "message_id": {"type": "integer", "description": "Message id to react on."},
        "emoji": {"type": "string", "description": "Emoji, e.g. '👍'."},
        "react": {"type": "boolean", "default": True, "description": "true = add the reaction, false = remove it."},
    },
    ["token", "message_id", "emoji"],
)

# --- calendar + tasks ----------------------------------------------------------

NC_CAL_LIST = _s(
    "List calendar events in a time range (default: last 30 days to +90 days); recurring events are expanded.",
    {
        "calendar": {**CAL, "default": "personal"},
        "from": {"type": "string", "default": "", "pattern": ISO_DT,
                 "examples": ["2026-11-01T00:00:00+00:00", "2026-11-01"],
                 "description": "ISO 8601 range start (date-only or datetime; Z or ±HH:MM offset optional). Used exactly as given — no timezone conversion."},
        "to": {"type": "string", "default": "", "pattern": ISO_DT,
               "examples": ["2026-11-30T23:59:59Z", "2026-11-30"],
               "description": "ISO 8601 range end (date-only or datetime; Z or ±HH:MM offset optional). Used exactly as given — no timezone conversion."},
        "limit": {"type": "integer", "default": 100, "description": "Max events returned."},
    },
)

NC_CAL_LIST_CALENDARS = _s(
    "List the user's calendars; use a directory `name` as the `calendar` argument of nc_cal_*/nc_task_*.",
    {},
)
NC_CAL_CREATE = _s(
    "Create a calendar event: title, start/end, optional description, location, recurrence (rrule), reminder.",
    {
        "calendar": {**CAL, "default": "personal"},
        "summary": {"type": "string", "description": "Event title."},
        "start": {"type": "string", "pattern": ISO_DT,
                  "examples": ["2026-11-10T14:00:00+02:00", "2026-11-10T14:00:00Z", "2026-11-10"],
                  "description": "ISO 8601 start; a plain YYYY-MM-DD only together with all_day=true. Use the same offset style as end. Used exactly as given — no timezone conversion."},
        "end": {"type": "string", "pattern": ISO_DT,
                "examples": ["2026-11-10T15:00:00+02:00", "2026-11-10T15:00:00Z", "2026-11-11"],
                "description": "ISO 8601 end; a plain YYYY-MM-DD only together with all_day=true. Use the same offset style as start. Used exactly as given — no timezone conversion."},
        "all_day": {"type": "boolean", "default": False, "description": "true = all-day event (start/end as plain YYYY-MM-DD)."},
        "description": {"type": "string", "default": "", "description": "Event description."},
        "location": {"type": "string", "default": "", "description": "Event location."},
        "rrule": {"type": "string", "default": "", "description": "e.g. FREQ=DAILY;INTERVAL=2;COUNT=5 or FREQ=WEEKLY;BYDAY=MO,FR;UNTIL=20261231"},
        "reminder": {"type": "string", "default": "", "description": "Optional ISO 8601 duration for a reminder VALARM TRIGGER relative to start, e.g. '-PT15M' = 15 min before. Empty = no reminder."},
    },
    ["summary", "start", "end"],
)
NC_CAL_EDIT = _s(
    "Edit an existing event by UID; only the fields you pass are changed.",
    {
        "calendar": CAL,
        "uid": {"type": "string", "description": "VEVENT UID."},
        "summary": {"type": "string", "default": "", "description": "New title (empty = unchanged)."},
        "start": {"type": "string", "default": "", "pattern": ISO_DT,
                  "examples": ["2026-11-10T14:00:00+02:00", "2026-11-10"],
                  "description": "ISO 8601 start (empty = unchanged); a plain YYYY-MM-DD only together with all_day=true. Use the same offset style as end. Used exactly as given — no timezone conversion."},
        "end": {"type": "string", "default": "", "pattern": ISO_DT,
                "examples": ["2026-11-10T15:00:00Z", "2026-11-11"],
                "description": "ISO 8601 end (empty = unchanged); a plain YYYY-MM-DD only together with all_day=true. Use the same offset style as start. Used exactly as given — no timezone conversion."},
        "all_day": {"type": "boolean", "default": False, "description": "true = all-day event (start/end as plain YYYY-MM-DD)."},
        "description": {"type": "string", "default": "", "description": "New description (empty = unchanged)."},
        "location": {"type": "string", "default": "", "description": "New location (empty = unchanged)."},
        "rrule": {"type": "string", "default": "", "description": "New recurrence rule; '' removes it; omit to keep."},
        "reminder": {"type": ["string", "integer", "null"], "default": "", "description": "ISO 8601 duration string to set/replace the reminder VALARM (e.g. '-PT15M'); pass 0, null or '' to remove it."},
    },
    ["calendar", "uid"],
)
NC_CAL_DELETE = _s(
    "Delete a calendar event by UID.",
    {"calendar": CAL, "uid": {"type": "string", "description": "VEVENT UID as returned by nc_cal_list."}},
    ["calendar", "uid"],
)
NC_TASK_LIST = _s(
    "List tasks of a calendar (default 'tasks'), including completed ones.",
    {
        "calendar": {**CAL, "default": "tasks"},
        "include_completed": {"type": "boolean", "default": True, "description": "Include COMPLETED tasks (default true)."},
        "limit": {"type": "integer", "default": 200, "description": "Max tasks returned."},
    },
)
NC_TASK_CREATE = _s(
    "Create a task with a title and optional due date, priority, description and status.",
    {
        "calendar": {**CAL, "default": "tasks"},
        "summary": {"type": "string", "description": "Task title."},
        "due": {"type": "string", "default": "", "pattern": ISO_DT,
                "examples": ["2026-11-20T18:00:00+02:00", "2026-11-20"],
                "description": "ISO 8601 datetime, or YYYY-MM-DD (stored as all-day VALUE=DATE); empty = no due date. Used exactly as given — no timezone conversion."},
        "priority": {"type": "integer", "default": 0, "description": "1 = highest ... 9 = lowest; 0 = none."},
        "description": {"type": "string", "default": "", "description": "Task description."},
        "status": {"type": "string", "enum": ["NEEDS-ACTION", "IN-PROCESS", "COMPLETED", "CANCELLED"], "default": "NEEDS-ACTION", "description": "Initial STATUS of the new task; default NEEDS-ACTION (open). COMPLETED also sets COMPLETED timestamp and PERCENT-COMPLETE:100."},
    },
    ["summary"],
)
NC_TASK_COMPLETE = _s(
    "Mark a task as completed.",
    {"calendar": {**CAL, "default": "tasks"}, "uid": {"type": "string", "description": "VTODO UID as returned by nc_task_list."}},
    ["uid"],
)
NC_TASK_REOPEN = _s(
    "Reopen a completed task.",
    {"calendar": {**CAL, "default": "tasks"}, "uid": {"type": "string", "description": "VTODO UID as returned by nc_task_list."}},
    ["uid"],
)

# --- contacts ------------------------------------------------------------------

ADDRESS_OBJ = {
    "type": "object",
    "properties": {
        "pobox": {"type": "string", "description": "Post office box."},
        "extended": {"type": "string", "description": "Extended address (apartment, floor, ...)."},
        "street": {"type": "string", "description": "Street address."},
        "city": {"type": "string", "description": "City / locality."},
        "region": {"type": "string", "description": "State / province / region."},
        "postal": {"type": "string", "description": "Postal code / ZIP."},
        "country": {"type": "string", "description": "Country."},
    },
}
ADDRESS = {
    "type": ["object", "array", "string"],
    "description": "Postal address(es): one address object (keys pobox/extended/street/city/region/postal/country) or a list of such objects.",
    "properties": ADDRESS_OBJ["properties"],
    "items": ADDRESS_OBJ,
}

NC_CONTACT_LIST = _s(
    "List contacts of an address book (default 'contacts'); each entry has uid, fn, emails, phones, org and postal addresses.",
    {"book": {**BOOK, "default": "contacts"}, "limit": {"type": "integer", "default": 500, "description": "Max contacts returned."}},
)

NC_CONTACT_LIST_BOOKS = _s(
    "List the user's address books; use a directory `name` as the `book` argument of nc_contact_*.",
    {},
)
NC_CONTACT_SEARCH = _s(
    "Search contacts by name, email or phone (case-insensitive); results include postal addresses.",
    {"book": {**BOOK, "default": "contacts"}, "term": {"type": "string", "description": "Substring matched against name/email/phone (case-insensitive)."}},
    ["term"],
)
NC_CONTACT_GET = _s(
    "Get one contact by UID, including note and postal addresses.",
    {"book": {**BOOK, "default": "contacts"}, "uid": {"type": "string", "description": "Contact UID (from nc_contact_list)."}},
    ["uid"],
)
NC_CONTACT_CREATE = _s(
    "Create a contact with a full name and optional email, phone, org, note and postal address.",
    {
        "book": {**BOOK, "default": "contacts"},
        "fn": {"type": "string", "description": "Full name (required by vCard)."},
        "email": {"type": "string", "default": "", "description": "Email address."},
        "phone": {"type": "string", "default": "", "description": "Phone number."},
        "org": {"type": "string", "default": "", "description": "Organization."},
        "note": {"type": "string", "default": "", "description": "Free-form note."},
        "address": {**ADDRESS, "description": "Optional postal address (object or list of objects) stored as ADR."},
    },
    ["fn"],
)
NC_CONTACT_EDIT = _s(
    "Edit a contact by UID; only the fields you pass are changed.",
    {
        "book": {**BOOK, "default": "contacts"},
        "uid": {"type": "string", "description": "Contact UID to edit (from nc_contact_list)."},
        "fn": {"type": "string", "default": "", "description": "New full name (empty = unchanged)."},
        "email": {"type": ["string", "array"], "items": {"type": "string"}, "default": "", "description": "Email address or list of addresses; pass '' or [] to clear all. Omit to keep existing."},
        "phone": {"type": ["string", "array"], "items": {"type": "string"}, "default": "", "description": "Phone number or list of numbers; pass '' or [] to clear all. Omit to keep existing."},
        "org": {"type": "string", "default": "", "description": "New organization; '' clears it; omit to keep."},
        "note": {"type": "string", "default": "", "description": "New note; '' clears it; omit to keep."},
        "address": {**ADDRESS, "description": "Postal address object or list of objects; pass '' or [] to clear all addresses. Omit to keep existing."},
    },
    ["uid"],
)

# --- notes ---------------------------------------------------------------------

NC_NOTE_LIST = _s(
    "List notes, optionally filtered by category.",
    {
        "category": {"type": "string", "default": "", "description": "Restrict to this category (empty = all)."},
        "limit": {"type": "integer", "default": 50, "description": "Max notes returned."},
        "with_content": {"type": "boolean", "default": False, "description": "DAV fallback: include a 200-char content preview per note (costs one GET per note)."},
    },
)
NC_NOTE_GET = _s(
    "Get one full note by id (or title).",
    {"id": {"type": "string", "description": "Note id (API) or title (DAV fallback)."}},
    ["id"],
)
NC_NOTE_CREATE = _s(
    "Create a note with a title and optional markdown content and category.",
    {
        "title": {"type": "string", "description": "Note title (also the DAV filename)."},
        "content": {"type": "string", "default": "", "description": "Note body (markdown)."},
        "category": {"type": "string", "default": "", "description": "Category (folder)."},
    },
    ["title"],
)
NC_NOTE_EDIT = _s(
    "Edit a note's content and/or title.",
    {"id": {"type": "string", "description": "Note id (API) or title (DAV fallback)."}, "content": {"type": "string", "default": "", "description": "New content; '' clears the note."}, "title": {"type": "string", "default": "", "description": "New title (renames the note)."}},
    ["id"],
)
NC_NOTE_DELETE = _s(
    "Delete a note.",
    {"id": {"type": "string", "description": "Note id (API) or title (DAV fallback)."}},
    ["id"],
)

# --- misc ----------------------------------------------------------------------

NC_ACTIVITY = _s(
    "Recent activity of the bot account.",
    {
        "limit": {"type": "integer", "default": 50, "description": "Max entries returned."},
        "since": {"type": "integer", "default": 0, "description": "Unix timestamp; only newer entries."},
    },
)
NC_NOTIFICATIONS = _s(
    "Pending notifications of the bot account.",
    {"limit": {"type": "integer", "default": 50, "description": "Max notifications returned."}},
)
NC_TAG_LIST = _s("List all system tags.", {})
NC_TAG_ASSIGN = _s(
    "Assign a system tag to a file or folder.",
    {"path": PATH, "tag": {"type": "string", "description": "Tag name (see nc_tag_list)."}},
    ["path", "tag"],
)
NC_TAG_UNASSIGN = _s(
    "Remove a system tag from a file or folder.",
    {"path": PATH, "tag": {"type": "string", "description": "Tag name (see nc_tag_list)."}},
    ["path", "tag"],
)
NC_TRASH_LIST = _s(
    "List trashbin entries (original location, deletion time, size).",
    {"limit": {"type": "integer", "default": 100, "description": "Max entries returned."}},
)
NC_TRASH_RESTORE = _s(
    "Restore a trashbin entry to its original location.",
    {"trash_path": {"type": "string", "description": "Trash path as returned by nc_trash_list."}},
    ["trash_path"],
)
NC_TRASH_EMPTY = _s(
    "Empty the entire trashbin.",
    {},
)
NC_COMMENT_LIST = _s(
    "List comments on a file (give `file_id` or `path`).",
    {
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; skips the path->oc:fileid PROPFIND."},
        "path": {**PATH, "default": ""},
    },
)
NC_COMMENT_ADD = _s(
    "Add a comment to a file (give `file_id` or `path`).",
    {
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; skips the path->oc:fileid PROPFIND."},
        "path": {**PATH, "default": ""},
        "message": {"type": "string", "description": "Comment text (required, non-empty)."},
    },
    ["message"],
)
NC_COMMENT_DELETE = _s(
    "Delete a comment from a file (give `file_id` or `path`).",
    {
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; skips the path->oc:fileid PROPFIND."},
        "path": {**PATH, "default": ""},
        "comment_id": {"type": "integer", "description": "Comment id, as returned by nc_comment_list."},
    },
    ["comment_id"],
)
NC_OCS = _s(
    "Call any unmapped OCS v2 endpoint under /ocs/v2.php/ directly (method, path, query params, form data).",
    {
        "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE", "PATCH"], "default": "GET", "description": "HTTP method; GET is read-only, DELETE is destructive, POST/PUT/PATCH are gated writes."},
        "path": {"type": "string", "description": "OCS path after /ocs/v2.php/, e.g. 'apps/spreed/api/v4/room'."},
        "params": {"type": "object", "default": {}, "description": "Query parameters (GET/DELETE)."},
        "data": {"type": "object", "default": {}, "description": "Form fields (POST/PUT/PATCH)."},
    },
    ["path"],
)
NC_FILE_UNLOCK = _s(
    "Force-unlock a file locked by the files_lock app (e.g. a stale lock).",
    {
        "path": PATH,
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; resolved from `path` when omitted."},
    },
    ["path"],
)

NC_VERSION = _s(
    "Nextcloud server version via GET /status.php: returns only 'version' (e.g. '35.0.2.2') and 'versionstring' (e.g. '35.0.2').",
    {},
)
NC_CAPABILITIES = _s(
    "Server capabilities (OCS GET cloud/capabilities): `apps` = enabled apps + versions, `capabilities` = full tree.",
    {},
)
NC_USER_INFO = _s(
    "Bot account profile + storage quota (OCS GET cloud/user): id, displayname, email, quota {free,used,total,relative} bytes.",
    {},
)
NC_FILE_VERSIONS = _s(
    "List stored versions of a file (versions DAV). Each version's `version` is its unix-timestamp name.",
    {
        "path": PATH,
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; skips the path->oc:fileid PROPFIND."},
    },
    ["path"],
)
NC_FILE_VERSION_RESTORE = _s(
    "Restore a file version: the live file is overwritten with that version's content (the server keeps the current state as a new version).",
    {
        "path": PATH,
        "file_id": {"type": "string", "default": "", "description": "Numeric file id; skips the path->oc:fileid PROPFIND."},
        "version": {"type": "string", "description": "Version timestamp name (from nc_file_versions)."},
    },
    ["path", "version"],
)

# --- extended API documentation (dashboard "API reference" panel) --------------
#
# Presentation-only metadata, read by dashboard_store.tool_doc() and shipped to
# the dashboard tab. register() never passes these keys to the host — the agent-
# facing schema stays {"description", "parameters"}. Keys per tool:
#   endpoint: "METHOD route" the tool hits on the server
#   returns:  response keys of the {"ok": true, ...} payload
#   example:  one copyable example call
#   errors:   typical {"ok": false} failures
DOCS: dict[str, dict] = {
    # --- files (WebDAV) ---
    "nc_file_list": {
        "endpoint": "PROPFIND /remote.php/dav/files/<user>/",
        "returns": "path, depth, count, entries[] {name, path, type, size, etag, mtime}",
        "example": 'nc_file_list(path="/Documents", depth=1, limit=50)',
        "errors": ["404: path not found", 'invalid depth (use 0, 1 or "infinity")'],
    },
    "nc_file_get": {
        "endpoint": "GET /remote.php/dav/files/<user>/<path>",
        "returns": "path, size, etag, content (text) or content_base64 (binary); truncated + max_bytes when capped",
        "example": 'nc_file_get(path="/Documents/report.pdf", max_bytes=200000)',
        "errors": ["404: path not found", "invalid max_bytes (use 0 = unlimited or a positive byte count)"],
    },
    "nc_file_put": {
        "endpoint": "PUT /remote.php/dav/files/<user>/<path>",
        "returns": "path, size, verified (sha256 read-back)",
        "example": 'nc_file_put(path="/Documents/notes.txt", content="hello")',
        "errors": ["empty content rejected unless allow_empty=true", "409: parent folder missing"],
    },
    "nc_file_mkdir": {
        "endpoint": "MKCOL /remote.php/dav/files/<user>/<path>",
        "returns": "path, created, verified",
        "example": 'nc_file_mkdir(path="/Documents/Projects")',
        "errors": ["405: already exists", "409: parent folder missing"],
    },
    "nc_file_move": {
        "endpoint": "MOVE /remote.php/dav/files/<user>/<source> (423 files_lock → GET + PUT + DELETE fallback)",
        "returns": "source, destination, verified, fallback (true when the 423 fallback ran)",
        "example": 'nc_file_move(source="/a.txt", destination="/Documents/b.txt")',
        "errors": ["404: source not found", "412: destination exists and overwrite=false"],
    },
    "nc_file_copy": {
        "endpoint": "COPY /remote.php/dav/files/<user>/<source>",
        "returns": "source, destination, size, verified",
        "example": 'nc_file_copy(source="/a.txt", destination="/Documents/b.txt")',
        "errors": ["404: source not found (folders are not copied — use nc_file_move)", "412: destination exists and overwrite=false"],
    },
    "nc_file_delete": {
        "endpoint": "DELETE /remote.php/dav/files/<user>/<path> (moves to trashbin)",
        "returns": "path, deleted, verified (404 read-back)",
        "example": 'nc_file_delete(path="/Documents/old.txt")',
        "errors": ["404: path not found"],
    },
    # --- search ---
    "nc_search": {
        "endpoint": "GET /ocs/v2.php/search/providers/<id>/search",
        "returns": "term, count, results[] {provider, id, name, link, ...}; a missing provider is a per-provider error entry, never a failed call",
        "example": 'nc_search(term="quarterly report", providers=["files", "fulltextsearch"])',
        "errors": ["unknown provider id → per-provider error entry", "empty term"],
    },
    "nc_file_search": {
        "endpoint": "PROPFIND /remote.php/dav/files/<user>/ (iterative depth-1 walk, never Depth: infinity)",
        "returns": "term, path, count, folders_scanned, results[] {name, path, type, size}",
        "example": 'nc_file_search(term="invoice", path="/Documents", recursive=true)',
        "errors": ["404: path not found"],
    },
    # --- shares ---
    "nc_share_list": {
        "endpoint": "GET /ocs/v2.php/apps/files_sharing/api/v1/shares",
        "returns": "count, shares[] (id, path, shareType, share_with, permissions, ...)",
        "example": 'nc_share_list(path="/Documents/report.pdf")',
        "errors": ["404: path not found"],
    },
    "nc_share_create": {
        "endpoint": "POST /ocs/v2.php/apps/files_sharing/api/v1/shares",
        "returns": "id, path, share_with, verified (GET read-back), share",
        "example": 'nc_share_create(path="/Documents/report.pdf", share_with="alice", share_type=0, permissions=1)',
        "errors": ["404: path not found", "share_with required for share_type=0"],
    },
    "nc_share_delete": {
        "endpoint": "DELETE /ocs/v2.php/apps/files_sharing/api/v1/shares/<id>",
        "returns": "id, deleted, verified (GET 404 read-back)",
        "example": "nc_share_delete(id=42)",
        "errors": ["404: unknown share id"],
    },
    "nc_share_edit": {
        "endpoint": "PUT /ocs/v2.php/apps/files_sharing/api/v1/shares/<id>",
        "returns": "id, verified (GET read-back), share",
        "example": "nc_share_edit(id=42, permissions=31)",
        "errors": ["404: unknown share id"],
    },
    # --- talk ---
    "nc_talk_rooms": {
        "endpoint": "GET /ocs/v2.php/apps/spreed/api/v4/room",
        "returns": "count, rooms[] (token, name, type, ...)",
        "example": "nc_talk_rooms(limit=20)",
        "errors": ["Talk app disabled on the server"],
    },
    "nc_talk_messages": {
        "endpoint": "GET /ocs/v2.php/apps/spreed/api/v4/room/<token>/chat",
        "returns": "token, count, messages[] (id, actor, message, timestamp, ...)",
        "example": 'nc_talk_messages(token="xxx", limit=50, last_known_message_id=0)',
        "errors": ["404: unknown room token"],
    },
    "nc_talk_send": {
        "endpoint": "POST /ocs/v2.php/apps/spreed/api/v4/room/<token>/chat",
        "returns": "token, message_id, verified (chat read-back)",
        "example": 'nc_talk_send(token="xxx", message="Standup moved to 10:00", reply_to=0)',
        "errors": ["404: unknown room token", "empty message rejected"],
    },
    "nc_talk_delete": {
        "endpoint": "DELETE /ocs/v2.php/apps/spreed/api/v4/room/<token>/chat/<message_id>",
        "returns": "token, message_id, deleted, verified",
        "example": 'nc_talk_delete(token="xxx", message_id=987)',
        "errors": ["404: unknown room or message"],
    },
    "nc_talk_react": {
        "endpoint": "POST|DELETE /ocs/v2.php/apps/spreed/api/v4/room/<token>/chat/<message_id>/reaction/<emoji>",
        "returns": "token, message_id, emoji, react, verified",
        "example": 'nc_talk_react(token="xxx", message_id=987, emoji="👍", react=true)',
        "errors": ["404: unknown room or message"],
    },
    # --- calendar + tasks (CalDAV) ---
    "nc_cal_list": {
        "endpoint": "REPORT /remote.php/dav/calendars/<user>/<calendar>/ (time-range; RRULE expanded client-side, cap 500)",
        "returns": "calendar, from, to, count, events[] (uid, summary, start, end, all_day, rrule, ...)",
        "example": 'nc_cal_list(calendar="personal", from="2026-11-01", to="2026-11-30", limit=100)',
        "errors": ["404: unknown calendar directory"],
    },
    "nc_cal_list_calendars": {
        "endpoint": "PROPFIND /remote.php/dav/calendars/<user>/",
        "returns": "count, calendars[] (name = DAV directory, displayname, ...)",
        "example": "nc_cal_list_calendars()",
        "errors": [],
    },
    "nc_cal_create": {
        "endpoint": "PUT /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics",
        "returns": "calendar, uid, verified",
        "example": 'nc_cal_create(summary="Dentist", start="2026-11-10T14:00:00+02:00", end="2026-11-10T15:00:00+02:00")',
        "errors": ["invalid ISO 8601 start/end", "plain YYYY-MM-DD without all_day=true rejected"],
    },
    "nc_cal_edit": {
        "endpoint": "PUT /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics (If-Match etag)",
        "returns": "calendar, uid, verified",
        "example": 'nc_cal_edit(calendar="personal", uid="...", summary="Dentist (moved)")',
        "errors": ["404: unknown uid", "412: etag mismatch (event changed since read)"],
    },
    "nc_cal_delete": {
        "endpoint": "DELETE /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics (If-Match etag)",
        "returns": "calendar, uid, deleted, verified",
        "example": 'nc_cal_delete(calendar="personal", uid="...")',
        "errors": ["404: unknown uid", "412: etag mismatch"],
    },
    "nc_task_list": {
        "endpoint": "REPORT /remote.php/dav/calendars/<user>/<calendar>/ (VTODO)",
        "returns": "calendar, count, tasks[], include_completed",
        "example": 'nc_task_list(calendar="tasks", include_completed=true)',
        "errors": ["404: unknown calendar directory"],
    },
    "nc_task_create": {
        "endpoint": "PUT /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics (VTODO)",
        "returns": "calendar, uid, status, verified",
        "example": 'nc_task_create(summary="File taxes", due="2026-11-20", priority=1)',
        "errors": ["invalid due date", "empty summary rejected"],
    },
    "nc_task_complete": {
        "endpoint": "PUT /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics (STATUS:COMPLETED + COMPLETED timestamp)",
        "returns": "calendar, uid, status=COMPLETED, verified",
        "example": 'nc_task_complete(uid="...")',
        "errors": ["404: unknown uid"],
    },
    "nc_task_reopen": {
        "endpoint": "PUT /remote.php/dav/calendars/<user>/<calendar>/<uid>.ics (STATUS:NEEDS-ACTION, COMPLETED dropped)",
        "returns": "calendar, uid, status=NEEDS-ACTION, verified",
        "example": 'nc_task_reopen(uid="...")',
        "errors": ["404: unknown uid"],
    },
    # --- contacts (CardDAV) ---
    "nc_contact_list": {
        "endpoint": "REPORT /remote.php/dav/addressbooks/users/<user>/<book>/ (addressbook-query)",
        "returns": "book, count, contacts[] {uid, fn, emails, phones, org, addresses}",
        "example": 'nc_contact_list(book="contacts", limit=500)',
        "errors": ["404: unknown address book"],
    },
    "nc_contact_list_books": {
        "endpoint": "PROPFIND /remote.php/dav/addressbooks/users/<user>/",
        "returns": "count, books[] (name = DAV directory, displayname, ...)",
        "example": "nc_contact_list_books()",
        "errors": [],
    },
    "nc_contact_search": {
        "endpoint": "REPORT /remote.php/dav/addressbooks/users/<user>/<book>/ (filtered addressbook-query)",
        "returns": "book, term, count, contacts[]",
        "example": 'nc_contact_search(term="alice")',
        "errors": ["empty term"],
    },
    "nc_contact_get": {
        "endpoint": "GET /remote.php/dav/addressbooks/users/<user>/<book>/<uid>.vcf",
        "returns": "book + parsed vCard fields (uid, fn, emails, phones, org, note, addresses)",
        "example": 'nc_contact_get(uid="...")',
        "errors": ["404: unknown uid"],
    },
    "nc_contact_create": {
        "endpoint": "PUT /remote.php/dav/addressbooks/users/<user>/<book>/<uid>.vcf (vCard 4.0)",
        "returns": "book, uid, verified",
        "example": 'nc_contact_create(fn="Alice Example", email="alice@example.com")',
        "errors": ["empty fn rejected (vCard requires FN)"],
    },
    "nc_contact_edit": {
        "endpoint": "PUT /remote.php/dav/addressbooks/users/<user>/<book>/<uid>.vcf (If-Match etag)",
        "returns": "book, uid, verified",
        "example": 'nc_contact_edit(uid="...", email="alice@new.example")',
        "errors": ["404: unknown uid", "412: etag mismatch"],
    },
    # --- notes ---
    "nc_note_list": {
        "endpoint": "GET /index.php/apps/notes/api/v1/notes (WebDAV Notes/ fallback on OCS 998)",
        "returns": "count, notes[] {id, title, category, content?}, via (\"api\"|\"dav\")",
        "example": 'nc_note_list(category="", limit=50, with_content=false)',
        "errors": ["Notes app disabled on the server"],
    },
    "nc_note_get": {
        "endpoint": "GET /index.php/apps/notes/api/v1/notes/<id> (DAV fallback: Notes/<title>.txt)",
        "returns": "id, title, category, content, via",
        "example": 'nc_note_get(id="12")',
        "errors": ["404: unknown note id/title"],
    },
    "nc_note_create": {
        "endpoint": "POST /index.php/apps/notes/api/v1/notes (DAV fallback: PUT Notes/<title>.txt)",
        "returns": "id, title, verified, via",
        "example": 'nc_note_create(title="Ideas", content="...", category="")',
        "errors": ["empty title rejected", "409: a note with that title exists (DAV fallback)"],
    },
    "nc_note_edit": {
        "endpoint": "PUT /index.php/apps/notes/api/v1/notes/<id> (DAV fallback)",
        "returns": "id, title, verified, via",
        "example": 'nc_note_edit(id="12", content="updated body")',
        "errors": ["404: unknown note id/title"],
    },
    "nc_note_delete": {
        "endpoint": "DELETE /index.php/apps/notes/api/v1/notes/<id> (DAV fallback)",
        "returns": "id, deleted, verified, via",
        "example": 'nc_note_delete(id="12")',
        "errors": ["404: unknown note id/title"],
    },
    # --- misc ---
    "nc_activity": {
        "endpoint": "GET /ocs/v2.php/apps/activity/api/v2/activity",
        "returns": "count, activities[]",
        "example": "nc_activity(limit=50, since=0)",
        "errors": ["activity app disabled on the server"],
    },
    "nc_notifications": {
        "endpoint": "GET /ocs/v2.php/apps/notifications/api/v2/notifications",
        "returns": "count, notifications[]",
        "example": "nc_notifications(limit=50)",
        "errors": [],
    },
    "nc_tag_list": {
        "endpoint": "PROPFIND /remote.php/dav/systemtags/",
        "returns": "count, tags[]",
        "example": "nc_tag_list()",
        "errors": [],
    },
    "nc_tag_assign": {
        "endpoint": "PROPPATCH /remote.php/dav/files/<user>/<path> (oc:systemtags)",
        "returns": "path, tag, assigned, verified (read-back)",
        "example": 'nc_tag_assign(path="/Documents/report.pdf", tag="important")',
        "errors": ["404: path not found", "unknown tag name"],
    },
    "nc_tag_unassign": {
        "endpoint": "PROPPATCH /remote.php/dav/files/<user>/<path> (oc:systemtags)",
        "returns": "path, tag, assigned=false, verified (read-back)",
        "example": 'nc_tag_unassign(path="/Documents/report.pdf", tag="important")',
        "errors": ["404: path not found", "tag not assigned"],
    },
    "nc_trash_list": {
        "endpoint": "PROPFIND /remote.php/dav/trashbin/<user>/trash/",
        "returns": "count, entries[] (trash path, original location, size, deletion time)",
        "example": "nc_trash_list(limit=100)",
        "errors": [],
    },
    "nc_trash_restore": {
        "endpoint": "MOVE /remote.php/dav/trashbin/<user>/trash/<entry> → original location (Overwrite: F)",
        "returns": "trash_path, restored_to, verified",
        "example": 'nc_trash_restore(trash_path="/Documents/old.txt.d1234567")',
        "errors": ["404: unknown trash entry", "destination exists (Overwrite: F)"],
    },
    "nc_trash_empty": {
        "endpoint": "DELETE /remote.php/dav/trashbin/<user>/trash/",
        "returns": "emptied, verified",
        "example": "nc_trash_empty()",
        "errors": [],
    },
    "nc_comment_list": {
        "endpoint": "PROPFIND /remote.php/dav/comments/files/<fileId>/",
        "returns": "file_id, count, comments[] (id, author, message, datetime)",
        "example": 'nc_comment_list(path="/Documents/report.pdf")',
        "errors": ["404: file not found", "neither file_id nor path given"],
    },
    "nc_comment_add": {
        "endpoint": "POST /remote.php/dav/comments/files/<fileId>/",
        "returns": "file_id, added, verified, comment_id, ...",
        "example": 'nc_comment_add(path="/Documents/report.pdf", message="Looks good")',
        "errors": ["404: file not found", "empty message rejected"],
    },
    "nc_comment_delete": {
        "endpoint": "DELETE /remote.php/dav/comments/files/<fileId>/<commentId>",
        "returns": "file_id, comment_id, deleted, verified",
        "example": "nc_comment_delete(path=\"/Documents/report.pdf\", comment_id=7)",
        "errors": ["404: unknown comment"],
    },
    "nc_ocs": {
        "endpoint": "ANY /ocs/v2.php/<path> (generic OCS v2 escape hatch)",
        "returns": "method, path, data (the OCS envelope's data payload)",
        "example": 'nc_ocs(method="GET", path="apps/spreed/api/v4/room", params={"limit": 20})',
        "errors": ["traversal rejected before any request ('..' segments, leading '/')", "OCS error status → {\"ok\": false, error, status}"],
    },
    "nc_file_unlock": {
        "endpoint": "DELETE /ocs/v2.php/apps/files_lock/lock/<fileId> (PROPFIND nc:lock read-back)",
        "returns": "path, file_id, unlocked, verified, lock_owner, lock_owner_type, lock_owner_editor",
        "example": 'nc_file_unlock(path="/Documents/locked.docx")',
        "errors": ["412: file is not locked", "folders rejected", "404: path not found"],
    },
    "nc_version": {
        "endpoint": "GET /status.php (public flat JSON, no OCS envelope)",
        "returns": "version (e.g. '35.0.2.2'), versionstring (e.g. '35.0.2')",
        "example": "nc_version()",
        "errors": [],
    },
    "nc_capabilities": {
        "endpoint": "GET /ocs/v2.php/cloud/capabilities",
        "returns": "version, apps {appId: version}, capabilities (full tree)",
        "example": "nc_capabilities()",
        "errors": [],
    },
    "nc_user_info": {
        "endpoint": "GET /ocs/v2.php/cloud/user",
        "returns": "id, displayname, email, quota {free, used, total, relative} bytes",
        "example": "nc_user_info()",
        "errors": [],
    },
    "nc_file_versions": {
        "endpoint": "PROPFIND /remote.php/dav/versions/<user>/versions/<fileId>/",
        "returns": "path, file_id, count, versions[] (version = unix-timestamp name, size, mtime)",
        "example": 'nc_file_versions(path="/Documents/report.pdf")',
        "errors": ["404: path not found or no versions stored"],
    },
    "nc_file_version_restore": {
        "endpoint": "MOVE /remote.php/dav/versions/<user>/versions/<fileId>/<version> → /remote.php/dav/versions/<user>/restore",
        "returns": "path, file_id, version, sha256, restored, verified (sha256 read-back of the live file)",
        "example": 'nc_file_version_restore(path="/Documents/report.pdf", version="1730000000")',
        "errors": ["404: unknown version", "traversal in version rejected before any request"],
    },
}
