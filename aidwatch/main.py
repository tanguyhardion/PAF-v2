"""
Entry point: `uvicorn aidwatch.main:app`.

The web app is built in aidwatch/web/app.py; each area of the app has its own router in aidwatch/web/routes/.
"""

import logging

from dotenv import load_dotenv

# Before anything reads the environment
load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

from aidwatch.web.app import create_app  # noqa: E402  (needs the environment loaded first)

app = create_app()
