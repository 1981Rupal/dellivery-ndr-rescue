"""Records every Tamil sentence a call can say, once, into static/voice/ta.

    python scripts/record_voice.py VOICE_MODEL_FOLDER WHISPER_FOLDER [PART PARTS]

Needs its own environment (onnxruntime, numpy, faster-whisper) and two downloads from Hugging Face:
sulabhkatiyar/indic-tiny-tts-tamil, which speaks, and Systran/faster-whisper-small, which listens.
Each sentence is spoken a few times. The take that the listener writes down most correctly is kept.
Run it again after changing a Tamil sentence of the call: only new sentences are recorded.
"1 4", "2 4" and so on record a quarter each, to run side by side.
"""
import difflib
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from app import voice
from app.replies import SLOT, T

NUMBER = {"1": "ஒன்றை", "2": "இரண்டை", "3": "மூன்றை", "4": "நான்கை", "5": "ஐந்தை", "9": "ஒன்பதை"}


def lines() -> set[str]:
    times = [(day, slot["ta"]) for day in voice.DAYS["ta"].split()[:6] for slot in SLOT.values()]
    press = lambda key, label: voice.WORDS["press"]["ta"].format(label=label, key=key)
    texts = [voice.WORDS[k]["ta"].replace("{brand} ", "") for k in ("welcome", "hello", "address", "check_address", "other_time")]
    texts += [T[k]["ta"].format(day=d, slot=s) for k in ("confirm_reattempt", "done_reattempt", "status_booked") for d, s in times]
    texts += [T[k]["ta"] for k in ("confirm_prepaid", "confirm_rto", "done_address_update", "done_prepaid", "done_rto", "status_rto", "opted_out", "close_politely", "handoff", "ask_change")]
    keys = [press(k, voice.KEYS["slot"]["ta"].format(day=d, slot=s)) for k in "1234" for d, s in times]
    keys += [press(k, voice.KEYS[name]["ta"][0]) for k, name in {"1": "yes", "2": "no", "3": "prepaid", "4": "rto", "5": "human", "9": "stop"}.items()]
    return {x for text in texts for x in re.split(r"(?<=[.?]) ", text)} | set(keys)


def as_spoken(line: str) -> str:
    return re.sub(r"(\d)-ஐ", lambda m: NUMBER[m[1]], line).replace("Dellivery-க்கு", "டெலிவரிக்கு")


def sounds(text: str) -> str:
    """Tamil letters only, with those a listener mixes up written the same way."""
    return re.sub(r"[^\u0b80-\u0bff]", "", text).translate(str.maketrans("ளழறணநெொ", "லலரனனேோ"))


def main(model: str, whisper: str, part: str = "1", parts: str = "1", takes: int = 4):
    import av
    import numpy as np
    from faster_whisper import WhisperModel
    sys.path.insert(0, model)
    from indic_tiny_tts import TinyTTSOnnx
    tts, ear = TinyTTSOnnx.from_pretrained(model), WhisperModel(whisper, device="cpu", compute_type="int8", cpu_threads=3)
    folder = voice.RECORDED / "ta"; folder.mkdir(parents=True, exist_ok=True)
    wanted = {voice.clip(x): x for x in lines()}
    for old in folder.glob("*.mp3"):
        if old.name not in wanted: old.unlink()
    for name, line in sorted(wanted.items())[int(part) - 1::int(parts)]:
        if (folder / name).exists(): continue
        text, best = as_spoken(line), (-1.0, None, "")
        for seed in range(takes):
            sound = tts.synthesize(text, voice="female", seed=seed)
            at_16k = np.interp(np.arange(0, len(sound), tts.sample_rate / 16000), np.arange(len(sound)), sound).astype("f4")
            heard = " ".join(s.text for s in ear.transcribe(at_16k, language="ta", beam_size=2, temperature=0, without_timestamps=True, max_new_tokens=120)[0])
            score = difflib.SequenceMatcher(None, sounds(text), sounds(heard)).ratio()
            if score > best[0]: best = (score, sound, heard)
            if score >= 0.95: break
        pcm = (np.concatenate([best[1], np.zeros(int(tts.sample_rate * .2), "f4")]).clip(-1, 1) * 32767).astype("<i2")
        with av.open(str(folder / name), "w") as out:
            stream = out.add_stream("libmp3lame", rate=tts.sample_rate, layout="mono"); stream.codec_context.bit_rate = 48000
            frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono"); frame.sample_rate = tts.sample_rate
            out.mux(stream.encode(frame)); out.mux(stream.encode(None))
        print(f"{best[0]:.2f}\t{text}\t{best[2].strip()}", flush=True)


if __name__ == "__main__": main(*sys.argv[1:5])
