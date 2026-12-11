"""Teams bot helpers: frame codec, segmenter, role mapping, bot websocket auth (no network)."""
import math
import struct

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from packs.interview import teams
from packs.interview.teams import RoleMapper, Segmenter, build_frame, parse_frame, pcm_to_wav


def tone(ms: int, amp: int = 6000) -> bytes:
    n = 16 * ms
    return b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(n))


def silence(ms: int) -> bytes:
    return b"\x00\x00" * (16 * ms)


def feed(seg, pcm: bytes) -> list[bytes]:
    out = []
    for k in range(0, len(pcm), 640):
        out += seg.push(0, pcm[k:k + 640])
    return out


def test_frame_roundtrip_and_malformed():
    pcm = tone(20)
    f = parse_frame(build_frame(7, 1_700_000_000_123, pcm, flags=1))
    assert (f.msi, f.ts_ms, f.flags, f.pcm) == (7, 1_700_000_000_123, 1, pcm)
    with pytest.raises(ValueError):
        parse_frame(b"XXXX" + build_frame(1, 1, pcm)[4:])
    with pytest.raises(ValueError):
        parse_frame(build_frame(1, 1, pcm)[:-2])
    with pytest.raises(ValueError):
        parse_frame(b"TAUD")
    bad = bytearray(build_frame(1, 1, pcm))
    bad[4] = 2
    with pytest.raises(ValueError):
        parse_frame(bytes(bad))


def test_segmenter_silence_split_maxlen_and_blip():
    seg = Segmenter(700, 8000, 500)
    assert feed(seg, tone(1500) + silence(800)) and len(feed(Segmenter(700, 8000, 500), tone(1500) + silence(800))) == 1
    s2 = Segmenter(700, 8000, 500)
    out = feed(s2, tone(10000)) + s2.flush()
    assert len(out) == 2 and len(out[0]) == 8000 * 32
    s3 = Segmenter(700, 8000, 500)
    assert feed(s3, tone(100) + silence(1000)) == [] and s3.flush() == []
    s4 = Segmenter(700, 8000, 500, clock=lambda: 100.0)
    feed(s4, tone(1000))
    s4.clock = lambda: 100.5
    assert s4.idle_flush() == []
    s4.clock = lambda: 101.0
    assert len(s4.idle_flush()) == 1


def test_roles():
    m = RoleMapper("aad-int", "aad-org")
    m.update({"type": "participant", "msi": 1, "aadId": "aad-int", "displayName": "I", "kind": "internal", "role": "attendee"})
    m.update({"type": "participant", "msi": 2, "aadId": None, "displayName": "G", "kind": "guest", "role": "attendee"})
    m.update({"type": "participant", "msi": 3, "aadId": "aad-org", "displayName": "O", "kind": "internal", "role": "organizer"})
    assert (m.role(1), m.role(2), m.role(3)) == ("interviewer", "candidate", "candidate")
    m2 = RoleMapper(None, "aad-org")
    m2.update({"type": "participant", "msi": 3, "aadId": "aad-org", "displayName": "O", "kind": "internal", "role": "organizer"})
    m2.update({"type": "participant", "msi": 4, "aadId": None, "displayName": "G", "kind": "anonymous", "role": "attendee"})
    assert (m2.role(3), m2.role(4)) == ("interviewer", "candidate")


def test_unknown_msi_timeout():
    now = [0.0]
    m = RoleMapper("a", None, clock=lambda: now[0])
    assert m.role(99) is None
    now[0] = 1.9
    assert m.role(99) is None
    now[0] = 2.1
    assert m.role(99) == "candidate"


def test_wav_header():
    w = pcm_to_wav(tone(100))
    assert w[:4] == b"RIFF" and len(w) == 44 + 3200


def test_ws_rejects_bad_secret(monkeypatch):
    from app.config import settings
    from packs.interview import pack
    monkeypatch.setattr(settings, "bot_shared_secret", "s" * 40)
    app = FastAPI()
    app.include_router(pack.ws_router)
    c = TestClient(app)
    for url in ("/ws/interview/x/bot-audio?secret=wrong", "/ws/interview/x/bot-audio"):
        with pytest.raises(WebSocketDisconnect) as e:
            with c.websocket_connect(url):
                pass
        assert e.value.code == 4401
