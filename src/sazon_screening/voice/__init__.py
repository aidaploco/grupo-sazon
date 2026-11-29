"""The voice channel: a phone-style call in the browser, running the same screening turns.

Speech in and out is LiveKit and Deepgram; what is said in between is `handle_turn`, unchanged.
`token` is imported by the API and needs only the small LiveKit token library. `worker` needs the
`voice` extra and is the only module that does.
"""
