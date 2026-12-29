"""The arrival chime and the don't-sell warning, made here and played by Windows, so it works while the page is in the background."""
import io
import math
import struct
import threading
import wave


CHIME = (880, 1318.5, 0, 880, 1318.5)  # two rising notes, played twice: something to buy
WARN = (587, 0, 440, 440)  # falling: something not to sell


def chime_wav(notes=CHIME, volume=0.35, rate=22050):
    samples = []
    for note in notes:
        length = int(rate * (0.16 if note else 0.08))
        samples += [volume * min(1, i / 200) * math.exp(-4 * i / length) * math.sin(2 * math.pi * note * i / rate) for i in range(length)]
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in samples))
    return out.getvalue()


TICK = (1046.5,)  # one short note: that page is read


def tick():
    chime(TICK)


def warn():
    chime(WARN)


def chime(notes=CHIME):
    def play():
        try:
            import winsound
            winsound.PlaySound(chime_wav(notes), winsound.SND_MEMORY)
        except (ImportError, RuntimeError):
            pass  # no sound on this computer: the note on the page is still there
    threading.Thread(target=play, daemon=True).start()
