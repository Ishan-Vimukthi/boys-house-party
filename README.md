# Boys House Party

**One shared queue. Every screen in sync. No skips, just vibes — unless the host says otherwise.**

![Boys House Party](docs/screenshots/room-desktop.png)

Boys House Party is a small Flask web app for an office or friend group that wants one shared soundtrack. Signed-in listeners add YouTube links, the room plays every screen in sync, and the queue loops until the **6:00 AM Sri Lanka time** daily refresh. A host admin can skip the current song, remove a track, or clear the whole queue at any time; everyone else gets a normal user account.

The room also has a rolling **7-day Top Profiles / Top Song** board powered by real likes, and a **24-hour Public Chat**. No YouTube API key and no build step are needed: it is one Python service with SQLite and a responsive vanilla HTML/CSS/JS frontend.

<p>
  <img src="docs/screenshots/login-desktop.png" width="49%" alt="Sign in to Boys House Party">
  <img src="docs/screenshots/room-mobile.png" width="24%" alt="Boys House Party on a phone">
</p>

## What it does

- **Accounts and roles** — the first-time setup creates one admin account. Everyone who registers afterwards is always a normal `user`; the role is assigned on the server, never accepted from the browser. Login stays signed in with an HTTP-only session cookie for 30 days.
- **Shared lineup** — logged-in listeners paste a YouTube link (`youtube.com/watch?v=…`, `youtu.be/…`, Shorts, etc.). Title, channel, duration, and thumbnail are fetched automatically, and the logged-in display name is attached to the song. There is no separate name field to fill or forge.
- **Admin moderation** — the host sees **Skip current**, **Clear queue**, and a delete button on each queue row. Skip moves the room to the next track immediately (the skipped track stays in the queue for later). Delete removes a track; deleting the current one moves playback on. Clear wipes the queue, stops playback, and posts a notice. All admin routes are enforced server-side with the `admin` role.
- **Everyone hears the same thing** — playback follows the server's room clock. People who join halfway through a song or reload the page are placed at the correct position. The track advances and loops on its own.
- **No skipping for normal users** — their UI has no skip, delete, pause, seek, or clear controls. The only automatic exception is an unplayable video (YouTube embedding blocked, removed, etc.), described below.
- **Weekly likes** — every listener can heart a song once per week. **Top Song** is the most-liked songs in the last 7 days. **Top Profiles** lists registered accounts that shared a song during that week, ranked by the likes those songs received (ties go to the most recent share, then name). Anonymous pre-login shares never appear. Both charts are real data — no hardcoded numbers or placeholder names.
- **24H Public Chat** — signed-in listeners can post short messages (240 characters max) to the room. Each message disappears 24 hours after it was posted. Messages are rate-limited to 5 in 10 seconds per account.
- **6:00 AM daily reset** — the whole queue is cleared at 6:00 AM in `Asia/Colombo` by default. If the server was off at 6:00, the next start catches up. Users, weekly likes, songs, and chat are stored separately, so the daily queue reset does not wipe them.
- **Live room presence** — the header shows how many open browsers are listening. State changes from adds, likes, chat and admin actions arrive over server-sent events (SSE), with polling as a fallback.
- **Made for real use** — queue cap, per-IP add limit, duplicate prevention, input validation, safe DOM rendering, password hashing, JSON errors, and no-store HTML/API caching.

## Quick start (Windows / macOS / Linux)

Python 3.10+ is required. The project was tested on Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

On macOS/Linux activate with `source .venv/bin/activate` instead. Open **http://127.0.0.1:5000**.

On a fresh database the page asks you to **set up the host account** — admin name, username, optional email, and a password of at least 8 characters. Do that first; the setup form is only available while no admin exists. After that:

1. Other people visit the same URL and choose **Create account**.
2. A logged-in listener pastes a YouTube link and clicks **Add to the queue**.
3. Press **Tap to listen live** on the album art once per page load to unmute. Browsers require a tap before audio can play; the room timing carries on regardless.
4. The admin can tap their avatar → **Account settings** to change their name or password.

### Share it with the boys using ngrok

1. Install [ngrok](https://ngrok.com/download) and sign in once with `ngrok config add-authtoken <your-token>`.
2. Copy `.env.example` to `.env` and uncomment `TRUST_PROXY_HOPS=1` when the app is behind ngrok. Session cookies are automatically marked `Secure` when proxy hops are configured.
3. Start `python app.py` in one terminal.
4. In another terminal run:

   ```powershell
   ngrok http 5000
   ```

5. Open the `https://….ngrok-free.app` URL, finish the one-time admin setup yourself, then send the URL to everyone else.

The free ngrok URL changes when you restart the tunnel. Everyone must open the same URL.

### Hosting it permanently

Use a Linux host with a public URL and **persistent storage**. A service that sleeps when idle can work: the SSE heartbeat keeps it awake while someone has the room open, and the reset catches up on the next wake. For an exact 6:00 AM reset, keep the service awake.

The included `Dockerfile` runs Gunicorn with one worker and a thread pool:

```bash
gunicorn --worker-class gthread --workers 1 --threads 32 --bind 0.0.0.0:$PORT app:app
```

Each open listener holds one SSE connection. Increase `--threads` if you expect a bigger room, but keep **one worker**: SQLite and the SSE design are deliberately simple for a single small room. Set `DATABASE_PATH=/data/boys_house_party.sqlite3` on a mounted persistent disk/volume, and `TRUST_PROXY_HOPS=1` when the platform terminates HTTPS.

Docker:

```bash
docker build -t boys-house-party .
docker run -d --name boys-house-party -p 8000:8000 -v bhp_data:/data boys-house-party
```

### Deploy on Railway

The project includes `Dockerfile` and `railway.json` for Railway's Docker builder. A volume mounted at `/data` holds the SQLite database. Typical variables:

```text
DATABASE_PATH=/data/boys_house_party.sqlite3
TRUST_PROXY_HOPS=1
```

`QUEUE_TIMEZONE` and `QUEUE_RESET_HOUR` are optional. Generate a public domain and open `/api/health`; it should return `"status":"ok"` and `"scheduler_running":true`.

**Deploy checklist for a new home:**

1. Attach the `/data` volume before adding songs.
2. Open the public URL immediately and complete **Set up the host account** before sharing the link. While no admin exists, the first person to finish that setup becomes the admin.
3. Register/log in with a normal account to check a second role.
4. Only then share the URL with the group.

The service sleeps after a few idle minutes on Railway's Free plan and wakes on the next request. While anyone has the room open, `/api/events` sends a heartbeat every few seconds, which counts as outbound traffic and keeps the service awake. Volume data survives sleep. If nobody is connected at 6:00 AM, the reset happens on the next wake.

## Sinhala quick guide

1. `python app.py` ධාවනය කරලා browser එකෙන් URL එක open කරන්න. Database එක අලුත් නම් මුලින්ම **Set up the host account** form එකෙන් admin account එකක් හදාගන්න.
2. Admin හැර අනිත් කවුරුත් **Create account** හරහා account එකක් හදලා log වෙනවා. ඒ සියල්ලන්ට ලැබෙන්නේ සාමාන්‍ය user role එකයි.
3. Log වුණාට පස්සේ YouTube link එක paste කරලා **Add to the queue** ඔබන්න. ගීතයට ඔබේ account name එකම ස්වයංක්‍රීයව යෙදෙනවා.
4. ශබ්දය එන්නේ නැත්නම් album art එකේ **Tap to listen live** එකක් ඔබන්න. Browser එකට එක page load එකකට එක tap එකක් ඕන.
5. **Admin** ට පමණක් **Skip current**, **Clear queue**, සහ queue row එකක delete button පේනවා. සාමාන්‍ය user ට skip/delete පේන්නෙ නැහැ; server එකෙනුත් block වෙනවා.
6. ගීතයක් හදවතින් like කරන්න පුළුවන් (එක user එකකට එක වතාවක්). **Top Song** සහ **Top Profiles** පෙන්වන්නේ අන්තිම දින 7 ක data. Top Profiles වලට යන්නේ account එකකින් log වෙලා ගීතයක් add කරපු අය විතරයි; පරණ anonymous names පෙන්නන්නේ නැහැ.
7. **Public Chat** එකේ message යවන්න පුළුවන්. Message එක යවපු පැය 24 ට පස්සේ තනියම delete වෙනවා.
8. සෑම දිනකම පෙරවරු **6:00 ට** (ශ්‍රී ලංකා වේලාවෙන්) queue එක ස්වයංක්‍රීයව clear වෙනවා. Likes, chat, users සහ weekly charts ඒකෙන් delete වෙන්නෙ නැහැ.

> සටහන: සමහර official music videos YouTube එකෙන් embed කිරීම block කර ඇත. එවැනි ගීතයක් වාදනය නොවී auto retire වේ. Administrator ට ඕනෑම වෙලාවක skip/delete/clear කරන්න පුළුවන්.

## Configuration

Copy `.env.example` to `.env` and edit it, or set the same names as ordinary environment variables. Values are read at startup.

| Variable | Default | What it does |
| --- | --- | --- |
| `QUEUE_TIMEZONE` | `Asia/Colombo` | IANA time zone for the daily reset and room clock. |
| `QUEUE_RESET_HOUR` | `6` | Local 24-hour clock hour (0–23) for the daily queue clear. |
| `DATABASE_PATH` | `instance/boys_house_party.sqlite3` | SQLite file. Point this at a persistent disk on a host. |
| `TRACK_START_DELAY_MS` | `1800` | Gap between one track ending and the next beginning. |
| `MAX_QUEUE_ITEMS` | `100` | Queue cap. The daily reset clears it to zero. |
| `ADDS_PER_MINUTE` | `25` | Successful adds allowed per client IP in a rolling minute. |
| `MAX_TRACK_SECONDS` | `21600` | Longest accepted video (6 hours). Live streams are always rejected. |
| `LISTENER_TIMEOUT_SECONDS` | `15` | A browser without a heartbeat for this long stops counting as listening. |
| `ERROR_SKIP_REPORTS` | `2` | Distinct browsers reporting the same playback failure that retire an unplayable track immediately. |
| `ERROR_SKIP_GRACE_MS` | `8000` | With one listener, how long a reported playback failure waits before retiring the track. |
| `TRUST_PROXY_HOPS` | `0` | Set to `1` behind ngrok or one HTTPS reverse proxy so IPs/scheme are read from forwarded headers. |
| `SECRET_KEY` | random, saved in DB | Signs login sessions. If unset, a random secret is generated once and stored in `meta`. Changing it signs everyone out. |
| `SESSION_COOKIE_SECURE` | `1` when proxy hops > 0 | Marks the session cookie Secure. Set explicitly only if your HTTPS setup needs it. |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Bind address and port for `python app.py`. |
| `SCHEDULER_INTERVAL_SECONDS` | `0.25` | How often the background room clock checks for track ends and the reset boundary. |
| `METADATA_TIMEOUT_SECONDS` | `5` | Timeout for fetching YouTube title/channel/duration. |

## Accounts, roles and privacy

- **First-run setup:** `POST /api/auth/setup` is accepted only while the `users` table has no admin. Once an admin exists it returns `409 setup_complete`. Registration is blocked until that first admin exists.
- **Normal accounts:** `POST /api/auth/register` always inserts `role = 'user'`; any `role` in the request body is ignored. Usernames are 3–24 letters/numbers/dots/dashes/underscores. Display names are 2–32 characters and appear on songs, chat, and the weekly profiles board. Email is optional; login accepts username or email, case-insensitively.
- **Passwords:** stored only as Werkzeug password hashes (scrypt by default), never returned by the API. Minimum 8 characters. The account dialog can change display name, email, and password; changing email or password asks for the current password.
- **Sessions:** Flask signed-cookie sessions, HTTP-only, SameSite=Lax, 30-day lifetime, with Secure set automatically behind a trusted proxy. Session cookies contain only the user ID; no password data.
- **Roles are checked on the server.** `POST /api/admin/skip`, `POST /api/admin/clear` and `DELETE /api/admin/queue/<id>` require `role='admin'`. A normal user gets `403 admin_required` even if they craft the request; ordinary queue/chat/like endpoints require a login and never trust a client-supplied name.
- **Chat is public to signed-in listeners:** messages show display name, text, and posting time for up to 24 hours. Don't post anything private.
- **No email delivery or password-reset flow** is included. Optional email is only a login identifier. Keep the admin password safe; changing it later requires the current password. Login endpoints are not rate-limited; use a strong admin password.
- **Leaderboard data** is public to the room: display names and like counts for the last 7 days. The underlying data lives in `song_share_events` and `song_likes`, separate from the daily queue.

## How the shared clock works

The server is the authority on what plays next.

1. A track enters `queue_items` with its YouTube metadata, its duration, the sharer's user ID/display name, and a matching row in the song catalog (`songs`) and share history.
2. `room_state` stores the current item, `starts_at_ms`, and a revision number. The end time is always `starts_at_ms + duration × 1000`. Player clients cannot choose the next song or a client-supplied end time.
3. A background tick, plus every state call, advances the room when the server clock passes that end time. It picks the next item by ID and wraps to the first item after the last, scheduling the next start `TRACK_START_DELAY_MS` in the future.
4. Browsers get snapshots over `/api/events` (SSE) and calibrate their clock offset with `/api/state` round-trips. They preload, start at the scheduled room time, join halfway through if late, and correct drift if they get more than 1.2 seconds away.
5. The server sends a second state nudge when a scheduled start time arrives, so background tabs do not depend only on throttled JavaScript timers. If SSE drops, the page falls back to polling and EventSource reconnects.
6. On the first tick at or after the reset boundary, the queue is deleted and the room goes idle. `last_reset_at_ms` makes this idempotent, including catch-up after downtime.

An admin skip calls the same advance path immediately; it leaves the skipped item in the queue so it comes around again later. An admin delete of the current item retires it and moves on. Those are the only manual playback overrides in the UI.

The player is the official YouTube IFrame Player API, placed behind the artwork with no clickable controls. There are no general skip/pause/seek/reorder endpoints.

### About YouTube playback

- **No YouTube Data API key is needed.** Title, channel, best thumbnail, and duration come from YouTube's public web-player metadata after an oEmbed availability check. If YouTube cannot be reached, adding fails with a retryable `503` instead of queuing an unknown-duration track.
- **Metadata lookups are defended against data-centre throttling.** If YouTube's web-player lookup rejects a public video from the server's IP, the app retries through the video's regular watch page and the Android player client before reporting it as unavailable.
- **Embedding restrictions are common for official music videos.** When the IFrame player reports an error (`101`, `150`, `100`, `2`, or `5`), the browser reports it. After two distinct listeners report it, or eight seconds with a single listener, the room retires that track, moves on, and shows a toast.
- **YouTube ads** are controlled by YouTube/video owners and can briefly interrupt sync. The page realigns the song after an interruption.
- **Audio needs one tap per page load.** The player starts muted in sync; **Tap to listen live** unmutes it without interrupting room timing. Volume and mute stay local to each browser.
- **Live streams and videos over `MAX_TRACK_SECONDS` are rejected** when added.

### Daily reset behaviour

At the reset boundary every queue item is removed (including the currently playing one), playback errors are cleared, the room becomes idle, and the UI shows its empty state with a countdown. Listeners get a notice. The first song added after reset starts within about two seconds.

The reset is queue-only. Users, sessions, song catalog rows, share events, weekly likes, and chat messages are kept, so the weekly boards remain populated. Likes age out after a rolling 7-day window; chat messages age out 24 hours after they are posted.

## API reference

All request and response bodies are JSON. Send `Content-Type: application/json` for JSON POST bodies. After `POST /api/auth/login` or `/api/auth/register`, the session cookie identifies the user on every later request; all endpoints below except health, the auth entry points, and the sign-in page require that cookie.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Sign-in page for guests; the room UI for signed-in users. |
| `POST` | `/api/auth/setup` | One-time admin creation while no admin exists: `{username, display_name, password, email?}`. |
| `POST` | `/api/auth/register` | Create a normal user: `{username, display_name, password, email?}`. |
| `POST` | `/api/auth/login` | `{identifier, password}` — username or email. |
| `POST` | `/api/auth/logout` | Clear the session. |
| `GET` | `/api/auth/me` | The signed-in user (never includes a password hash). |
| `POST` | `/api/auth/account` | Update `display_name`, `email`, `current_password`, `new_password`. |
| `GET` / `POST` | `/api/state` | Current queue, current item, server time, listeners, reset deadline, chat, weekly boards. POST records `{client_id}` as an active listener. |
| `GET` | `/api/events?client_id=…` | Server-sent `state` snapshots and clock/presence heartbeats. |
| `POST` | `/api/queue` | Add a song: `{url: "https://youtu.be/…"}`. Returns `201` with `{item, state}`. The sharer comes from the session. |
| `POST` | `/api/songs/<youtube_id>/like` | Toggle this user's weekly like; returns the new state. |
| `POST` | `/api/chat` | Send `{body}` (max 240 chars); returns the new state. |
| `POST` | `/api/admin/skip` | Admin only: move to the next track now. |
| `POST` | `/api/admin/clear` | Admin only: empty the queue and stop playback. |
| `DELETE` | `/api/admin/queue/<item_id>` | Admin only: remove one queue item; deleting the current item moves playback on. |
| `POST` | `/api/player/report` | Report a YouTube failure: `{item_id, client_id, error_code}`. |
| `GET` | `/api/health` | Public liveness check: `{status, queue_items, scheduler_running, …}`. |

Common error codes: `auth_required`, `admin_required`, `invalid_credentials`, `setup_required`, `setup_complete`, `username_taken`, `email_taken`, `invalid_current_password`, `chat_slow_down`, `nothing_playing`, `not_found`, `invalid_song`, `invalid_url`, `duplicate`, `queue_full`, `rate_limited`, `video_unavailable`, `metadata_unavailable`, `too_long`, `unsupported_media_type`, `invalid_json`, `http_error`, `server_error`. Each error response is `{error, code, field?}`.

Example with curl (save the session cookie first):

```bash
curl -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"identifier":"kasun","password":"your-password"}' \
  https://your-room.example/api/auth/login
curl -b cookies.txt -H 'Content-Type: application/json' \
  -d '{"url":"https://www.youtube.com/watch?v=jNQXAC9IVRw"}' \
  https://your-room.example/api/queue
```

## Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite uses a fake clock and fake YouTube metadata, so it needs no network access. It covers the login/register/setup flow and role enforcement, session/account updates, queue additions and limits, server clock advance/loop, daily reset, weekly like/top-song/top-profile windows, 24-hour chat expiry and rate limits, player-error retirement, admin skip/delete/clear, SSE opening, API error shapes, and an idempotent migration of an anonymous-era database that preserves its queued songs.

The new room and auth UI were exercised in headless Chrome at 1440 px and 390 px: admin/normal role visibility, login/logout, account dialog, like, chat, adding a track, admin skip, delete with confirmation, clear with cancel/confirm, empty state, and no horizontal overflow at either width.

## Project layout

```text
.
├── app.py                          # python app.py / gunicorn target (app:app)
├── boys_house_party/
│   ├── __init__.py                 # Flask app factory, config, error handlers
│   ├── auth.py                     # login/register/setup, sessions, role decorators
│   ├── db.py                       # SQLite schema, persistence, migrations
│   ├── radio.py                    # queue, clock, reset, likes, chat, admin actions
│   ├── routes.py                   # HTML, JSON API, SSE stream
│   ├── scheduler.py                # background tick thread
│   ├── youtube.py                  # link parser + metadata lookup
│   ├── static/css/app.css          # room UI
│   ├── static/css/auth.css         # sign-in / create-account UI
│   ├── static/js/app.js            # room client + YouTube sync player
│   ├── static/js/auth.js           # login/setup form handling
│   ├── static/img/                 # favicon, social preview
│   └── templates/
│       ├── index.html              # signed-in room
│       └── auth.html               # login/register/setup
├── tests/                          # pytest suite
├── docs/screenshots/               # UI captures
├── requirements.txt / requirements-dev.txt
├── .env.example
├── Dockerfile
└── README.md
```

## Security and limits

- **Finish admin setup before sharing a fresh deployment.** While the database has no admin, the setup page is open to whoever reaches it first. On a new room, open the URL yourself immediately after the first deploy and create the admin account before sending the link around.
- The app is still a small shared room, not a high-security service. There is no email verification, password reset, multi-factor auth, or login-attempt lockout. Use a long, unique admin password and change it via Account settings if it is ever exposed.
- Passwords are hashed with Werkzeug, sessions are signed, and all role checks happen server-side. API mutations require JSON + same-origin cookies with SameSite=Lax; HTML is rendered safely with DOM `textContent`.
- SQLite uses WAL mode, short `BEGIN IMMEDIATE` transactions, parameterised SQL, and a 10-second busy timeout. Keep one Gunicorn worker.
- The YouTube player is embedded from `youtube.com`; the app sets `nosniff`, a strict referrer policy, a same-origin frame policy, and no-store caching for HTML/API responses.
- Chat messages and leaderboard names are visible to every signed-in listener. Weekly boards only look at the rolling 7-day window; old rows age out of the queries and are purged from the likes table on snapshots.
- A public tunnel means anyone with the URL can reach the sign-in/register page. Share it only with the group, and keep the admin password private.

## License

MIT © 2026 Ishan Vimukthi. See [LICENSE](LICENSE).

Made for the boys in the office. One room. One song. No skips.
