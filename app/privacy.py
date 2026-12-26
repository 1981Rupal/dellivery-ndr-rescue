"""PII masking. Everything sent to an LLM or a log line goes through here."""
import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9](?:[\s-]?\d){9}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PIN = re.compile(r"(?<!\d)\d{5,6}(?!\d)")
# From a house marker to the end of the sentence: over-masks on purpose.
ADDRESS = re.compile(
    r"\b(?:flat|house|plot|door|h\.?\s?no|makaan|ghar no|block|[a-z]-\d+)\b[^\n।?]*", re.I)


def mask(text: str, known: tuple[str | None, ...] = ()) -> str:
    """Replace known values (name, address line) and anything PII-shaped."""
    known = {k for k in known if k} | {w for w in (known[0] or "").split()} if known else set()  # known[0] = name
    for value in sorted({k for k in known if len(k) > 2}, key=len, reverse=True):
        text = re.sub(re.escape(value), "[PII]", text, flags=re.I)
    text = PHONE.sub("[PHONE]", text)
    text = EMAIL.sub("[EMAIL]", text)
    text = ADDRESS.sub("[ADDRESS]", text)
    return PIN.sub("[PINCODE]", text)
