"""Fake Teams media bot: streams two WAVs (interviewer, candidate) as TAUD frames to the backend in real time.
Usage: python fake_bot.py IID INTERVIEWER.wav CANDIDATE.wav [--url ws://localhost:8000/api] [--secret S]
BOT_SHARED_SECRET is read from the environment when --secret is omitted. Requires `websockets`."""
import argparse
import asyncio
import json
import os
import struct
import time
import wave

import websockets

MAGIC_HDR = struct.Struct("<4sBBIQH")


def read_pcm(path: str) -> bytes:
    with wave.open(path, "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2, "need mono 16-bit WAV"
        data, rate = w.readframes(w.getnframes()), w.getframerate()
    if rate != 16000:  # naive nearest-sample resample
        a = struct.unpack(f"<{len(data)//2}h", data)
        n = int(len(a) * 16000 / rate)
        data = struct.pack(f"<{n}h", *(a[min(int(i * rate / 16000), len(a) - 1)] for i in range(n)))
    return data


def frame(msi: int, pcm: bytes) -> bytes:
    return MAGIC_HDR.pack(b"TAUD", 1, 1, msi, int(time.time() * 1000), len(pcm)) + pcm


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("iid"), ap.add_argument("interviewer"), ap.add_argument("candidate")
    ap.add_argument("--url", default="ws://localhost:8000/api")
    ap.add_argument("--secret", default=os.environ.get("BOT_SHARED_SECRET", ""))
    a = ap.parse_args()
    iv, cd = read_pcm(a.interviewer), read_pcm(a.candidate)
    uri = f"{a.url}/ws/interview/{a.iid}/bot-audio?secret={a.secret}"
    async with websockets.connect(uri, max_size=None) as ws:
        send = lambda m: ws.send(json.dumps(m))  # noqa: E731
        await send({"type": "hello", "callId": "fake-call", "interviewerAadId": "aad-interviewer", "organizerAadId": "aad-interviewer"})
        await send({"type": "participant", "msi": 101, "aadId": "aad-interviewer", "displayName": "Interviewer", "kind": "internal", "role": "organizer"})
        await send({"type": "participant", "msi": 202, "aadId": None, "displayName": "Candidate (guest)", "kind": "guest", "role": "attendee"})
        await send({"type": "recording", "status": "recording"})
        step = 640  # 20 ms
        n = max(len(iv), len(cd) + len(iv))
        t0 = time.monotonic()
        # interviewer speaks first, then the candidate answers
        for k, off in enumerate(range(0, len(iv), step)):
            await ws.send(frame(101, iv[off:off + step]))
            await asyncio.sleep(max(0, t0 + (k + 1) * 0.02 - time.monotonic()))
        await asyncio.sleep(1.0)
        t1 = time.monotonic()
        for k, off in enumerate(range(0, len(cd), step)):
            await ws.send(frame(202, cd[off:off + step]))
            await asyncio.sleep(max(0, t1 + (k + 1) * 0.02 - time.monotonic()))
        await asyncio.sleep(3.0)
        await send({"type": "recording", "status": "stopped"})
        await send({"type": "bye"})
    print("done")


asyncio.run(main())
