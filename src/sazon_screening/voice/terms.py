"""Words recognition must get right: the places we serve and the platforms people have worked for.

Deepgram's keyterm prompting biases recognition towards them. Measured on spoken lines, Spanish
place names said inside an English sentence by a Spanish-voice speaker (the realistic Mexican
applicant) were heard right 3 times in 10 without it and 8 in 10 with it; "Glovo" stopped coming
back as "Globo" or "Gluvo" in English and in Spanish. It costs nothing per call.
"""

from sazon_screening.core.areas import LOOKUP
from sazon_screening.core.validation import _PLATFORMS  # noqa: PLC2701

KEYTERMS: list[str] = sorted(
    {area.name for area in LOOKUP.values()}
    | {"CDMX"}
    | set(_PLATFORMS)  # Glovo, Uber Eats, Rappi, ...
)
