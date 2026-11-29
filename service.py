import os

from lib.kodi import ADDON_DATA

if not os.path.exists(ADDON_DATA):
    os.makedirs(ADDON_DATA)

# Start the built-in TorrServer first: it needs only the standard library, and
# the imports below (requests, ...) take tens of seconds during Kodi boot.
from lib.torrserver_embed import early_start

early = early_start()

from lib.service import run  # noqa: E402

run(early=early)
