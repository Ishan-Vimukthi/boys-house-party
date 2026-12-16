"""Development entry point and WSGI target (``app:app``)."""

from __future__ import annotations

import logging
import os

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional for a bare `python app.py`
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv()

from boys_house_party import create_app


app = create_app()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
        use_reloader=False,
        threaded=True,
    )
