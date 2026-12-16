"""A tiny background loop that advances the room clock at 6 AM and track ends."""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)


class TickScheduler:
    def __init__(self, radio, interval_seconds: float = 0.25) -> None:
        self.radio = radio
        self.interval_seconds = max(0.05, float(interval_seconds))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_error_log_ms = 0

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="bhp-radio-clock", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def is_running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval_seconds):
            try:
                self.radio.tick()
            except Exception:  # pragma: no cover - defensive; next tick retries
                logger.exception("Radio clock tick failed; will retry")
