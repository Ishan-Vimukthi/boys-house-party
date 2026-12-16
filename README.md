# Boys House Party

**One shared queue. Every screen in sync. No skips, just vibes.**

![Boys House Party](docs/screenshots/desktop-live.png)

Boys House Party is a small Flask web app for an office or friend group that wants one shared soundtrack. Anyone with the link opens the room, adds their name and a YouTube link, and the song joins the queue. Every open browser plays the same song at the same position. When a song finishes, the room moves on by itself; after the last song it loops back to the first. Every morning at **6:00 AM Sri Lanka time**, the queue clears itself for a fresh day.

No accounts, no YouTube API key, no build step. It is a single Python service with a SQLite database and a responsive vanilla HTML/CSS/JS frontend.

<p>
  <img src="docs/screenshots/mobile-live-top.png" width="300" alt="Boys House Party on a phone">
</p>

## What it does

- **Shared lineup** — paste a regular YouTube video link (`youtube.com/watch?v=…`, `youtu.be/…`, Shorts, etc.). The title, channel, duration, and thumbnail are fetched automatically.
- **Names beside every track** — each song in the lineup and the now-playing card says who shared it.
- **Everyone hears the same thing** — playback follows the server's room clock, including people who join halfway through a song or reload the page.
- **No skip controls** — there is no skip, pause, remove, reorder, or seek button. The server decides when the next song starts. The only automatic exception is an unplayable video (YouTube embedding blocked, removed, etc.), described below.
- **Loops forever** — after the newest song, the queue wraps back to the oldest and keeps going.
- **6:00 AM daily reset** — the whole queue is cleared at 6:00 AM in `Asia/Colombo` by default, with a live countdown and an in-app notice. If the server was off at 6:00, the next start catches up instead of bringing yesterday's queue back.
- **Live room presence** — the header shows how many open browsers are listening, and new tracks/advances arrive immediately over server-sent events (SSE) with polling as a fallback.
- **Made for real use** — queue cap, per-IP add limit, duplicate prevention, input validation, 6-hour track limit, safe DOM rendering, and JSON errors for every API failure.

## Quick start (Windows / macOS / Linux)

Python 3.10+ is required. The project was tested on Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** in a browser. Add a name and an embeddable YouTube link, then tap **“Add to the queue”**. Because browsers block automatic audio, press **“Tap to listen live”** on the album art once to turn sound on. Every other person does the same on their own screen.

On macOS/Linux, activate the environment with `source .venv/bin/activate` instead. To use another port, set `PORT=8080` before running.

### Share it with the boys using ngrok

This is the easiest way to put the room on a public HTTPS URL without a server or a domain.

1. Install [ngrok](https://ngrok.com/download) and sign in once with `ngrok config add-authtoken <your-token>`.
2. In the project, copy `.env.example` to `.env`. Uncomment `TRUST_PROXY_HOPS=1` when you are behind ngrok.
3. Start `python app.py` in one terminal.
4. In a second terminal run:

   ```powershell
   ngrok http 5000
   ```

5. Send everyone the `https://….ngrok-free.app` forwarding URL shown by ngrok.

The free ngrok URL changes when you restart the tunnel. Everyone must open the same URL. The code does not need any ngrok-specific changes — the room is simply the web page at that address.

### Hosting it permanently

For a hosted deployment use a Linux host with a public URL and **persistent storage**. A service that sleeps when idle can still work: the SSE heartbeat keeps it awake while someone has the room open, and the 6:00 AM reset catches up on the next wake. For an exact 6:00 AM reset when nobody is connected, keep the service awake.

The included `Procfile` and `Dockerfile` run the app with Gunicorn, one worker and a thread pool big enough for the event streams:

```bash
gunicorn --worker-class gthread --workers 1 --threads 32 --bind 0.0.0.0:$PORT app:app
```

Each open listener holds one SSE connection (one thread). The default of 32 threads comfortably covers a room of about 25 people. Increase `--threads` if you expect more. Keep **one worker** — SQLite and the SSE design are deliberately simple for a single small room. Set `DATABASE_PATH=/data/boys_house_party.sqlite3` on a mounted persistent disk/volume, then set `TRUST_PROXY_HOPS=1` when the platform terminates HTTPS for you.

Docker:

```bash
docker build -t boys-house-party .
docker run -d --name boys-house-party -p 8000:8000 -v bhp_data:/data boys-house-party
```

### Deploy free on Railway (PC can be off)

Railway's **Free** plan can run this app remotely with a persistent volume and a public HTTPS domain. As of December 2026 the plan includes **$5 of usage per month with no credit card**, one project with up to three services, and one 0.5 GB volume. Free services sleep after 5–10 minutes without outbound traffic and wake on the next request. Check the [Railway Free plan](https://docs.railway.com/pricing/free-plan) for the latest limits.

1. Sign in at [railway.com](https://railway.com) with GitHub and create a new project → **Deploy from GitHub repo** → choose this repository. The included Dockerfile and `railway.json` tell Railway how to build and health-check the app.
2. Open the service's **Variables** and add:

   ```text
   DATABASE_PATH=/data/boys_house_party.sqlite3
   TRUST_PROXY_HOPS=1
   ```

   `QUEUE_TIMEZONE` and `QUEUE_RESET_HOUR` are optional if you want something other than 6:00 AM Sri Lanka time.

3. Right-click the service → **Attach Volume** and set the mount path to **`/data`**. This is what makes the queue and database survive restarts. Attach it before adding songs to production.
4. Open **Settings → Networking → Public Networking → Generate Domain** and pick the port Railway injected into `PORT` (the app listens on `0.0.0.0:$PORT`). Use the generated `https://….up.railway.app` URL. No custom domain is required.
5. Open `/api/health` on the new URL. It should return `"status":"ok"` and `"scheduler_running":true`. Add a test track and open the same URL on a phone to confirm the room is shared.
6. New Railway accounts start on a 30-day trial. After the trial, open **Plans** and switch the workspace to **Free**, then redeploy. The Free plan's $5 usage credit resets each billing cycle; if it runs out, the service pauses until the next cycle.

While anyone has the room open, `/api/events` sends a state snapshot every few seconds, which counts as outbound traffic and keeps the Free service awake. If everyone leaves, it sleeps; volume data is kept and the next visitor wakes it. If nobody is connected at 6:00 AM, the reset happens on that first wake (and still before the next song is played). To keep it awake 24/7 for an exact 6:00 AM reset, add a free uptime monitor that requests `/api/health` every five minutes.

## Sinhala quick guide

1. වැඩබිමේ `python app.py` ධාවනය කරන්න. හෝ ඉහත පියවර අනුව ngrok URL එකක් හදාගන්න.
2. සියලුම යාලුවෝ **එකම URL එක** browser එකෙන් open කරන්න.
3. ඔබේ නම සහ copy කරගත් YouTube video link එක දමා **Add to the queue** ඔබන්න. ඔබේ නම playlist එකේ එම ගීතය අසල පෙන්වයි.
4. ගීතය ආරම්භ වූ විට album art එකේ ඇති **Tap to listen live** ඔබන්න. Browser policy නිසා ශබ්දය සඳහා එක් වරක් tap කිරීම අවශ්‍යයි.
5. Skip button එකක් නැත. ගීතය ඉවර වූ පසු ඊළඟ ගීතය ස්වයංක්‍රීයව වාදනය වේ. සියල්ල ඉවර වූ පසු නැවත මුල සිට loop වේ.
6. සෑම දිනකම පෙරවරු **6:00 ට** (ශ්‍රී ලංකා වේලාවෙන්) queue එක ස්වයංක්‍රීයව clear වේ.

> සටහන: සමහර official music videos YouTube එකෙන් embed කිරීම block කර ඇත. එවැනි link එකක් නම් ගීතය වාදනය නොවී ඉවත් වේ. එවිට lyric video එකක් හෝ audio upload එකක් උත්සාහ කරන්න.

## Configuration

Copy `.env.example` to `.env` and edit it, or set the same names as ordinary environment variables. Values are read when the app starts.

| Variable | Default | What it does |
| --- | --- | --- |
| `QUEUE_TIMEZONE` | `Asia/Colombo` | IANA time zone for the daily reset and room clock. |
| `QUEUE_RESET_HOUR` | `6` | Local 24-hour clock hour (0–23) for the daily queue clear. |
| `DATABASE_PATH` | `instance/boys_house_party.sqlite3` | SQLite file. Point this at a persistent disk on a host. |
| `TRACK_START_DELAY_MS` | `1800` | Gap between the previous track ending and the next beginning. Gives every screen time to preload at the same moment. |
| `MAX_QUEUE_ITEMS` | `100` | Queue cap. Reset clears it to zero every morning. |
| `ADDS_PER_MINUTE` | `25` | Successful adds allowed per client IP in a rolling minute. |
| `MAX_TRACK_SECONDS` | `21600` | Longest accepted video (6 hours). Live streams are always rejected. |
| `LISTENER_TIMEOUT_SECONDS` | `15` | A browser without a heartbeat for this long stops counting as listening. |
| `ERROR_SKIP_REPORTS` | `2` | Distinct browsers reporting the same playback failure that retire an unplayable track immediately. |
| `ERROR_SKIP_GRACE_MS` | `8000` | With one listener, how long after the scheduled start a reported playback failure waits before retiring the track. |
| `TRUST_PROXY_HOPS` | `0` | Set to `1` behind ngrok or a single HTTPS reverse proxy so client IPs and scheme are read from forwarded headers. |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Bind address and port for `python app.py`. |
| `SCHEDULER_INTERVAL_SECONDS` | `0.25` | How often the background room clock checks for track ends and the 6 AM boundary. |
| `METADATA_TIMEOUT_SECONDS` | `5` | Timeout for fetching YouTube title/channel/duration. |

## How the shared clock works

The server is the only authority on what plays next.

1. A track enters `queue_items` with its YouTube metadata, including duration.
2. `room_state` stores the current item, `starts_at_ms`, and a revision number. The end time is always `starts_at_ms + duration × 1000`. The API never accepts a “skip” or a client-supplied end time.
3. A background tick (plus every API call) advances the room when the server clock passes that end time. It picks the next item by ID, wraps to the first item after the last one, and schedules the next start `TRACK_START_DELAY_MS` in the future.
4. Browsers get state snapshots over `/api/events` (SSE) and calibrate their clock offset with round-trip `/api/state` requests. They preload the upcoming video, start it at the scheduled room time, join halfway through at the server-calculated position if late, and correct drift if they get more than 1.2 seconds away.
5. The server sends a second state nudge when a scheduled start time arrives, so a background tab does not depend only on throttled JavaScript timers. If SSE drops, the page falls back to polling and EventSource's automatic reconnect.
6. On the first tick at or after 6:00 AM in `QUEUE_TIMEZONE`, the whole queue is deleted and the room goes idle. `last_reset_at_ms` makes this idempotent, including catch-up after downtime.

The player is the official YouTube IFrame Player API. It is intentionally placed behind the artwork with no clickable controls. There are no skip/pause/seek/reorder endpoints. A browser that pauses is gently resumed by the sync loop.

### About YouTube playback

- **No YouTube Data API key is needed.** Title, channel, best available thumbnail, and duration come from YouTube's public web-player metadata, with an oEmbed availability check. If YouTube cannot be reached, adding fails with a retryable `503` rather than putting an unknown-duration track in the room.
- **Embedding restrictions are common for official music videos.** When the IFrame player reports an error (`101`, `150`, `100`, `2`, or `5`), the browser reports it. After two distinct listeners report it, or after eight seconds with a single listener, the room retires that track, moves to the next one and shows a toast. This is the only automatic “skip”; the user interface has no skip control.
- **YouTube ads can briefly interrupt sync.** Ads are controlled by YouTube and its video owners, not by this app. The page realigns the song after an interruption; for the cleanest experience prefer uploads whose owners allow embedding without ads.
- **Audio needs one tap per page load.** Browsers do not allow unmuted autoplay. The radio starts muted in sync, then the **Tap to listen live** button unmutes it without interrupting the room timing. Volume and mute are local to each screen.
- **Live streams and videos over `MAX_TRACK_SECONDS` are rejected** when they are added.

### Daily reset behaviour

At the reset boundary every queue item is removed (including the currently playing one), the room becomes idle, and the UI shows its empty state with a countdown to the next reset. Listeners get a “Fresh queue for a new day” notice. The first song added after reset starts within roughly two seconds.

If you need the queue to survive the reset, change `QUEUE_RESET_HOUR` or leave a note in the issue tracker — archiving the previous day's lineup is intentionally not included in this version.

## API reference

All request and response bodies are JSON. Add operations require `Content-Type: application/json`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | The radio UI, seeded with the current state. |
| `GET` | `/api/state` | Current queue, current item, server time, listeners, reset deadline. |
| `POST` | `/api/state` | Same snapshot, and records `{ "client_id": "…" }` as an active listener. |
| `GET` | `/api/events?client_id=…` | Server-sent `state` snapshots + clock/presence heartbeats. |
| `POST` | `/api/queue` | Add a song: `{ "name": "Kasun", "url": "https://youtu.be/…" }`. Returns `201` with the item and new state. |
| `POST` | `/api/player/report` | Report a YouTube player failure: `{ "item_id": 12, "client_id": "…", "error_code": 150 }`. |
| `GET` | `/api/health` | Lightweight liveness check: `{ "status": "ok", "queue_items": 3, "scheduler_running": true, … }`. |

Common error codes: `invalid_url`, `duplicate`, `queue_full`, `rate_limited`, `video_unavailable`, `metadata_unavailable`, `too_long`, `unsupported_media_type`, `invalid_json`, `http_error`, `server_error`.

Example:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5000/api/queue `
  -ContentType 'application/json' `
  -Body '{"name":"Kasun","url":"https://www.youtube.com/watch?v=jNQXAC9IVRw"}'
```

## Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite covers link parsing, name cleaning, metadata fallbacks, duplicate/queue/rate limits, the server clock, automatic advance and loop, the 6 AM reset boundary and downtime catch-up, restart persistence, listener expiry, player-error retiring, SSE opening, API error shapes, and the absence of skip/delete endpoints. It uses a fake clock and fake YouTube metadata, so it needs no network access.

The UI was also checked in real headless Chrome with two independent browser contexts: both joined the same 19-second track, it advanced automatically to the next one, both were within ~0.2 seconds of each other, the queue showed all three sharer names, no skip buttons existed, the mobile layout had no horizontal overflow, and a reloaded browser rejoined the current song in sync. Screenshots from that run are in [`docs/screenshots`](docs/screenshots).

## Project layout

```text
.
├── app.py                          # python app.py / gunicorn target (app:app)
├── boys_house_party/
│   ├── __init__.py                 # Flask app factory, config, error handlers
│   ├── db.py                       # SQLite schema + small migrations
│   ├── radio.py                    # queue, room clock, reset, presence, errors
│   ├── routes.py                   # HTML, JSON API, SSE stream
│   ├── scheduler.py                # background tick thread
│   ├── youtube.py                  # link parser + metadata lookup
│   ├── static/css/app.css          # dark warm UI, responsive layout
│   ├── static/js/app.js            # room client + YouTube sync player
│   ├── static/img/                 # favicon, social preview
│   └── templates/index.html
├── tests/                          # pytest suite
├── docs/screenshots/               # live UI captures
├── requirements.txt / requirements-dev.txt
├── .env.example
├── Procfile / Dockerfile
└── README.md
```

## Security and limits

- This is a public-by-URL room. Display names are typed by the sharer and are **not verified accounts**. Anyone who has the URL can add a song until the queue is full or the rate limit kicks in.
- No admin/moderation UI is included on purpose: the product promise is that nobody can skip. To remove the whole queue, use the daily reset or stop the app and clear its SQLite file.
- SQLite uses WAL mode and short `BEGIN IMMEDIATE` transactions; the SQL is parameterised and user-supplied titles/names are rendered with `textContent`, not HTML.
- The YouTube player is embedded from `youtube.com`; the room's HTML uses a same-origin frame policy, `nosniff`, a strict referrer policy, and no-store caching for HTML/API responses.
- Free ngrok reaches a server running on your machine. Keep that machine awake and online while the boys are listening. A public tunnel also means anyone with the URL can reach the room — share it only with the group.

## License

MIT © 2026 Ishan Vimukthi. See [LICENSE](LICENSE).

Made for the boys in the office. One room. One song. No skips.
