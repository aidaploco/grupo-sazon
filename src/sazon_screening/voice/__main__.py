"""Start the voice worker, or leave quietly when the speech keys are not set.

The compose stack starts this service every time. Without the LiveKit and Deepgram keys there is
nothing to serve (the page shows no call button), so it exits with status 0 instead of failing.
"""

import sys

from sazon_screening.settings import get_settings
from sazon_screening.voice.token import voice_worker_ready

if not voice_worker_ready(get_settings()):
    print(
        "voice worker not started: set LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET and "
        "DEEPGRAM_API_KEY in .env, then run `docker compose up -d voice`",
        file=sys.stderr,
    )
    sys.exit(0)

from sazon_screening.voice.worker import main  # noqa: E402  (loads LiveKit only when it will run)

main()
