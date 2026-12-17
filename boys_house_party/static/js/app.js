/* Boys House Party — signed-in room client, YouTube sync player, chat and admin tools */
(() => {
  "use strict";

  const boot = window.__BHP_BOOT__ || {};
  let currentUser = boot.user || null;
  const STORAGE = { client: "bhp:client", volume: "bhp:volume" };
  const DEFAULT_VOLUME = 68;
  const SYNC_TOLERANCE_MS = 1200;
  const LAUNCH_EARLY_MS = 120;
  const YT_STATE = Object.freeze({
    UNSTARTED: -1,
    ENDED: 0,
    PLAYING: 1,
    PAUSED: 2,
    BUFFERING: 3,
    CUED: 5,
  });
  const AVATAR_HUES = [20, 37, 62, 148, 174, 202, 232, 264, 296, 330];
  const HEART_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M20.8 5.8a5.4 5.4 0 0 0-7.6 0L12 7l-1.2-1.2a5.4 5.4 0 0 0-7.6 7.6L12 22l8.8-8.6a5.4 5.4 0 0 0 0-7.6Z"/></svg>';
  const TRASH_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 7h16M9 7V4h6v3M6.5 7l.8 13h9.4l.8-13M10 11v5M14 11v5"/></svg>';

  const $ = (id) => document.getElementById(id);
  const dom = {
    onAirPill: $("on-air-pill"), onAirLabel: $("on-air-label"), listenerCount: $("listener-count"),
    userChip: $("user-chip"), userChipAvatar: $("user-chip-avatar"), userChipName: $("user-chip-name"), userChipRole: $("user-chip-role"),
    connectionBanner: $("connection-banner"),
    resetHourLabel: $("reset-hour-label"), resetHours: $("reset-hours"), resetMinutes: $("reset-minutes"), resetSeconds: $("reset-seconds"), queueFootnote: $("queue-footnote"),
    artStage: $("art-stage"), artFrame: $("art-frame"), artImg: $("now-art"), artEmpty: $("art-empty"), artBadge: $("art-badge"), artBadgeText: $("art-badge-text"), listenButton: $("listen-button"),
    nowTitle: $("now-title"), nowChannel: $("now-channel"), nowByline: $("now-byline"), nowAvatar: $("now-avatar"), nowSharer: $("now-sharer"),
    nowLikeButton: $("now-like-button"), nowLikeCount: $("now-like-count"),
    timeline: $("timeline-fill").parentElement.parentElement, timelineFill: $("timeline-fill"), timelineProgress: $("timeline-progress"), elapsed: $("elapsed"), duration: $("duration"),
    nowEq: $("now-eq"), syncPill: $("sync-pill"), syncText: $("sync-text"),
    volumeButton: $("volume-button"), volumeOnIcon: $("volume-on-icon"), volumeOffIcon: $("volume-off-icon"), volumeSlider: $("volume-slider"),
    addForm: $("add-form"), urlField: $("url-field"), urlInput: $("url-input"), urlError: $("url-error"), linkPreview: $("link-preview"), previewArt: $("preview-art"), formError: $("form-error"), addButton: $("add-button"),
    addButtonLabel: document.querySelector("#add-button .add-button-label"), shareAsName: $("share-as-name"),
    topProfilesList: $("top-profiles-list"), topProfilesEmpty: $("top-profiles-empty"), topSongsList: $("top-songs-list"), topSongsEmpty: $("top-songs-empty"),
    queueList: $("queue-list"), queueEmpty: $("queue-empty"), queueCount: $("queue-count"),
    adminBar: $("admin-bar"), adminSkipButton: $("admin-skip-button"), adminClearButton: $("admin-clear-button"),
    chatList: $("chat-list"), chatEmpty: $("chat-empty"), chatCard: document.querySelector(".chat-card"), chatForm: $("chat-form"), chatInput: $("chat-input"), chatSendButton: $("chat-send-button"), chatError: $("chat-error"),
    roomClock: $("room-clock"), toastRegion: $("toast-region"), liveStatus: $("live-status"),
    confirmDialog: $("confirm-dialog"), confirmTitle: $("confirm-title"), confirmMessage: $("confirm-message"), confirmOk: $("confirm-ok"), confirmCancel: $("confirm-cancel"), confirmClose: $("confirm-close"),
    accountDialog: $("account-dialog"), accountForm: $("account-form"), accountNameInput: $("account-name-input"), accountEmailInput: $("account-email-input"),
    accountCurrentPassword: $("account-current-password"), accountNewPassword: $("account-new-password"),
    accountNameError: $("account-name-error"), accountEmailError: $("account-email-error"), accountCurrentError: $("account-current-error"), accountNewError: $("account-new-error"),
    accountFormError: $("account-form-error"), accountSaveButton: $("account-save-button"), accountLogoutButton: $("account-logout-button"), accountCloseButton: $("account-close-button"),
  };

  // ------------------------------------------------------------------ helpers
  function safeGet(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  }
  function safeSet(key, value) {
    try { window.localStorage.setItem(key, String(value)); } catch { /* private mode */ }
  }
  function makeClientId() {
    const existing = safeGet(STORAGE.client);
    if (existing && /^[A-Za-z0-9_-]{8,64}$/.test(existing)) return existing;
    let id = "";
    if (window.crypto && typeof window.crypto.randomUUID === "function") id = window.crypto.randomUUID();
    else id = "c" + Math.random().toString(36).slice(2) + Date.now().toString(36);
    safeSet(STORAGE.client, id);
    return id;
  }
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const pad2 = (value) => String(Math.max(0, value)).padStart(2, "0");
  function formatClock(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    return hours > 0 ? `${hours}:${pad2(minutes)}:${pad2(secs)}` : `${minutes}:${pad2(secs)}`;
  }
  function formatHour(hour) {
    const safe = ((Number(hour) || 0) % 24 + 24) % 24;
    const display = safe % 12 === 0 ? 12 : safe % 12;
    return `${display}:00 ${safe < 12 ? "AM" : "PM"}`;
  }
  function timezoneLabel(timezone, longForm = false) {
    if (timezone === "Asia/Colombo") return longForm ? "Sri Lanka time (GMT+5:30)" : "Sri Lanka time";
    return String(timezone || "Asia/Colombo").split("/").pop().replace(/_/g, " ");
  }
  function hqDefaultUrl(youtubeId) {
    return `https://i.ytimg.com/vi/${encodeURIComponent(youtubeId)}/hqdefault.jpg`;
  }
  function initialsFor(name) {
    const cleaned = String(name || "").trim();
    if (!cleaned) return "?";
    const words = cleaned.split(/\s+/).filter(Boolean);
    if (words.length === 1) return Array.from(words[0]).slice(0, 2).join("").toUpperCase();
    return (Array.from(words[0])[0] + Array.from(words[1])[0]).toUpperCase();
  }
  function hueFor(name) {
    let hash = 0;
    for (const character of String(name || "")) hash = (hash * 31 + character.codePointAt(0)) >>> 0;
    return AVATAR_HUES[hash % AVATAR_HUES.length];
  }
  function setAvatar(element, name) {
    element.textContent = initialsFor(name);
    element.style.setProperty("--avatar-hue", String(hueFor(name)));
  }
  function formatChatTime(ms) {
    try {
      return new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(Number(ms)));
    } catch {
      return "";
    }
  }
  function extractYouTubeId(raw) {
    let text = String(raw || "").trim();
    if (!text || text.length > 2048) return null;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = "https://" + text;
    let url;
    try { url = new URL(text); } catch { return null; }
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    const host = url.hostname.toLowerCase().replace(/\.$/, "");
    const allowed = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"]);
    if (!allowed.has(host)) return null;
    let candidate = "";
    const path = url.pathname || "/";
    if (host === "youtu.be" || host === "www.youtu.be") {
      const segments = path.split("/").filter(Boolean);
      candidate = segments.length === 1 ? segments[0] : "";
    } else if (path.replace(/\/+$/, "") === "/watch") {
      candidate = url.searchParams.get("v") || "";
    } else {
      const match = path.match(/^\/(?:shorts|embed|live|v)\/([^/]+)\/?$/);
      candidate = match ? match[1] : "";
    }
    return /^[A-Za-z0-9_-]{11}$/.test(candidate) ? candidate : null;
  }

  class ApiError extends Error {
    constructor(message, status = 0, payload = {}) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.payload = payload;
    }
  }

  async function api(path, options = {}) {
    let response;
    try {
      response = await fetch(path, {
        ...options,
        headers: { Accept: "application/json", ...(options.headers || {}) },
      });
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw new ApiError("Could not reach the room. Check your connection and try again.", 0, { code: "network" });
    }
    let payload = null;
    try { payload = await response.json(); } catch { payload = null; }
    if (response.status === 401) {
      window.location.assign("/");
      throw new ApiError((payload && payload.error) || "Please log in again.", 401, payload || {});
    }
    if (!response.ok) {
      throw new ApiError((payload && payload.error) || "The radio hit a wrong note. Please try again.", response.status, payload || {});
    }
    return payload;
  }

  function isAdmin() {
    return Boolean(currentUser && currentUser.role === "admin");
  }

  // ------------------------------------------------------------------- state
  const clientId = makeClientId();
  const savedVolumeValue = safeGet(STORAGE.volume);
  const savedVolumeNumber = savedVolumeValue === null ? NaN : Number(savedVolumeValue);
  const initialVolume = Number.isFinite(savedVolumeNumber) && savedVolumeNumber >= 0 && savedVolumeNumber <= 100 ? Math.round(savedVolumeNumber) : DEFAULT_VOLUME;

  const sync = {
    player: null, playerReady: false, playerFailed: false, apiPromise: null, playerRetryTimer: null,
    cycleKey: null, handledItemId: null, handledVideoId: null, cued: false, started: false, startedAt: 0,
    seeking: false, seekingAt: 0, lastPlayNudgeAt: 0, lastBufferNudgeAt: 0,
    error: false, errorCycleKey: null, errorCode: null, driftMs: null,
    soundOn: false, volume: initialVolume,
  };
  const clock = { offsetMs: 0, samples: [] };
  const serverNow = () => Date.now() + clock.offsetMs;
  const cycleKeyOf = (cur) => `${cur.item.id}:${cur.starts_at_ms}`;

  let room = boot.state && Array.isArray(boot.state.queue) ? boot.state : null;
  if (room && Number.isFinite(Number(room.server_time_ms))) clock.offsetMs = Number(room.server_time_ms) - Date.now();

  let online = true;
  let sseConnected = false;
  let eventSource = null;
  let eventReconnectTimer = null;
  let pollInFlight = false;
  let lastPollAt = 0;
  let isSubmitting = false;
  let likeInFlight = new Set();
  let chatInFlight = false;
  let adminInFlight = false;
  let confirmResolver = null;
  let lastCurrentSig = "";
  let lastQueueSig = "";
  let lastQueueCurrentId = null;
  let lastProfilesSig = "";
  let lastSongsSig = "";
  let lastChatSig = "";
  let lastStaticKey = "";
  let artLoadToken = 0;
  let lastResetPollAt = 0;
  let lastLocalClockSecond = -1;
  let lastAnnouncedCycleKey = null;
  let lastNoticeId = 0;
  let chatForceScroll = false;
  let soonTimer = null;

  function currentOf() {
    if (!room || !room.current) return null;
    const cur = room.current;
    if (!cur.item || !Number.isFinite(Number(cur.starts_at_ms))) return null;
    return cur;
  }
  function isErrorForCurrent(cur) {
    return Boolean(cur && sync.error && sync.errorCycleKey === cycleKeyOf(cur));
  }
  function isAudible() {
    return sync.soundOn && sync.volume > 0;
  }

  // ------------------------------------------------------------ DOM rendering
  function setOnline(next) {
    if (online === next) return;
    online = next;
    if (dom.connectionBanner) dom.connectionBanner.hidden = next;
    updateLiveUi();
  }

  function recordClockOffset(sample) {
    if (!Number.isFinite(sample)) return;
    clock.samples.push(sample);
    if (clock.samples.length > 9) clock.samples.shift();
    const sorted = [...clock.samples].sort((a, b) => a - b);
    clock.offsetMs = sorted[Math.floor(sorted.length / 2)];
  }
  function addRttClockSample(serverTimeMs, sentAt, receivedAt) {
    recordClockOffset(Number(serverTimeMs) + (receivedAt - sentAt) / 2 - receivedAt);
  }
  function addPushClockSample(serverTimeMs, receivedAt) {
    recordClockOffset(Number(serverTimeMs) - receivedAt);
  }

  function setArt(item) {
    const token = ++artLoadToken;
    dom.artFrame.classList.add("has-art");
    dom.artImg.classList.remove("is-broken");
    let triedFallback = false;
    dom.artImg.onerror = () => {
      if (token !== artLoadToken) return;
      if (!triedFallback) {
        triedFallback = true;
        dom.artImg.src = hqDefaultUrl(item.youtube_id);
      } else {
        dom.artFrame.classList.remove("has-art");
        dom.artImg.classList.add("is-broken");
      }
    };
    dom.artImg.src = item.thumbnail_url || hqDefaultUrl(item.youtube_id);
  }
  function clearArt() {
    artLoadToken += 1;
    dom.artImg.onerror = null;
    dom.artImg.removeAttribute("src");
    dom.artImg.classList.remove("is-broken");
    dom.artFrame.classList.remove("has-art");
  }
  function attachThumbFallback(image, item) {
    let triedFallback = false;
    image.onerror = () => {
      if (!triedFallback) {
        triedFallback = true;
        image.src = hqDefaultUrl(item.youtube_id);
      } else image.onerror = null;
    };
    image.src = item.thumbnail_url || hqDefaultUrl(item.youtube_id);
  }

  function renderUserUi() {
    if (!currentUser) return;
    setAvatar(dom.userChipAvatar, currentUser.display_name);
    dom.userChipName.textContent = currentUser.display_name;
    dom.userChipRole.textContent = isAdmin() ? "ADMIN" : "USER";
    dom.userChip.setAttribute("aria-label", `Account settings for ${currentUser.display_name}`);
    dom.shareAsName.textContent = currentUser.display_name;
    dom.adminBar.hidden = !isAdmin();
  }

  function renderStaticLabels() {
    if (!room) return;
    const key = `${room.reset_hour}|${room.timezone}|${room.queue_limit}`;
    if (key === lastStaticKey) return;
    lastStaticKey = key;
    const hour = formatHour(room.reset_hour);
    if (dom.resetHourLabel) dom.resetHourLabel.textContent = `${hour}.`;
    if (dom.queueFootnote) dom.queueFootnote.textContent = `Fresh queue every day at ${hour} · ${timezoneLabel(room.timezone)}`;
  }

  function renderCurrent() {
    const cur = currentOf();
    const item = cur ? cur.item : null;
    const sig = item ? `${cur.item.id}|${cur.starts_at_ms}|${item.title}|${item.channel}|${item.shared_by}|${item.youtube_id}|${item.thumbnail_url}` : "empty";
    if (sig === lastCurrentSig) return;
    lastCurrentSig = sig;
    if (!item) {
      dom.nowTitle.textContent = "The room is quiet… for now.";
      dom.nowChannel.textContent = "Add a YouTube link and kick things off.";
      dom.nowByline.hidden = true;
      dom.artBadge.hidden = true;
      clearArt();
      document.title = "Boys House Party — Your shared office radio";
      dom.liveStatus.textContent = "The queue is empty.";
      lastAnnouncedCycleKey = null;
      return;
    }
    dom.nowTitle.textContent = item.title;
    dom.nowTitle.title = item.title;
    dom.nowChannel.textContent = item.channel || "YouTube";
    dom.nowChannel.title = item.channel || "YouTube";
    dom.nowSharer.textContent = item.shared_by;
    setAvatar(dom.nowAvatar, item.shared_by);
    dom.nowByline.hidden = false;
    dom.artBadge.hidden = false;
    setArt(item);
    document.title = `${item.title} · Boys House Party`;
    const key = cycleKeyOf(cur);
    if (key !== lastAnnouncedCycleKey) {
      lastAnnouncedCycleKey = key;
      const lead = serverNow() < Number(cur.starts_at_ms) ? "Up next" : "Now playing";
      dom.liveStatus.textContent = `${lead}: ${item.title}. Shared by ${item.shared_by}.`;
    }
  }

  function updateNowLike() {
    const cur = currentOf();
    const item = cur ? cur.item : null;
    if (!item) {
      dom.nowLikeButton.hidden = true;
      return;
    }
    dom.nowLikeButton.hidden = false;
    dom.nowLikeButton.classList.toggle("is-liked", Boolean(item.liked));
    dom.nowLikeButton.setAttribute("aria-pressed", item.liked ? "true" : "false");
    dom.nowLikeButton.setAttribute("aria-label", item.liked ? `Unlike ${item.title}` : `Like ${item.title}`);
    dom.nowLikeCount.textContent = String(item.like_count || 0);
  }

  function makeLikeButton(item) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "like-button" + (item.liked ? " is-liked" : "");
    button.dataset.likeId = item.youtube_id;
    button.setAttribute("aria-pressed", item.liked ? "true" : "false");
    button.setAttribute("aria-label", item.liked ? `Unlike ${item.title}` : `Like ${item.title}`);
    button.title = item.liked ? "Unlike this song" : "Like this song";
    button.innerHTML = HEART_SVG + "<span></span>";
    button.querySelector("span").textContent = String(item.like_count || 0);
    return button;
  }

  function buildQueueRow(item, index, isCurrent) {
    const row = document.createElement("li");
    row.className = "queue-item" + (isCurrent ? " is-current" : "");
    row.dataset.itemId = String(item.id);
    row.dataset.youtubeId = item.youtube_id;
    if (isCurrent) row.setAttribute("aria-current", "true");
    row.style.animationDelay = `${Math.min(index * 18, 180)}ms`;

    const number = document.createElement("span");
    number.className = "queue-index";
    number.setAttribute("aria-hidden", "true");
    number.textContent = pad2(index + 1);

    const thumb = document.createElement("div");
    thumb.className = "queue-thumb";
    const image = document.createElement("img");
    image.alt = "";
    image.loading = "lazy";
    image.decoding = "async";
    attachThumbFallback(image, item);
    thumb.append(image);

    const copy = document.createElement("div");
    copy.className = "queue-copy";
    const titleLine = document.createElement("div");
    titleLine.className = "queue-title-line";
    const title = document.createElement("h3");
    title.className = "queue-title";
    title.textContent = item.title;
    title.title = item.title;
    const liveTag = document.createElement("span");
    liveTag.className = "queue-live-tag";
    liveTag.textContent = "On air";
    liveTag.hidden = !isCurrent;
    titleLine.append(title, liveTag);
    const meta = document.createElement("p");
    meta.className = "queue-meta";
    const channel = document.createElement("span");
    channel.className = "queue-channel";
    channel.textContent = item.channel || "YouTube";
    const dot = document.createElement("span");
    dot.className = "queue-dot";
    dot.setAttribute("aria-hidden", "true");
    dot.textContent = "·";
    const length = document.createElement("span");
    length.className = "queue-duration";
    length.textContent = formatClock(item.duration_seconds);
    meta.append(channel, dot, length);
    const sharer = document.createElement("p");
    sharer.className = "queue-sharer";
    const avatar = document.createElement("span");
    avatar.className = "mini-avatar";
    avatar.setAttribute("aria-hidden", "true");
    setAvatar(avatar, item.shared_by);
    const sharerText = document.createElement("span");
    sharerText.append("Shared by ");
    const strong = document.createElement("strong");
    strong.textContent = item.shared_by;
    sharerText.append(strong);
    sharer.append(avatar, sharerText);
    copy.append(titleLine, meta, sharer);

    const actions = document.createElement("div");
    actions.className = "queue-actions";
    actions.append(makeLikeButton(item));
    if (isAdmin()) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "row-delete-button";
      remove.dataset.adminDelete = String(item.id);
      remove.setAttribute("aria-label", `Remove ${item.title} from the queue`);
      remove.title = "Remove from the queue";
      remove.innerHTML = TRASH_SVG;
      actions.append(remove);
    }
    row.append(number, thumb, copy, actions);
    return row;
  }

  function renderQueue() {
    if (!room) return;
    const currentId = currentOf() ? currentOf().item.id : null;
    const sig = JSON.stringify([
      isAdmin(), currentId,
      room.queue.map((item) => [item.id, item.title, item.channel, item.shared_by, item.duration_seconds, item.youtube_id, item.thumbnail_url, item.like_count || 0, Boolean(item.liked)]),
    ]);
    if (sig === lastQueueSig) return;
    lastQueueSig = sig;
    const previousScrollTop = dom.queueList.scrollTop;
    const previousCurrentId = lastQueueCurrentId;
    lastQueueCurrentId = currentId;
    const fragment = document.createDocumentFragment();
    room.queue.forEach((item, index) => fragment.append(buildQueueRow(item, index, item.id === currentId)));
    dom.queueList.replaceChildren(fragment);
    dom.queueList.hidden = room.queue.length === 0;
    dom.queueEmpty.hidden = room.queue.length !== 0;
    dom.queueCount.textContent = String(room.queue.length);
    dom.queueList.scrollTop = previousScrollTop;
    if (currentId !== previousCurrentId && currentId !== null) {
      window.requestAnimationFrame(() => {
        const row = dom.queueList.querySelector(".queue-item.is-current");
        if (!row) return;
        if (dom.queueList.scrollHeight > dom.queueList.clientHeight) {
          dom.queueList.scrollTop = Math.max(0, row.offsetTop - dom.queueList.offsetTop - (dom.queueList.clientHeight - row.offsetHeight) / 2);
        }
      });
    }
  }

  function renderProfiles() {
    if (!room) return;
    const profiles = Array.isArray(room.top_profiles) ? room.top_profiles : [];
    const sig = JSON.stringify(profiles);
    if (sig === lastProfilesSig) return;
    lastProfilesSig = sig;
    dom.topProfilesList.replaceChildren();
    profiles.forEach((entry, index) => {
      const row = document.createElement("li");
      row.className = "board-row";
      const rank = document.createElement("span");
      rank.className = "board-rank";
      rank.textContent = `#${index + 1}`;
      const avatar = document.createElement("span");
      avatar.className = "mini-avatar board-avatar";
      avatar.setAttribute("aria-hidden", "true");
      setAvatar(avatar, entry.name);
      const name = document.createElement("span");
      name.className = "board-name";
      name.textContent = entry.name;
      name.title = entry.name;
      const likes = document.createElement("span");
      likes.className = "board-likes";
      likes.textContent = `${Number(entry.likes) || 0} ${Number(entry.likes) === 1 ? "Like" : "Likes"}`;
      row.append(rank, avatar, name, likes);
      dom.topProfilesList.append(row);
    });
    dom.topProfilesList.hidden = profiles.length === 0;
    dom.topProfilesEmpty.hidden = profiles.length !== 0;
  }

  function renderSongs() {
    if (!room) return;
    const songs = Array.isArray(room.top_songs) ? room.top_songs : [];
    const sig = JSON.stringify(songs);
    if (sig === lastSongsSig) return;
    lastSongsSig = sig;
    dom.topSongsList.replaceChildren();
    songs.forEach((entry, index) => {
      const row = document.createElement("li");
      row.className = "board-row board-song-row";
      const rank = document.createElement("span");
      rank.className = "board-rank";
      rank.textContent = `#${index + 1}`;
      const thumb = document.createElement("span");
      thumb.className = "board-thumb";
      const image = document.createElement("img");
      image.alt = "";
      image.loading = "lazy";
      image.decoding = "async";
      attachThumbFallback(image, entry);
      thumb.append(image);
      const name = document.createElement("span");
      name.className = "board-name";
      name.textContent = entry.title;
      name.title = entry.title;
      const likes = document.createElement("span");
      likes.className = "board-likes";
      likes.textContent = `${Number(entry.likes) || 0} ${Number(entry.likes) === 1 ? "Like" : "Likes"}`;
      row.append(rank, thumb, name, likes);
      dom.topSongsList.append(row);
    });
    dom.topSongsList.hidden = songs.length === 0;
    dom.topSongsEmpty.hidden = songs.length !== 0;
  }

  function renderChat() {
    if (!room) return;
    const chat = Array.isArray(room.chat) ? room.chat : [];
    const sig = JSON.stringify(chat.map((message) => [message.id, message.display_name, message.body, message.created_at_ms]));
    if (sig === lastChatSig) return;
    const list = dom.chatList;
    const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 90;
    const hadMessages = list.childElementCount > 0;
    lastChatSig = sig;
    const fragment = document.createDocumentFragment();
    chat.forEach((message) => {
      const item = document.createElement("div");
      item.className = "chat-item";
      const avatar = document.createElement("span");
      avatar.className = "mini-avatar chat-avatar";
      avatar.setAttribute("aria-hidden", "true");
      setAvatar(avatar, message.display_name);
      const body = document.createElement("div");
      body.className = "chat-body";
      const meta = document.createElement("div");
      meta.className = "chat-meta";
      const name = document.createElement("strong");
      name.textContent = message.display_name;
      const time = document.createElement("time");
      time.textContent = formatChatTime(message.created_at_ms);
      meta.append(name, time);
      const text = document.createElement("p");
      text.className = "chat-text";
      text.textContent = message.body;
      body.append(meta, text);
      item.append(avatar, body);
      fragment.append(item);
    });
    list.replaceChildren(fragment);
    list.hidden = chat.length === 0;
    dom.chatEmpty.hidden = chat.length !== 0;
    if (chat.length && (chatForceScroll || nearBottom || !hadMessages)) list.scrollTop = list.scrollHeight;
    chatForceScroll = false;
  }

  function renderAll() {
    renderStaticLabels();
    renderUserUi();
    renderCurrent();
    renderQueue();
    renderProfiles();
    renderSongs();
    renderChat();
    updateLocalClock();
    reconcilePlayer();
    updateLiveUi();
  }

  function applyState(next, source = "event") {
    if (!next || !Array.isArray(next.queue)) return;
    room = next;
    renderAll();
    handleNotice();
  }

  function renderHeader() {
    if (!room) return;
    dom.listenerCount.textContent = String(Math.max(0, Number(room.listeners) || 0));
  }

  function updateVolumeUi() {
    const audible = isAudible();
    dom.volumeOnIcon.hidden = !audible;
    dom.volumeOffIcon.hidden = audible;
    dom.volumeSlider.value = String(sync.volume);
    dom.volumeSlider.style.setProperty("--fill", `${sync.volume}%`);
    dom.volumeSlider.setAttribute("aria-valuetext", `${sync.volume} percent`);
    dom.volumeButton.setAttribute("aria-label", audible ? "Mute sound" : "Unmute sound");
  }

  function getPlayerState() {
    if (!sync.playerReady || !sync.player) return null;
    try { return sync.player.getPlayerState(); } catch { return null; }
  }
  function getPlayerTime() {
    if (!sync.playerReady || !sync.player) return null;
    try {
      const time = Number(sync.player.getCurrentTime());
      return Number.isFinite(time) ? time : null;
    } catch { return null; }
  }

  function getSyncStatus(now) {
    if (!online) return { kind: "warn", text: "Reconnecting to the room…" };
    const cur = currentOf();
    if (!cur) return { kind: "idle", text: "Waiting for the first track" };
    if (isErrorForCurrent(cur)) return { kind: "warn", text: "Track won’t play — tuning the next one…" };
    if (!sync.playerReady) return { kind: "idle", text: "Tuning in the player…" };
    if (now < Number(cur.starts_at_ms) - LAUNCH_EARLY_MS) return { kind: "idle", text: "Next track is warming up…" };
    if (sync.cycleKey !== cycleKeyOf(cur)) return { kind: "idle", text: "Syncing with the room…" };
    if (!sync.started) return { kind: "idle", text: "Starting this one now…" };
    const playerState = getPlayerState();
    if (playerState === YT_STATE.PLAYING) {
      if (Math.abs(sync.driftMs ?? 0) <= SYNC_TOLERANCE_MS) return { kind: "good", text: isAudible() ? "In sync with the room" : "In sync · tap for sound" };
      return { kind: "warn", text: "Catching up to the room…" };
    }
    if (playerState === YT_STATE.BUFFERING) return { kind: "warn", text: "Buffering…" };
    if (playerState === YT_STATE.ENDED) return { kind: "warn", text: "Next track is on its way…" };
    if (playerState === YT_STATE.PAUSED || playerState === YT_STATE.CUED || playerState === YT_STATE.UNSTARTED) return { kind: "idle", text: "Starting playback…" };
    return { kind: "idle", text: "Locked to the room clock" };
  }

  function updateLiveUi() {
    if (!room) return;
    const cur = currentOf();
    const now = serverNow();
    const hasCurrent = Boolean(cur);
    const playing = Boolean(cur && now >= Number(cur.starts_at_ms) && !isErrorForCurrent(cur));
    const tuning = Boolean(cur && now < Number(cur.starts_at_ms));
    dom.onAirPill.classList.toggle("is-live", hasCurrent);
    dom.onAirLabel.textContent = hasCurrent ? "ON AIR" : "STANDBY";
    dom.listenerCount.textContent = String(Math.max(0, Number(room.listeners) || 0));
    dom.artStage.classList.toggle("is-playing", playing);
    dom.nowEq.classList.toggle("is-playing", playing);
    if (cur) {
      dom.artBadge.hidden = false;
      dom.artBadge.classList.toggle("is-tuning", tuning);
      dom.artBadgeText.textContent = tuning ? "TUNING IN" : "NOW PLAYING";
      const start = Number(cur.starts_at_ms);
      const end = Number(cur.ends_at_ms);
      const lengthMs = Math.max(1, end - start);
      const elapsedMs = clamp(now - start, 0, lengthMs);
      const percent = clamp((elapsedMs / lengthMs) * 100, 0, 100);
      dom.timeline.classList.remove("is-idle");
      dom.timelineFill.style.width = `${percent.toFixed(2)}%`;
      dom.elapsed.textContent = formatClock(elapsedMs / 1000);
      dom.duration.textContent = formatClock(lengthMs / 1000);
      dom.timelineProgress.setAttribute("aria-valuenow", String(Math.round(percent)));
      dom.timelineProgress.setAttribute("aria-valuetext", `${formatClock(elapsedMs / 1000)} of ${formatClock(lengthMs / 1000)}`);
    } else {
      dom.artBadge.hidden = true;
      dom.timeline.classList.add("is-idle");
      dom.timelineFill.style.width = "0%";
      dom.elapsed.textContent = "0:00";
      dom.duration.textContent = "--:--";
      dom.timelineProgress.setAttribute("aria-valuenow", "0");
      dom.timelineProgress.setAttribute("aria-valuetext", "No track playing");
    }
    dom.listenButton.hidden = !cur || isAudible() || isErrorForCurrent(cur);
    updateVolumeUi();
    updateNowLike();
    const status = getSyncStatus(now);
    dom.syncPill.className = `sync-pill is-${status.kind}`;
    dom.syncText.textContent = status.text;
    const remainingMs = Math.max(0, Number(room.next_reset_at_ms) - now);
    const totalSeconds = Math.floor(remainingMs / 1000);
    dom.resetHours.textContent = pad2(Math.floor(totalSeconds / 3600));
    dom.resetMinutes.textContent = pad2(Math.floor((totalSeconds % 3600) / 60));
    dom.resetSeconds.textContent = pad2(totalSeconds % 60);
    if (remainingMs <= 0 && Date.now() - lastResetPollAt > 1000) {
      lastResetPollAt = Date.now();
      pollState();
    }
    if (isAdmin()) {
      dom.adminBar.hidden = false;
      dom.adminSkipButton.disabled = !hasCurrent || adminInFlight;
      dom.adminClearButton.disabled = adminInFlight || room.queue.length === 0;
    }
    updateChatSendState();
  }

  function updateLocalClock(force = false) {
    if (!room) return;
    const second = Math.floor(Date.now() / 1000);
    if (!force && second === lastLocalClockSecond) return;
    lastLocalClockSecond = second;
    const timeZone = room.timezone || "Asia/Colombo";
    let time = "--:--";
    try {
      time = new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date());
    } catch {
      time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    }
    const city = String(timeZone).split("/").pop().replace(/_/g, " ");
    dom.roomClock.textContent = `${city} · ${time}`;
  }

  function handleNotice() {
    const notice = room && room.notice;
    if (!notice || !notice.id || notice.id === lastNoticeId) return;
    lastNoticeId = notice.id;
    if (serverNow() - Number(notice.at_ms || 0) > 20000) return;
    showToast(notice.text, notice.kind === "error" ? "error" : "success");
  }

  function showToast(message, kind = "success") {
    const toast = document.createElement("div");
    toast.className = "toast" + (kind === "error" ? " is-error" : "");
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    const icon = document.createElement("span");
    icon.className = "toast-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = kind === "error"
      ? '<svg viewBox="0 0 24 24"><path d="M12 7v6M12 17h.01"/></svg>'
      : '<svg viewBox="0 0 24 24"><path d="m5 12.5 4.3 4.3L19 7"/></svg>';
    const copy = document.createElement("span");
    copy.textContent = message;
    toast.append(icon, copy);
    dom.toastRegion.append(toast);
    while (dom.toastRegion.children.length > 3) dom.toastRegion.firstElementChild.remove();
    window.setTimeout(() => {
      toast.classList.add("is-leaving");
      window.setTimeout(() => toast.remove(), 320);
    }, 4400);
  }

  // -------------------------------------------------------------- server sync
  async function pollState() {
    if (pollInFlight) return;
    pollInFlight = true;
    lastPollAt = Date.now();
    const sentAt = Date.now();
    try {
      const data = await api("/api/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_id: clientId }),
      });
      addRttClockSample(data.server_time_ms, sentAt, Date.now());
      setOnline(true);
      applyState(data, "poll");
    } catch (error) {
      if (!error || error.name !== "AbortError") {
        if (!(error instanceof ApiError) || error.status === 0 || error.status >= 500) setOnline(false);
      }
    } finally {
      pollInFlight = false;
    }
  }

  function requestStateSoon(delay = 250) {
    if (soonTimer) return;
    soonTimer = window.setTimeout(() => {
      soonTimer = null;
      if (pollInFlight) requestStateSoon(350);
      else pollState();
    }, delay);
  }

  function connectEventStream() {
    if (!("EventSource" in window)) return;
    if (eventReconnectTimer) {
      window.clearTimeout(eventReconnectTimer);
      eventReconnectTimer = null;
    }
    if (eventSource) { try { eventSource.close(); } catch { /* closed */ } }
    let source;
    try { source = new EventSource(`/api/events?client_id=${encodeURIComponent(clientId)}`); }
    catch { sseConnected = false; return; }
    eventSource = source;
    source.onopen = () => {
      if (eventSource !== source) return;
      sseConnected = true;
      updateLiveUi();
    };
    source.addEventListener("state", (event) => {
      if (eventSource !== source) return;
      let data;
      try { data = JSON.parse(event.data); } catch { return; }
      sseConnected = true;
      addPushClockSample(data.server_time_ms, Date.now());
      setOnline(true);
      applyState(data, "events");
    });
    source.onerror = () => {
      if (eventSource !== source) return;
      sseConnected = false;
      updateLiveUi();
      requestStateSoon(100);
      if (source.readyState === 2) {
        try { source.close(); } catch { /* ignore */ }
        if (eventSource === source) eventSource = null;
        if (!eventReconnectTimer) {
          eventReconnectTimer = window.setTimeout(() => {
            eventReconnectTimer = null;
            connectEventStream();
          }, 4000);
        }
      }
    };
  }

  function pollTick() {
    if (pollInFlight) return;
    if (!sseConnected || Date.now() - lastPollAt > 12000) pollState();
  }

  // ------------------------------------------------------------- YouTube player
  function applyAudioState() {
    if (!sync.playerReady || !sync.player) return;
    try {
      sync.player.setVolume(sync.volume);
      if (isAudible()) sync.player.unMute();
      else sync.player.mute();
    } catch { /* retry on next state */ }
  }

  function joinAudio() {
    sync.soundOn = true;
    if (sync.volume <= 0) {
      sync.volume = DEFAULT_VOLUME;
      safeSet(STORAGE.volume, sync.volume);
    }
    applyAudioState();
    const cur = currentOf();
    const playerState = getPlayerState();
    if (cur && sync.playerReady && sync.cycleKey === cycleKeyOf(cur) && sync.started && nowInPlayWindow(cur) && playerState !== YT_STATE.PLAYING && playerState !== YT_STATE.BUFFERING) {
      try { sync.player.playVideo(); } catch { /* reconcilePlayer retries */ }
    }
    updateLiveUi();
  }

  function toggleMute() {
    if (isAudible()) {
      sync.soundOn = false;
      applyAudioState();
      updateLiveUi();
    } else joinAudio();
  }

  function nowInPlayWindow(cur) {
    const now = serverNow();
    return now >= Number(cur.starts_at_ms) - LAUNCH_EARLY_MS && now < Number(cur.ends_at_ms) - 150;
  }

  function applyPlayerEventState(event) {
    const cur = currentOf();
    if (event.data === YT_STATE.PLAYING && cur && sync.cycleKey === cycleKeyOf(cur) && sync.started) {
      const actual = getPlayerTime();
      if (actual !== null) {
        const expected = Math.max(0, (serverNow() - Number(cur.starts_at_ms)) / 1000);
        sync.driftMs = Math.round((actual - expected) * 1000);
      }
    }
    if (event.data === YT_STATE.ENDED) requestStateSoon(350);
    if (event.data === YT_STATE.PLAYING || event.data === YT_STATE.BUFFERING) setOnline(true);
    updateLiveUi();
  }

  async function reportPlayerError(itemId, errorCode) {
    try {
      const data = await api("/api/player/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: itemId, client_id: clientId, error_code: errorCode }),
      });
      addPushClockSample(data.server_time_ms, Date.now());
      setOnline(true);
      applyState(data, "report");
    } catch { requestStateSoon(1200); }
  }

  function applyPlayerError(errorCode) {
    const cur = currentOf();
    if (!cur) return;
    let errorVideoId = "";
    try { errorVideoId = sync.player.getVideoData().video_id || ""; } catch { errorVideoId = ""; }
    if (errorVideoId && errorVideoId !== cur.item.youtube_id) return;
    const key = cycleKeyOf(cur);
    if (sync.error && sync.errorCycleKey === key && sync.errorCode === errorCode) return;
    sync.error = true;
    sync.errorCycleKey = key;
    sync.errorCode = errorCode;
    sync.driftMs = null;
    updateLiveUi();
    reportPlayerError(cur.item.id, errorCode);
  }

  function schedulePlayerRetry() {
    if (sync.playerRetryTimer) return;
    sync.playerRetryTimer = window.setTimeout(() => {
      sync.playerRetryTimer = null;
      loadPlayerApi();
    }, 8000);
  }

  function createPlayer() {
    if (sync.player) return;
    if (!(window.YT && typeof window.YT.Player === "function")) return;
    try {
      sync.player = new window.YT.Player("youtube-player", {
        width: "100%",
        height: "100%",
        playerVars: {
          autoplay: 0, controls: 0, disablekb: 1, enablejsapi: 1, fs: 0,
          iv_load_policy: 3, modestbranding: 1, playsinline: 1, rel: 0, mute: 1,
          origin: window.location.origin,
        },
        events: {
          onReady: () => {
            sync.playerReady = true;
            sync.playerFailed = false;
            try {
              sync.player.setVolume(sync.volume);
              if (isAudible()) sync.player.unMute();
              else sync.player.mute();
            } catch { /* ignore */ }
            reconcilePlayer();
            updateLiveUi();
          },
          onStateChange: applyPlayerEventState,
          onError: (event) => applyPlayerError(event.data),
        },
      });
    } catch {
      sync.player = null;
      sync.playerFailed = true;
      schedulePlayerRetry();
    }
  }

  function loadPlayerApi() {
    if (window.YT && window.YT.Player) { createPlayer(); return; }
    if (sync.apiPromise) return sync.apiPromise;
    sync.playerFailed = false;
    sync.apiPromise = new Promise((resolve, reject) => {
      let settled = false;
      const previousCallback = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = function onApiReady() {
        if (typeof previousCallback === "function") {
          try { previousCallback(); } catch { /* ignore */ }
        }
        if (settled) return;
        settled = true;
        resolve();
      };
      const script = document.createElement("script");
      script.src = "https://www.youtube.com/iframe_api";
      script.async = true;
      script.onerror = () => {
        if (settled) return;
        settled = true;
        reject(new Error("YouTube IFrame API failed to load."));
      };
      document.head.appendChild(script);
      window.setTimeout(() => {
        if (settled) return;
        settled = true;
        reject(new Error("YouTube IFrame API timed out."));
      }, 15000);
    }).then(() => { if (!sync.player) createPlayer(); }).catch(() => {
      sync.playerFailed = true;
      sync.playerReady = false;
      schedulePlayerRetry();
      updateLiveUi();
    });
    return sync.apiPromise;
  }

  function stopHandledCycle() {
    if (sync.playerReady && sync.player && sync.cycleKey !== null) {
      try { sync.player.stopVideo(); } catch { /* ignore */ }
    }
    sync.cycleKey = null;
    sync.handledItemId = null;
    sync.handledVideoId = null;
    sync.cued = false;
    sync.started = false;
    sync.startedAt = 0;
    sync.seeking = false;
    sync.seekingAt = 0;
    sync.error = false;
    sync.errorCycleKey = null;
    sync.errorCode = null;
    sync.driftMs = null;
    sync.lastPlayNudgeAt = 0;
    sync.lastBufferNudgeAt = 0;
  }

  function cueCurrent(cur) {
    try {
      sync.player.cueVideoById({ videoId: cur.item.youtube_id, startSeconds: 0 });
      sync.cued = true;
    } catch { sync.cued = false; }
  }

  function launchCurrent(cur, now) {
    const startedAt = Number(cur.starts_at_ms);
    const endsAt = Number(cur.ends_at_ms);
    if (now >= endsAt - 220) return;
    const elapsed = Math.max(0, (now - startedAt) / 1000 + 0.12);
    if (elapsed >= Number(cur.item.duration_seconds) - 0.4) return;
    try {
      sync.player.loadVideoById({ videoId: cur.item.youtube_id, startSeconds: elapsed });
      sync.started = true;
      sync.startedAt = now;
      sync.cued = true;
      sync.seeking = false;
      sync.seekingAt = 0;
      sync.lastPlayNudgeAt = now;
      sync.lastBufferNudgeAt = 0;
      sync.driftMs = null;
      applyAudioState();
    } catch { sync.started = false; }
  }

  function reconcilePlayer() {
    if (!sync.playerReady || !sync.player) return;
    const cur = currentOf();
    const now = serverNow();
    if (!cur) {
      if (sync.cycleKey !== null) { stopHandledCycle(); updateLiveUi(); }
      return;
    }
    const key = cycleKeyOf(cur);
    if (sync.cycleKey !== key) {
      const previousWasHandled = sync.cycleKey !== null;
      try { if (previousWasHandled) sync.player.stopVideo(); } catch { /* ignore */ }
      stopHandledCycle();
      sync.cycleKey = key;
      sync.handledItemId = cur.item.id;
      sync.handledVideoId = cur.item.youtube_id;
      sync.driftMs = null;
      if (now < Number(cur.starts_at_ms) - LAUNCH_EARLY_MS) cueCurrent(cur);
      else launchCurrent(cur, now);
      updateLiveUi();
      return;
    }
    if (isErrorForCurrent(cur)) return;
    if (!sync.started) {
      if (now >= Number(cur.starts_at_ms) - LAUNCH_EARLY_MS) launchCurrent(cur, now);
      else if (!sync.cued) cueCurrent(cur);
      return;
    }
    if (now < Number(cur.starts_at_ms) - LAUNCH_EARLY_MS) return;
    if (now >= Number(cur.ends_at_ms) - 80) return;
    const expectedSec = Math.max(0, (now - Number(cur.starts_at_ms)) / 1000);
    const playerState = getPlayerState();
    if (playerState === YT_STATE.PLAYING) {
      if (sync.seeking) {
        if (now - sync.seekingAt < 1600) return;
        sync.seeking = false;
      }
      if (now - sync.startedAt > 2200) {
        const actual = getPlayerTime();
        if (actual !== null) {
          sync.driftMs = Math.round((actual - expectedSec) * 1000);
          if (Math.abs(sync.driftMs) > SYNC_TOLERANCE_MS) {
            const target = clamp(expectedSec + 0.04, 0.05, Math.max(0.05, Number(cur.item.duration_seconds) - 0.7));
            try {
              sync.seeking = true;
              sync.seekingAt = now;
              sync.player.seekTo(target, true);
            } catch { sync.seeking = false; }
          }
        }
      }
      return;
    }
    if (playerState === YT_STATE.BUFFERING) {
      if (now - sync.startedAt > 12000 && now - sync.lastBufferNudgeAt > 12000) {
        sync.lastBufferNudgeAt = now;
        const target = clamp(expectedSec + 0.1, 0.05, Math.max(0.05, Number(cur.item.duration_seconds) - 0.7));
        try { sync.player.seekTo(target, true); sync.player.playVideo(); } catch { /* ignore */ }
      }
      return;
    }
    if (playerState === YT_STATE.PAUSED || playerState === YT_STATE.CUED || playerState === YT_STATE.UNSTARTED) {
      if (now - sync.lastPlayNudgeAt > 1800) {
        sync.lastPlayNudgeAt = now;
        try { sync.player.playVideo(); } catch { /* ignore */ }
        if (playerState === YT_STATE.PAUSED && now - sync.startedAt > 5000 && !sync.seeking) {
          const target = clamp(expectedSec + 0.08, 0.05, Math.max(0.05, Number(cur.item.duration_seconds) - 0.7));
          sync.seeking = true;
          sync.seekingAt = now;
          try { sync.player.seekTo(target, true); } catch { sync.seeking = false; }
        }
      }
    }
  }

  // ------------------------------------------------------------ add song form
  function setLoading(button, loading, labelAbort = null) {
    button.disabled = loading;
    button.classList.toggle("is-loading", loading);
    button.setAttribute("aria-busy", loading ? "true" : "false");
    if (labelAbort) labelAbort();
  }
  function clearFormError() {
    dom.formError.textContent = "";
    dom.formError.hidden = true;
  }
  function setUrlError(message) {
    dom.urlField.classList.add("has-error");
    dom.urlInput.setAttribute("aria-invalid", "true");
    dom.urlError.textContent = message;
    dom.urlError.hidden = false;
  }
  function clearUrlError() {
    dom.urlField.classList.remove("has-error");
    dom.urlInput.removeAttribute("aria-invalid");
    dom.urlError.textContent = "";
    dom.urlError.hidden = true;
  }
  function clearUrlPreview() {
    dom.linkPreview.hidden = true;
    dom.previewArt.removeAttribute("src");
  }
  function updateUrlPreview() {
    const youtubeId = extractYouTubeId(dom.urlInput.value.trim());
    if (!youtubeId) { clearUrlPreview(); return; }
    dom.previewArt.src = `https://i.ytimg.com/vi/${encodeURIComponent(youtubeId)}/mqdefault.jpg`;
    dom.linkPreview.hidden = false;
  }
  function setSubmitting(next) {
    isSubmitting = next;
    dom.addButton.disabled = next;
    dom.addButton.classList.toggle("is-loading", next);
    dom.addButton.setAttribute("aria-busy", next ? "true" : "false");
    dom.addButtonLabel.textContent = next ? "Reading the track…" : "Add to the queue";
  }

  async function handleAddSubmit(event) {
    event.preventDefault();
    if (isSubmitting) return;
    clearUrlError();
    clearFormError();
    const url = dom.urlInput.value.trim();
    if (!url) {
      setUrlError("Paste a YouTube link to add a song.");
      dom.urlInput.focus();
      return;
    }
    if (!extractYouTubeId(url)) {
      setUrlError("That doesn’t look like a single YouTube video link. Copy it from the Watch or Share button.");
      dom.urlInput.focus();
      return;
    }
    setSubmitting(true);
    try {
      const result = await api("/api/queue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      setOnline(true);
      applyState(result.state, "add");
      dom.urlInput.value = "";
      clearUrlPreview();
      showToast(`Added “${result.item.title}” to the queue.`);
      dom.urlInput.focus();
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 0) setOnline(false);
        const field = error.payload && error.payload.field;
        if (field === "url") { setUrlError(error.message); dom.urlInput.focus(); }
        else { dom.formError.textContent = error.message; dom.formError.hidden = false; }
      } else {
        dom.formError.textContent = "The radio hit a wrong note. Please try again.";
        dom.formError.hidden = false;
      }
    } finally {
      setSubmitting(false);
      updateLiveUi();
    }
  }

  // --------------------------------------------------------- likes + chat + admin
  async function toggleLike(youtubeId) {
    if (!youtubeId || likeInFlight.has(youtubeId)) return;
    likeInFlight.add(youtubeId);
    try {
      const state = await api(`/api/songs/${encodeURIComponent(youtubeId)}/like`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      applyState(state, "like");
    } catch (error) {
      showToast(error.message || "Couldn’t update that like.", "error");
    } finally {
      likeInFlight.delete(youtubeId);
    }
  }

  function updateChatSendState() {
    if (!dom.chatSendButton) return;
    dom.chatSendButton.disabled = chatInFlight || !dom.chatInput.value.trim();
  }

  async function handleChatSubmit(event) {
    event.preventDefault();
    if (chatInFlight) return;
    const body = dom.chatInput.value.trim();
    dom.chatError.hidden = true;
    dom.chatError.textContent = "";
    if (!body) { dom.chatInput.focus(); return; }
    chatInFlight = true;
    updateChatSendState();
    try {
      const state = await api("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ body }),
      });
      dom.chatInput.value = "";
      chatForceScroll = true;
      applyState(state, "chat");
    } catch (error) {
      dom.chatError.textContent = error.message || "Couldn’t send that message.";
      dom.chatError.hidden = false;
    } finally {
      chatInFlight = false;
      updateChatSendState();
    }
  }

  function askConfirm({ title, message, confirmLabel = "Confirm", danger = true }) {
    return new Promise((resolve) => {
      confirmResolver = resolve;
      dom.confirmTitle.textContent = title;
      dom.confirmMessage.textContent = message;
      dom.confirmOk.textContent = confirmLabel;
      dom.confirmOk.classList.toggle("danger", danger);
      dom.confirmCancel.textContent = "Cancel";
      dom.confirmDialog.showModal();
    });
  }
  function resolveConfirm(value) {
    if (!confirmResolver) return;
    const resolver = confirmResolver;
    confirmResolver = null;
    try { dom.confirmDialog.close(); } catch { /* already closed */ }
    resolver(value);
  }

  async function adminSkip() {
    if (!isAdmin() || adminInFlight) return;
    if (!currentOf()) return;
    adminInFlight = true;
    updateLiveUi();
    try {
      const state = await api("/api/admin/skip", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      applyState(state, "admin");
      showToast("Skipped to the next track.");
    } catch (error) {
      showToast(error.message || "Couldn’t skip that track.", "error");
    } finally {
      adminInFlight = false;
      updateLiveUi();
    }
  }

  async function adminClear() {
    if (!isAdmin() || adminInFlight) return;
    const ok = await askConfirm({
      title: "Clear the whole queue?",
      message: "This removes every song and stops the current track for everyone in the room. This cannot be undone.",
      confirmLabel: "Clear queue",
    });
    if (!ok) return;
    adminInFlight = true;
    updateLiveUi();
    try {
      const state = await api("/api/admin/clear", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      applyState(state, "admin");
      showToast("Queue cleared. Fresh start!");
    } catch (error) {
      showToast(error.message || "Couldn’t clear the queue.", "error");
    } finally {
      adminInFlight = false;
      updateLiveUi();
    }
  }

  async function adminDelete(itemId, title) {
    if (!isAdmin() || adminInFlight) return;
    const cur = currentOf();
    const playingNow = cur && cur.item.id === itemId;
    const ok = await askConfirm({
      title: "Remove this song?",
      message: `Remove “${title}” from the queue?${playingNow ? " It is playing right now, so the room will move on to the next song." : ""}`,
      confirmLabel: "Remove song",
    });
    if (!ok) return;
    adminInFlight = true;
    updateLiveUi();
    try {
      const state = await api(`/api/admin/queue/${itemId}`, { method: "DELETE" });
      applyState(state, "admin");
      showToast("Removed the song from the queue.");
    } catch (error) {
      showToast(error.message || "Couldn’t remove that song.", "error");
    } finally {
      adminInFlight = false;
      updateLiveUi();
    }
  }

  // ---------------------------------------------------------- account settings
  const ACCOUNT_FIELDS = {
    display_name: ["accountNameInput", "accountNameError"],
    email: ["accountEmailInput", "accountEmailError"],
    current_password: ["accountCurrentPassword", "accountCurrentError"],
    new_password: ["accountNewPassword", "accountNewError"],
  };
  function clearAccountErrors() {
    dom.accountFormError.hidden = true;
    dom.accountFormError.textContent = "";
    Object.values(ACCOUNT_FIELDS).forEach(([inputKey, errorKey]) => {
      dom[errorKey].hidden = true;
      dom[errorKey].textContent = "";
      dom[inputKey].removeAttribute("aria-invalid");
    });
  }
  function setAccountError(field, message) {
    const pair = ACCOUNT_FIELDS[field];
    if (!pair) {
      dom.accountFormError.textContent = message;
      dom.accountFormError.hidden = false;
      return;
    }
    const [inputKey, errorKey] = pair;
    dom[inputKey].setAttribute("aria-invalid", "true");
    dom[errorKey].textContent = message;
    dom[errorKey].hidden = false;
    dom[inputKey].focus();
  }
  function openAccountDialog() {
    if (!currentUser) return;
    clearAccountErrors();
    dom.accountNameInput.value = currentUser.display_name || "";
    dom.accountEmailInput.value = currentUser.email || "";
    dom.accountCurrentPassword.value = "";
    dom.accountNewPassword.value = "";
    dom.accountDialog.showModal();
    window.setTimeout(() => dom.accountNameInput.focus(), 40);
  }
  async function handleAccountSubmit(event) {
    event.preventDefault();
    if (dom.accountSaveButton.disabled) return;
    clearAccountErrors();
    const displayName = dom.accountNameInput.value.trim();
    const email = dom.accountEmailInput.value.trim();
    const currentPassword = dom.accountCurrentPassword.value;
    const newPassword = dom.accountNewPassword.value;
    if (displayName.length < 2) { setAccountError("display_name", "Display name needs at least 2 characters."); return; }
    if (newPassword && newPassword.length < 8) { setAccountError("new_password", "New password needs at least 8 characters."); return; }
    dom.accountSaveButton.disabled = true;
    dom.accountSaveButton.classList.add("is-loading");
    try {
      const result = await api("/api/auth/account", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          display_name: displayName,
          email,
          current_password: currentPassword || null,
          new_password: newPassword || null,
        }),
      });
      currentUser = result.user;
      dom.accountCurrentPassword.value = "";
      dom.accountNewPassword.value = "";
      dom.accountDialog.close();
      renderUserUi();
      showToast("Account updated.");
      await pollState();
    } catch (error) {
      if (error instanceof ApiError && error.payload && error.payload.field) setAccountError(error.payload.field, error.message);
      else {
        dom.accountFormError.textContent = error.message || "Couldn’t save your account.";
        dom.accountFormError.hidden = false;
      }
    } finally {
      dom.accountSaveButton.disabled = false;
      dom.accountSaveButton.classList.remove("is-loading");
    }
  }

  // ------------------------------------------------------------------- events
  function bindEvents() {
    dom.addForm.addEventListener("submit", handleAddSubmit);
    dom.urlInput.addEventListener("input", () => { clearUrlError(); clearFormError(); updateUrlPreview(); });
    dom.previewArt.addEventListener("error", () => { dom.linkPreview.hidden = true; });
    dom.listenButton.addEventListener("click", joinAudio);
    dom.volumeButton.addEventListener("click", toggleMute);
    dom.volumeSlider.addEventListener("input", () => {
      sync.volume = clamp(Math.round(Number(dom.volumeSlider.value) || 0), 0, 100);
      safeSet(STORAGE.volume, sync.volume);
      if (sync.volume > 0 && !sync.soundOn) sync.soundOn = true;
      applyAudioState();
      const cur = currentOf();
      if (cur && sync.playerReady && sync.cycleKey === cycleKeyOf(cur) && sync.started && nowInPlayWindow(cur)) {
        const playerState = getPlayerState();
        if (playerState !== YT_STATE.PLAYING && playerState !== YT_STATE.BUFFERING) {
          try { sync.player.playVideo(); } catch { /* ignore */ }
        }
      }
      updateLiveUi();
    });
    dom.nowLikeButton.addEventListener("click", () => {
      const cur = currentOf();
      if (cur) toggleLike(cur.item.youtube_id);
    });
    dom.queueList.addEventListener("click", (event) => {
      const likeButton = event.target.closest("[data-like-id]");
      if (likeButton) { toggleLike(likeButton.dataset.likeId); return; }
      const deleteButton = event.target.closest("[data-admin-delete]");
      if (deleteButton) {
        const itemId = Number(deleteButton.dataset.adminDelete);
        const item = room && room.queue.find((entry) => entry.id === itemId);
        if (item) adminDelete(itemId, item.title);
      }
    });
    dom.adminSkipButton.addEventListener("click", adminSkip);
    dom.adminClearButton.addEventListener("click", adminClear);
    dom.chatInput.addEventListener("input", () => {
      dom.chatError.hidden = true;
      updateChatSendState();
    });
    dom.chatForm.addEventListener("submit", handleChatSubmit);
    dom.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        dom.chatForm.requestSubmit();
      }
    });
    dom.confirmOk.addEventListener("click", () => resolveConfirm(true));
    dom.confirmCancel.addEventListener("click", () => resolveConfirm(false));
    dom.confirmClose.addEventListener("click", () => resolveConfirm(false));
    dom.confirmDialog.addEventListener("cancel", (event) => { event.preventDefault(); resolveConfirm(false); });
    dom.confirmDialog.addEventListener("close", () => { if (confirmResolver) { const resolver = confirmResolver; confirmResolver = null; resolver(false); } });
    dom.userChip.addEventListener("click", openAccountDialog);
    dom.accountCloseButton.addEventListener("click", () => dom.accountDialog.close());
    dom.accountDialog.addEventListener("cancel", (event) => { event.preventDefault(); dom.accountDialog.close(); });
    dom.accountForm.addEventListener("submit", handleAccountSubmit);
    dom.accountLogoutButton.addEventListener("click", async () => {
      dom.accountLogoutButton.disabled = true;
      try { await api("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); } catch { /* redirect anyway */ }
      window.location.assign("/");
    });
    document.addEventListener("visibilitychange", () => { if (!document.hidden) pollState(); });
    window.addEventListener("online", () => { requestStateSoon(80); if (!eventSource || eventSource.readyState === 2) connectEventStream(); });
    window.addEventListener("offline", () => setOnline(false));
  }

  function exposeDebugApi() {
    window.__BHP__ = {
      diagnostics() {
        const cur = currentOf();
        return {
          serverOffsetMs: Math.round(clock.offsetMs), online, sseConnected,
          revision: room ? room.revision : null, currentItemId: cur ? cur.item.id : null,
          currentVideoId: cur ? cur.item.youtube_id : null, cycleKey: cur ? cycleKeyOf(cur) : null,
          handledCycleKey: sync.cycleKey, started: sync.started, cued: sync.cued,
          playerReady: sync.playerReady, playerState: getPlayerState(), playerTime: getPlayerTime(),
          expectedTime: cur ? Math.max(0, (serverNow() - Number(cur.starts_at_ms)) / 1000) : null,
          driftMs: sync.driftMs, soundOn: sync.soundOn, audible: isAudible(), volume: sync.volume,
          error: Boolean(cur && isErrorForCurrent(cur)), listeners: room ? room.listeners : null,
          queueLength: room ? room.queue.length : null, chatLength: room ? (room.chat || []).length : null,
          userId: currentUser ? currentUser.id : null, role: currentUser ? currentUser.role : null,
          serverNowMs: serverNow(), lastPollAt,
        };
      },
      refresh() { return pollState(); },
    };
  }

  function init() {
    dom.volumeSlider.value = String(sync.volume);
    updateVolumeUi();
    updateChatSendState();
    bindEvents();
    exposeDebugApi();
    if (room) {
      renderAll();
      handleNotice();
    }
    loadPlayerApi();
    connectEventStream();
    pollState();
    window.setInterval(pollTick, 1500);
    window.setInterval(updateLiveUi, 250);
    window.setInterval(reconcilePlayer, 400);
    window.setInterval(updateLocalClock, 1000);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
