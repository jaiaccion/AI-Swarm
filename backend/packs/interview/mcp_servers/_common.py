"""Shared helpers for the interview MCP servers (run as stdio subprocesses; log to stderr only)."""
import re
from datetime import datetime

LINE = re.compile(r"\s*(?:\[(\d+:\d+)\]\s*)?(interviewer|candidate)\s*:\s*(.*)", re.I)


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", (text or "").lower()).split())


def grounded(quote: str, source: str) -> bool:
    return len(norm(quote)) > 3 and norm(quote) in norm(source)


def stamp(ts: datetime, t0: datetime) -> str:
    secs = max(0, int((ts - t0).total_seconds()))
    return f"{secs // 60:02d}:{secs % 60:02d}"


def pairs(text: str) -> list[list[str]]:
    """[[question, answer, time], ...] from lines like '[00:12] Interviewer: ...' (ported from reference)."""
    result: list[list[str]] = []
    last = None
    for line in text.splitlines():
        m = LINE.match(line)
        st, who, said = (m[1] or "", m[2].lower(), m[3]) if m else ("", last, line.strip())
        if not who or not said:
            continue
        if who == "interviewer":
            if last == "interviewer":
                result[-1][0] += " " + said
            else:
                result.append([said, "", st])
        elif result:
            result[-1][1] = (result[-1][1] + " " + said).strip()
        last = who
    return result
