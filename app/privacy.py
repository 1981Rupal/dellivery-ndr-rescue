"""PII masking. Everything sent to an LLM or a log line goes through here."""
import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9](?:[\s-]?\d){9}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PIN = re.compile(r"(?<!\d)\d{5,6}(?!\d)")
# Words that make "12 Gandhi ..." an address. Also used by nlu.py to recognise one.
STREET = r"(?:\b(?:road|rd|street|st|nagar|colony|lane|gali|cross|sector|layout|marg|salai|theru|vihar|enclave|apartments?|apts?|towers?|society|residency|phase|chowk|avenue|extension)\b|रोड|नगर|गली|मार्ग|कॉलोनी|सेक्टर|தெரு|நகர்|சாலை)"
# From a house marker or number to the end of the sentence: over-masks on purpose.
ADDRESS = re.compile(
    r"(?:\b(?:flat|house|plot|door|h\.?\s?no|makaan|ghar no|block|[a-z]-\d+)\b|मकान|फ़?्?लैट|प्लॉट|घर (?:नंबर|नं)|எண்\s*\d|பிளாட்"
    rf"|\b\d{{1,5}}[a-z]?(?:/\d+)?,?\s+(?:[^\s\d]+\s+){{0,4}}?{STREET})[^\n।?]*", re.I)
# A name after "my name is" in any case, or a capitalised one after "call" ("call me" stays readable).
NAME = re.compile(r"((?i:\b(?:my name is|name is|mera naam|naam|en peyar)|मेरा नाम|என் பெயர்)\s+|\b(?i:call|ask for|this is|i am|i'm)\s+(?=[A-Z][a-z]))(?!(?i:hai|is|today|tomorrow)\b)\S+(?:\s+[A-Z][a-z]+|\s+(?!है)[\u0900-\u097F]+)?")


def mask(text: str, known: tuple[str | None, ...] = ()) -> str:
    """Replace known values (name, address line) and anything PII-shaped."""
    known = {k for k in known if k} | {w for w in (known[0] or "").split()} if known else set()  # known[0] = name
    for value in sorted({k for k in known if len(k) > 2}, key=len, reverse=True):
        text = re.sub(re.escape(value), "[PII]", text, flags=re.I)
    text = PHONE.sub("[PHONE]", text)
    text = EMAIL.sub("[EMAIL]", text)
    text = ADDRESS.sub("[ADDRESS]", text)
    text = NAME.sub(r"\1[NAME]", text)
    return PIN.sub("[PINCODE]", text)
