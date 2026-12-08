# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

A server-rendered book blog ("Книжная полка") built on FastAPI + Jinja2 with SQLite storage via the stdlib `sqlite3` module (no ORM). All user-facing text is in Russian — keep new UI strings in Russian.

## Rules

- When adding a new page, also add a link to it in the footer navigation (`.footer-nav` in `templates/base.html`).

## Commands

On this Windows machine `python` resolves to the Microsoft Store stub; use `py` or the venv interpreter `.venv\Scripts\python.exe`.

```powershell
py -m venv .venv                                   # first time only
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn main:app --reload   # http://127.0.0.1:8000
```

There is no test suite or linter configured. For checks, use `fastapi.testclient.TestClient` (`httpx` is installed in the venv) and point the app at a throwaway database by overriding `database.DB_PATH` before the app starts, so the real `books.db` is not touched:

```python
import database; database.DB_PATH = Path("test.db")
from main import app
with TestClient(app) as c: ...   # `with` is required so the lifespan runs init_db()
```

## Architecture

- `main.py` — routes only. Every handler calls functions from `database.py`; no SQL lives here. Form handlers use `Form(...)` (needs `python-multipart`) and respond with `RedirectResponse(..., status_code=303)` (Post/Redirect/Get). `get_book_or_404` is the shared lookup for all `/books/{id}` routes.
- `database.py` — `get_db()` is a context manager that opens a connection per call, sets `row_factory = sqlite3.Row` (templates access columns as attributes, e.g. `book.title`) and commits on exit. It also registers a `py_lower()` SQL function: SQLite's own `LOWER`/`LIKE` fold case only for ASCII, so case-insensitive search over Cyrillic must compare `py_lower(column) LIKE` against a lowercased pattern. `init_db()` runs from the FastAPI `lifespan`, creates the `books` table and inserts `SEED_BOOKS` only when the table is empty. `books.db` is created next to `database.py` on first run.
- Schema changes: there are no migrations. `CREATE TABLE IF NOT EXISTS` will not alter an existing `books.db`, so adding a column means also adding an `ALTER TABLE` step in `init_db()` (or deleting `books.db` in development, which re-seeds it).
- Auth: `init_db()` also creates `users` (email `UNIQUE COLLATE NOCASE`, PBKDF2 hash from stdlib `hashlib`) and `sessions` (random token, expiry). The token lives in the `session` cookie (httponly, samesite=lax). `get_current_user(request)` in `main.py` resolves it and caches it on `request.state`; a Jinja context processor exposes it to every template as `current_user`. Duplicate emails are detected by catching `sqlite3.IntegrityError` in `create_user` / `update_user_email`; the minimum password length is `database.MIN_PASSWORD_LENGTH`.
- Access: viewing books is public; every create/edit/delete route (GET forms and POSTs) starts with `if get_current_user(request) is None: return redirect_to_login(<path>)`, and `book.html` hides the edit/delete buttons for anonymous users — do both for any new write route. `/login` and `/register` accept `next` (query string, then a hidden form field) and return there after success; always pass it through `safe_next()`, which allows only local paths (blocks open redirects). `POST /register` from a signed-in user redirects to `/account` instead of creating a second account.
- `templates/` — every page extends `base.html`. `edit.html` serves both create (`book` is `None`) and edit, switching titles/action URLs on `book`. `_cover.html` is an include that renders a generated gradient cover; its colour comes from `book.id % 6` mapped to `.cover-0`…`.cover-5` in CSS, and its size via a `size` variable set with `{% with %}`.
- `static/css/style.css` — the whole design system lives in CSS custom properties in `:root`, with a dark theme overriding them under `prefers-color-scheme: dark`. Add colours as variables in both blocks rather than hard-coding them.
- The delete button on `book.html` builds its `confirm()` message with `|tojson` inside a single-quoted attribute, so titles containing quotes stay safe; keep that pattern for any user data placed inside inline JS.
