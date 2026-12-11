"""Teams media-bot helpers: TAUD frame codec, role mapping, per-speaker utterance segmenter, bot REST client."""
import array
import io
import math
import struct
import time
import wave
from dataclasses import dataclass

import httpx

MAGIC = b"TAUD"
HEADER = struct.Struct("<4sBBIQH")  # magic, version, flags, msi, ts_ms, payload_len = 20 bytes
SAMPLE_RATE = 16000
UNKNOWN_GRACE_SEC = 2.0


@dataclass
class Frame:
    msi: int
    ts_ms: int
    flags: int
    pcm: bytes


def parse_frame(data: bytes) -> Frame:
    if len(data) < HEADER.size:
        raise ValueError("frame too short")
    magic, ver, flags, msi, ts, plen = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError("bad magic")
    if ver != 1:
        raise ValueError(f"unsupported version {ver}")
    if len(data) - HEADER.size != plen:
        raise ValueError("payload length mismatch")
    return Frame(msi, ts, flags, bytes(data[HEADER.size:]))


def build_frame(msi: int, ts_ms: int, pcm: bytes, flags: int = 0) -> bytes:
    return HEADER.pack(MAGIC, 1, flags, msi, ts_ms, len(pcm)) + pcm


def pcm_to_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if not n:
        return 0.0
    a = array.array("h", pcm[: n * 2])
    return math.sqrt(sum(x * x for x in a) / n)


class RoleMapper:
    def __init__(self, interviewer_aad: str | None = None, organizer_aad: str | None = None, clock=time.monotonic):
        self.interviewer_aad, self.organizer_aad = interviewer_aad, organizer_aad
        self.clock = clock
        self.roster: dict[int, dict] = {}
        self.first_seen: dict[int, float] = {}

    def update(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "hello":
            self.interviewer_aad = msg.get("interviewerAadId") or self.interviewer_aad
            self.organizer_aad = msg.get("organizerAadId") or self.organizer_aad
        elif t == "participant" and msg.get("msi") is not None:
            self.roster[int(msg["msi"])] = msg
        elif t == "participant_left" and msg.get("msi") is not None:
            self.roster.pop(int(msg["msi"]), None)

    def _role_of(self, p: dict) -> str:
        aad = p.get("aadId")
        if aad and self.interviewer_aad and aad == self.interviewer_aad:
            return "interviewer"
        if not self.interviewer_aad and (p.get("role") == "organizer" or (aad and aad == self.organizer_aad)):
            return "interviewer"
        return "candidate"

    def role(self, msi: int) -> str | None:
        """interviewer/candidate; None while an unknown MSI is still within the grace window (then candidate)."""
        p = self.roster.get(msi)
        if p is not None:
            return self._role_of(p)
        first = self.first_seen.setdefault(msi, self.clock())
        return "candidate" if self.clock() - first >= UNKNOWN_GRACE_SEC else None

    def participants(self) -> list[dict]:
        return [{"msi": m, "aadId": p.get("aadId"), "displayName": p.get("displayName"), "kind": p.get("kind"),
                 "role": self._role_of(p)} for m, p in self.roster.items()]


class Segmenter:
    """Voice-activity segmenter for one speaker's 16 kHz mono PCM16 stream."""
    MIN_SPEECH_MS = 300

    def __init__(self, silence_ms: int = 700, max_ms: int = 8000, rms_threshold: int = 500, clock=time.monotonic):
        self.silence_ms, self.max_ms, self.thr, self.clock = silence_ms, max_ms, rms_threshold, clock
        self._reset()
        self.last_push = 0.0

    def _reset(self) -> None:
        self.buf, self.total_ms, self.speech_ms, self.sil_ms = bytearray(), 0.0, 0.0, 0.0

    def _close(self) -> list[bytes]:
        out = [bytes(self.buf)] if self.buf and self.speech_ms >= self.MIN_SPEECH_MS else []
        self._reset()
        return out

    def push(self, ts: int, pcm: bytes) -> list[bytes]:
        self.last_push = self.clock()
        dur = len(pcm) / 2 / SAMPLE_RATE * 1000
        speech = rms(pcm) >= self.thr
        if not self.buf and not speech:
            return []
        self.buf += pcm
        self.total_ms += dur
        if speech:
            self.speech_ms += dur
            self.sil_ms = 0.0
        else:
            self.sil_ms += dur
        if self.sil_ms >= self.silence_ms or self.total_ms >= self.max_ms:
            return self._close()
        return []

    def flush(self) -> list[bytes]:
        return self._close()

    def idle_flush(self) -> list[bytes]:
        """Teams stops sending frames for silent speakers: close the utterance after silence_ms without frames."""
        if self.buf and (self.clock() - self.last_push) * 1000 >= self.silence_ms:
            return self._close()
        return []


class BotClient:
    def __init__(self, base_url: str, secret: str):
        self.base, self.secret = base_url.rstrip("/"), secret

    async def request(self, method: str, path: str, **kw) -> httpx.Response:
        async with httpx.AsyncClient(timeout=10) as c:
            return await c.request(method, self.base + path, headers={"X-Bot-Secret": self.secret}, **kw)
