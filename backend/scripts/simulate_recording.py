"""Simulate three ~5 minute two-speaker interview recordings and push them through the real recording pipeline.

Windows only (uses the built-in SAPI text-to-speech through PowerShell + System.Speech) and needs ffmpeg
(PATH, or `pip install imageio-ffmpeg`) and `httpx` (already a backend dependency).

For each of 3 scripted interviews (different roles) it
  1. synthesises the interviewer (voice A) and the candidate (voice B) line by line and concatenates them into one file,
     remembering who spoke when (ground truth);
  2. interview #3 gets pink noise mixed in with ffmpeg (anoisesrc) to test robustness;
  3. logs in, creates a test candidate/job/interview (intake endpoint) and uploads the file to
     POST /api/interview/interviews/{id}/recording (the model comes from the global model in Settings);
  4. polls until transcription + speaker labelling is done, then compares each transcribed segment's speaker label with the
     ground truth by timestamp and prints the speaker-label accuracy;
  5. runs the evaluation and prints the summary (skip with --no-eval).

Usage (from the backend folder, backend running and a global model selected in Settings):
  python scripts/simulate_recording.py
  python scripts/simulate_recording.py --base-url http://localhost:8000 --user admin --password pass@123
  python scripts/simulate_recording.py --only 3 --no-eval --keep --out ./sim_out
Args: --base-url, --user, --password, --out (work dir, default a temp dir), --only N (run just interview 1, 2 or 3),
      --no-eval, --keep (keep generated audio), --timeout MINUTES (per recording, default 40), --rate N (SAPI rate -10..10, default -3).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import tempfile
import time
import wave
from pathlib import Path

try:
    import httpx
except ImportError:  # pragma: no cover
    sys.exit("httpx is required: pip install httpx")

GAP_SEC = 1.2

# ----------------------------------------------------------------------------- scripted interviews: (interviewer, candidate)
SCRIPTS: list[dict] = [
    {"name": "Sim Candidate One", "title": "Senior Backend Engineer",
     "jd": "Senior backend engineer to build and operate Python services on AWS. Requirements: Python, FastAPI, PostgreSQL, Kafka, "
           "Docker, Kubernetes, system design, testing, mentoring. 5+ years of experience.",
     "skills": "Python, FastAPI, PostgreSQL, Kafka, Docker, Kubernetes",
     "resume": "Backend engineer, 7 years. Python, FastAPI, PostgreSQL, Kafka, AWS. Led a payments platform migration to Kubernetes.",
     "turns": [
         ("Thanks for joining today. To start, could you walk me through your background and the project you are proudest of?",
          "Of course. I have been a backend engineer for about seven years, mostly in Python. The project I am proudest of is a payments platform we moved from a monolith to services running on Kubernetes. I led a team of four, designed the event flow with Kafka, and we cut payment failures by roughly forty percent while keeping deployments to zero downtime."),
         ("How does Kafka guarantee ordering, and where did you rely on that in the payments platform?",
          "Kafka guarantees ordering only within a single partition, not across a whole topic. So we keyed every message by the payment identifier, which sends all events for one payment to the same partition and keeps them in order. Consumers in a group each own a subset of partitions, so we scaled by adding partitions, and we accepted that cross payment ordering was not required."),
         ("What happens if a consumer crashes halfway through processing a message? How did you avoid double charging a customer?",
          "We used at least once delivery, so a crash means the message is redelivered. To stay safe we made every handler idempotent. Each charge carried an idempotency key stored in PostgreSQL with a unique constraint, so a second attempt would see the key and return the earlier result instead of charging again. We committed offsets only after the database transaction had succeeded."),
         ("Let us talk about databases. A query on a large PostgreSQL table suddenly became slow. How would you investigate?",
          "First I would run explain analyze to see the actual plan, checking for sequential scans, bad row estimates and expensive sorts. Then I would look at indexes, whether statistics are stale and need an analyze, and at locking or bloat using the system views. In practice we found a missing composite index on customer and created date, added it concurrently, and the query dropped from seconds to milliseconds."),
         ("Can you describe how you would design a rate limiter for a public API?",
          "I would start from the requirements, per client limits and low latency. A token bucket is a good fit because it allows short bursts while enforcing an average rate. I would keep the counters in Redis with atomic scripts so multiple API instances share state, return the standard retry after headers, and fail open or closed depending on how critical the endpoint is. Limits would be configurable per plan."),
         ("Tell me about a time you disagreed with a teammate on a technical decision.",
          "A colleague wanted to introduce a new graph database for a feature that really only needed a few joins. I asked us to write down the access patterns and measure a prototype on PostgreSQL first. The numbers showed the relational approach was fast enough, so we avoided the operational cost of a new system. He was fine with it, because the decision was based on data rather than opinions."),
         ("How do you approach testing for services that depend on many other services?",
          "I follow a pyramid. Lots of fast unit tests around the business logic, integration tests against real PostgreSQL and Kafka in containers, and a small set of contract tests so that teams can change their services without breaking consumers. End to end tests are few and focus on critical journeys. We also run canary releases and monitor error budgets, because production is the final test."),
         ("Great. Do you have any questions for me about the role or the team?",
          "Yes, thank you. I would like to know how the team handles on call and incident reviews, and what the biggest technical challenge is for the next six months. I am also curious how much time engineers get for improving the platform rather than only delivering features."),
     ]},
    {"name": "Sim Candidate Two", "title": "Data Engineer",
     "jd": "Data engineer to build batch and streaming pipelines. Requirements: SQL, Python, Spark, Airflow, data modelling, data quality, "
           "cloud warehouses, communication. 3+ years of experience.",
     "skills": "SQL, Python, Spark, Airflow, data modelling, data quality",
     "resume": "Data engineer, 4 years. SQL, Python, Spark, Airflow, Snowflake. Built a lakehouse and data quality framework.",
     "turns": [
         ("Welcome. Please introduce yourself and tell me about the data platform you worked on most recently.",
          "Thanks. I am a data engineer with four years of experience. Most recently I built a lakehouse for a retail company. Raw files landed in object storage, Spark jobs cleaned and modelled them, Airflow orchestrated everything, and analysts queried the curated tables in Snowflake. I also introduced automated data quality checks that caught most issues before dashboards were affected."),
         ("What is the difference between a star schema and a normalised model, and when would you use each?",
          "A normalised model reduces redundancy and is good for transactional systems where writes and consistency matter. A star schema has a central fact table with measures and surrounding dimension tables. It duplicates some data on purpose, which makes analytical queries simpler and faster. For reporting I choose a star schema, and I keep slowly changing dimensions with effective dates so history is preserved."),
         ("Your Spark job suddenly takes three times longer than last week. How do you find out why?",
          "I start in the Spark UI. I compare stage durations and look for skew, where a few tasks take far longer than others, or for large shuffles and spills to disk. I also check whether the input volume grew, whether a join changed from broadcast to sort merge, and whether the cluster had fewer executors. Often salting the skewed key or broadcasting a small table fixes it."),
         ("How do you make sure an Airflow pipeline is safe to rerun?",
          "Every task has to be idempotent. I write to partitioned locations using overwrite by partition, or use merge statements keyed on a business identifier, so running the same date twice gives the same result. Tasks take the logical date as a parameter rather than using the current time. I also set retries with backoff, and sensors with timeouts so that stuck upstream data raises an alert."),
         ("Tell me about a data quality problem that reached production and what you did about it.",
          "A vendor changed a date format without notice and our revenue dashboard dropped sharply. We traced it within an hour, backfilled the affected partitions, and told the business what had happened. Afterwards I added schema and range checks at ingestion with quarantine tables for bad rows, plus freshness alerts. The next vendor change was caught automatically before it reached any report."),
         ("Suppose a stakeholder asks for a metric you believe is defined ambiguously. How do you handle it?",
          "I would meet them and ask for a concrete example and the decision the metric supports. Then I write the definition down with edge cases, such as refunds and time zones, and get it confirmed by the owner. I publish it in a shared metrics layer with documentation so that every team uses the same number. That prevents two dashboards from showing different answers."),
         ("When would you choose streaming over batch processing?",
          "When the business value depends on low latency, for example fraud detection or live inventory. Streaming adds complexity with late data, exactly once semantics and state management, so I only use it when hourly or daily batches are not good enough. For most reporting a well designed batch pipeline is cheaper and easier to operate, and I sometimes combine both in a lambda style design."),
         ("Last question. What would you like to learn in this role?",
          "I would like to go deeper into streaming systems and cost optimisation of cloud warehouses. I also enjoy mentoring, so I would be happy to help analysts write better models. Could you tell me how the data team measures the reliability of its pipelines?"),
     ]},
    {"name": "Sim Candidate Three", "title": "DevOps Engineer",
     "jd": "DevOps engineer to run CI/CD and cloud infrastructure. Requirements: Linux, Terraform, Kubernetes, CI/CD, monitoring, "
           "incident response, security basics, scripting. 4+ years of experience.",
     "skills": "Linux, Terraform, Kubernetes, CI/CD, monitoring, incident response",
     "resume": "DevOps engineer, 5 years. Terraform, Kubernetes, GitHub Actions, Prometheus, AWS. Reduced deploy time from hours to minutes.",
     "turns": [
         ("Good morning. Tell me a little about yourself and your experience with infrastructure as code.",
          "Good morning. I have five years in DevOps. I manage our AWS estate with Terraform, using modules and remote state with locking, and every change goes through pull requests with a plan posted for review. That brought drift under control, and together with a faster pipeline we reduced deployment time from a few hours to about fifteen minutes."),
         ("How would you design a CI/CD pipeline for a microservice that must deploy without downtime?",
          "The pipeline builds and tests the code, scans the image and dependencies, then pushes a versioned image. Deployment uses a rolling or blue green strategy on Kubernetes with readiness probes, so traffic only reaches healthy pods. I add automated smoke tests after the rollout, and an automatic rollback if the error rate or latency crosses a threshold. Database changes are made backward compatible."),
         ("A pod keeps restarting in Kubernetes. Walk me through how you would debug it.",
          "I describe the pod to see events and the last state, then check the logs of the previous container. Crash loop back off usually means an application error, a failing liveness probe, a missing configuration or secret, or an out of memory kill. I compare resource limits with actual usage, test the probes, and if needed run an ephemeral debug container to inspect the environment."),
         ("What metrics and alerts would you set up for a new production service?",
          "I use the four golden signals, latency, traffic, errors and saturation. Prometheus collects the metrics and Grafana shows dashboards. Alerts should be tied to user impact, like error rate and slow requests against an objective, rather than to every cpu spike, to avoid alert fatigue. Each alert links to a runbook, and we review noisy alerts regularly."),
         ("Tell me about the worst production incident you handled.",
          "A bad configuration change exhausted the database connection pool and the whole checkout failed. I took the incident commander role, we rolled back the change within twenty minutes, and communicated status to the business every fifteen minutes. In the review we wrote a blameless report, added a connection pool alert and made configuration changes go through the same canary process as code."),
         ("How do you keep secrets safe in a pipeline and in Kubernetes?",
          "Secrets never live in the repository. I store them in a managed secrets service and inject them at runtime, using short lived credentials and role based access wherever possible. In Kubernetes I enable encryption at rest, restrict access with least privilege roles, and rotate keys regularly. The pipeline also scans commits for leaked secrets and fails the build if one is found."),
         ("How would you reduce cloud costs without hurting reliability?",
          "First get visibility with tags and cost reports per team. Then right size instances using real utilisation, use autoscaling, move steady workloads to reserved capacity and fault tolerant ones to spot instances, and delete idle resources. I would always check the effect on latency and error budgets before and after, so savings never come at the expense of reliability."),
         ("Thank you. Is there anything you would like to ask us?",
          "Yes. I would like to understand your release frequency today and how the platform team works with developers. I am also interested in whether you plan to adopt a service mesh or keep the current setup. Thank you for your time."),
     ]},
]


# ----------------------------------------------------------------------------- audio helpers
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise SystemExit("ffmpeg not found: install ffmpeg or `pip install imageio-ffmpeg`") from exc


def ps(script: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("PowerShell failed: " + (r.stderr or r.stdout)[-400:])
    return r.stdout


def pick_voices() -> tuple[str, str]:
    """(interviewer voice, candidate voice): two different installed SAPI voices, preferring a male and a female one."""
    out = ps("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
             "$s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Gender }")
    voices = [tuple(x.strip().split("|")) for x in out.splitlines() if "|" in x]
    if len(voices) < 2:
        raise SystemExit("Need at least two installed Windows SAPI voices (Settings > Time & language > Speech).")
    male = next((v[0] for v in voices if v[1] == "Male"), None)
    female = next((v[0] for v in voices if v[1] == "Female"), None)
    if male and female:
        return male, female
    return voices[0][0], voices[1][0]


def synth_lines(lines: list[dict], work: Path, rate: int) -> None:
    """lines: [{voice, text}] -> work/line_XXXX.wav (16 kHz 16-bit mono), one PowerShell process for all lines."""
    spec = [{"voice": x["voice"], "text": x["text"], "path": str(work / f"line_{k:04d}.wav")} for k, x in enumerate(lines)]
    jf = work / "lines.json"
    jf.write_text(json.dumps(spec), encoding="utf-8")
    script = f'''
Add-Type -AssemblyName System.Speech
$items = Get-Content -Raw -Encoding UTF8 "{jf}" | ConvertFrom-Json
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = {rate}
foreach ($it in $items) {{
  $s.SelectVoice($it.voice)
  $s.SetOutputToWaveFile($it.path, $fmt)
  $s.Speak($it.text)
  $s.SetOutputToNull()
}}
'''
    ps(script)


def build_conversation(turns: list[tuple[str, str]], voices: tuple[str, str], work: Path, rate: int) -> tuple[Path, list[dict]]:
    """Synthesise all turns and concatenate with short gaps. Returns (wav path, truth [{start,end,speaker,text}])."""
    lines = []
    for q, a in turns:
        lines += [{"voice": voices[0], "text": q, "speaker": "interviewer"}, {"voice": voices[1], "text": a, "speaker": "candidate"}]
    synth_lines(lines, work, rate)
    out = work / "clean.wav"
    truth, t = [], 0.0
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        silence = b"\x00\x00" * int(16000 * GAP_SEC)
        for k, ln in enumerate(lines):
            with wave.open(str(work / f"line_{k:04d}.wav"), "rb") as r:
                if (r.getframerate(), r.getnchannels(), r.getsampwidth()) != (16000, 1, 2):
                    raise RuntimeError(f"unexpected SAPI wav format for line {k}")
                frames = r.readframes(r.getnframes())
                dur = r.getnframes() / 16000
            w.writeframes(frames)
            w.writeframes(silence)
            truth.append({"start": t, "end": t + dur, "speaker": ln["speaker"], "text": ln["text"]})
            t += dur + GAP_SEC
    return out, truth


def run_ffmpeg(args: list[str]) -> None:
    r = subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + (r.stderr or "")[-300:])


def to_mp3(src: Path, dst: Path) -> None:
    run_ffmpeg(["-i", str(src), "-ac", "1", "-ar", "16000", "-b:a", "64k", str(dst)])


def add_noise(src: Path, dst: Path) -> None:
    """Mix pink background noise (ffmpeg anoisesrc) under the speech."""
    run_ffmpeg(["-i", str(src), "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.5:sample_rate=16000",
                "-filter_complex", "[1:a]volume=0.12[n];[0:a][n]amix=inputs=2:duration=first:dropout_transition=0[o]",
                "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(dst)])


# ----------------------------------------------------------------------------- API helpers
class Api:
    def __init__(self, base: str, user: str, password: str):
        self.c = httpx.Client(base_url=base.rstrip("/"), timeout=120)
        r = self.c.post("/api/auth/login", json={"username": user, "password": password})
        if r.status_code != 200:
            raise SystemExit(f"Login failed ({r.status_code}): {r.text[:200]}")
        self.c.headers["Authorization"] = "Bearer " + r.json()["access_token"]

    def call(self, method: str, path: str, **kw):
        r = self.c.request(method, "/api" + path, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {str(detail)[:300]}")
        return r.json()


def label_accuracy(segments: list[dict], truth: list[dict]) -> dict:
    """Compare each transcribed segment's label with the speaker talking at the segment's midpoint."""
    ok = total = 0
    conf = {("interviewer", "interviewer"): 0, ("interviewer", "candidate"): 0, ("candidate", "interviewer"): 0, ("candidate", "candidate"): 0}
    for i, sg in enumerate(segments):
        if sg.get("start_sec") is None:
            continue
        nxt = segments[i + 1].get("start_sec") if i + 1 < len(segments) else None
        end = nxt if nxt is not None else sg["start_sec"] + 3
        mid = (sg["start_sec"] + max(sg["start_sec"] + 0.5, min(end, sg["start_sec"] + 8))) / 2
        spk = next((t["speaker"] for t in truth if t["start"] - 0.3 <= mid <= t["end"] + GAP_SEC), None)
        if spk is None:
            continue
        total += 1
        ok += spk == sg["speaker"]
        conf[(spk, sg["speaker"])] += 1
    return {"segments": total, "correct": ok, "accuracy_pct": round(100 * ok / total, 1) if total else None,
            "confusion": {f"truth {a} -> labelled {b}": n for (a, b), n in conf.items()}}


def wait_recording(api: Api, iid: str, timeout_min: float) -> dict:
    end, last = time.time() + timeout_min * 60, ""
    while time.time() < end:
        st = api.call("GET", f"/interview/interviews/{iid}/recording")
        line = f"  recording: {st.get('status')} {st.get('percent', 0)}% {st.get('stage', '')}"
        if line != last:
            print(line, flush=True)
            last = line
        if st.get("status") == "done":
            return st
        if st.get("status") == "failed":
            raise RuntimeError("recording failed: " + str(st.get("error")))
        time.sleep(4)
    raise RuntimeError("timed out waiting for the recording to be processed")


def wait_evaluation(api: Api, iid: str, run_id: str, timeout_min: float = 15) -> dict | None:
    end = time.time() + timeout_min * 60
    while time.time() < end:
        iv = api.call("GET", f"/interview/interviews/{iid}")
        run = api.call("GET", f"/runs/{run_id}")
        if run.get("status") == "failed":
            raise RuntimeError("evaluation run failed: " + str(run.get("error")))
        if iv.get("evaluation") and run.get("status") in ("waiting_approval", "completed"):
            return iv["evaluation"]
        time.sleep(4)
    return None


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="pass@123")
    ap.add_argument("--out", default=None, help="work directory (default: a temp dir)")
    ap.add_argument("--only", type=int, choices=(1, 2, 3), help="run just one of the three interviews")
    ap.add_argument("--no-eval", action="store_true", help="skip the evaluation step")
    ap.add_argument("--keep", action="store_true", help="keep the generated audio files")
    ap.add_argument("--timeout", type=float, default=40, help="minutes to wait per recording")
    ap.add_argument("--rate", type=int, default=-3, help="SAPI speech rate -10..10 (default -3: slower, to reach ~4.5-5 min)")
    a = ap.parse_args()
    if sys.platform != "win32":
        sys.exit("This script needs Windows (SAPI text-to-speech).")

    base = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="sim_interviews_"))
    base.mkdir(parents=True, exist_ok=True)
    voices = pick_voices()
    print(f"Voices: interviewer = {voices[0]}, candidate = {voices[1]}\nWork dir: {base}")
    api = Api(a.base_url, a.user, a.password)
    results = []
    for n, sc in enumerate(SCRIPTS, 1):
        if a.only and a.only != n:
            continue
        print(f"\n=== Interview {n}: {sc['title']}{' (with background noise)' if n == 3 else ''}")
        work = base / f"iv{n}"
        work.mkdir(exist_ok=True)
        try:
            wav, truth = build_conversation(sc["turns"], voices, work, a.rate)
            dur = truth[-1]["end"]
            print(f"  synthesised {len(truth)} turns, {dur / 60:.1f} min")
            if dur < 240:
                print("  note: shorter than 4 minutes; lower --rate (e.g. -4) to slow the voices down")
            final = work / f"interview_{n}.mp3"
            if n == 3:
                add_noise(wav, final)
            else:
                to_mp3(wav, final)
            iv = api.call("POST", "/interview/interviews/intake", json={
                "name": sc["name"], "job_title": sc["title"], "job_description": sc["jd"], "skills": sc["skills"],
                "resume_text": sc["resume"]})
            iid = iv["id"]
            print(f"  created test interview {iid}")
            with open(final, "rb") as fh:
                api.call("POST", f"/interview/interviews/{iid}/recording", files={"file": (final.name, fh, "audio/mpeg")})
            wait_recording(api, iid, a.timeout)
            detail = api.call("GET", f"/interview/interviews/{iid}")
            segs = [s for s in detail.get("segments", []) if s.get("source") == "recording"]
            acc = label_accuracy(segs, truth)
            print(f"  speaker-label accuracy: {acc['accuracy_pct']}% ({acc['correct']}/{acc['segments']} segments)")
            for k, v in acc["confusion"].items():
                print(f"    {k}: {v}")
            res = {"interview": n, "id": iid, "duration_min": round(dur / 60, 1), "accuracy": acc, "evaluation": None}
            if not a.no_eval:
                print("  running evaluation ...")
                run = api.call("POST", f"/interview/interviews/{iid}/evaluate", json={})
                ev = wait_evaluation(api, iid, run["id"])
                if ev:
                    res["evaluation"] = {k: ev.get(k) for k in ("overall_score", "recommendation", "level_demonstrated", "role_level",
                                                                 "level_vs_role", "coverage", "summary")}
                    print(f"  evaluation: overall {ev.get('overall_score')}/5, recommendation {ev.get('recommendation')}, "
                          f"level {ev.get('level_demonstrated')} (role expects {ev.get('role_level')})")
                    print("  summary: " + str(ev.get("summary") or "")[:600])
                    for c in ev.get("competencies") or []:
                        print(f"    - {c.get('name')}: {c.get('score')} (confidence {c.get('confidence')})")
                else:
                    print("  evaluation did not finish within the timeout")
            results.append(res)
        except Exception as exc:  # noqa: BLE001
            print(f"  FAILED: {exc}")
            results.append({"interview": n, "error": str(exc)})
        finally:
            if not a.keep:
                shutil.rmtree(work, ignore_errors=True)

    print("\n=== Summary")
    accs = [r["accuracy"]["accuracy_pct"] for r in results if r.get("accuracy", {}).get("accuracy_pct") is not None]
    for r in results:
        if "error" in r:
            print(f"  interview {r['interview']}: FAILED - {r['error'][:120]}")
        else:
            ev = r["evaluation"] or {}
            print(f"  interview {r['interview']}: {r['duration_min']} min, labels {r['accuracy']['accuracy_pct']}%, "
                  f"overall {ev.get('overall_score', '-')}, recommendation {ev.get('recommendation', '-')}")
    if accs:
        print(f"  average speaker-label accuracy: {sum(accs) / len(accs):.1f}%")
    if not a.keep and not a.out:
        shutil.rmtree(base, ignore_errors=True)
    return 0 if all("error" not in r for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
