#!/usr/bin/env python3
"""VeriSense AI Step 10. Run from VeriSense-Recovery/llm/ollama_step10.py, on Ubuntu x86-64.

This smoke test asks a real local model for sensor alert codes. It never reads
the ML splits, changes a replay decision, or sends a prompt to a cloud service.
It downloads the pinned Linux release and a public model on the first run.
"""
from __future__ import annotations

import contextlib
import csv
import datetime as dt
import hashlib
import http.client
import json
import os
import platform
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path.home() / ".local" / "share" / "verisense-ollama"
MODELS = Path.home() / ".ollama" / "models"
VERSION = "0.40.26"
RELEASE = f"https://github.com/ollama/ollama/releases/download/v{VERSION}/ollama-linux-amd64.tar.zst"
N_BYTES = 1_757_318_934
SHA256 = "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d"
MODEL = "qwen3:4b"
REFERENCE_DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
CASES = [(27, 94), (35, 79), (35, 80), (36, 79), (36, 80), (20, 40), (40, 45), (41, 95)]
SCHEMA = {"type": "object", "required": ["alert_code"], "additionalProperties": False,
          "properties": {"alert_code": {"type": "integer", "enum": [0, 1, 2, 3]}}}
SYSTEM = ("You are a sensor alert calculator. Compute a new code for this reading. "
          "Start with 0. Add 1 if temperature is strictly greater than 35 degrees Celsius. "
          "Add 2 if relative humidity is greater than or equal to 80 percent. "
          "Both additions can apply. Return one JSON object with the integer key value "
          "named alert_code. Do not include an explanation.")


FLAGS_SCHEMA = {"type": "object", "required": ["hot", "humid"], "additionalProperties": False,
                "properties": {"hot": {"type": "boolean"}, "humid": {"type": "boolean"}}}
FLAGS_SYSTEM = ("Classify two sensor flags independently. Return one JSON object with two booleans. "
                "hot is true exactly when the temperature is above 35 C, and false otherwise. "
                "humid is true exactly when relative humidity is 80 percent or higher, and false otherwise. "
                "Make both decisions using the current reading.")
MODES = ("direct", "flags")


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fetch_archive(path):
    """Resume an interrupted transfer. Extract only the exact release bytes."""
    if path.exists() and path.stat().st_size > N_BYTES:
        raise RuntimeError(f"Unexpected file size. Inspect {path} before retrying.")
    if not path.exists() or path.stat().st_size < N_BYTES:
        curl = shutil.which("curl")
        print(f"Downloading Ollama {VERSION} for Linux x86-64 (1.76 GB).")
        if not curl:
            from urllib.request import urlopen
            with urlopen(RELEASE, timeout=120) as response, path.open("wb") as dest:
                while block := response.read(4 * 1024 * 1024):
                    dest.write(block)
                    if dest.tell() % (128 * 1024 * 1024) == 0:
                        print(f"  Downloaded {dest.tell() // 2**20} MiB")
        else:
            cmd = [curl, "--disable", "--fail", "--location", "--proto", "=https",
                   "--proto-redir", "=https", "--connect-timeout", "30", "--retry", "3",
                   "--speed-limit", "1024", "--speed-time", "120", "--progress-bar",
                   "--output", str(path)]
            result = subprocess.run(cmd + ["--continue-at", "-", RELEASE])
            if result.returncode == 33:
                subprocess.run(cmd + [RELEASE], check=True)
            else:
                result.check_returncode()
    print("Verifying Ollama archive...")
    if path.stat().st_size != N_BYTES or sha256(path) != SHA256:
        path.unlink()
        raise RuntimeError("Ollama verification failed. The bad download was removed. Retry.")


def install():
    if platform.system() != "Linux" or platform.machine() != "x86_64" or sys.version_info < (3, 12):
        raise RuntimeError("Use the Ubuntu x86-64 environment with Python 3.12 or newer.")
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = CACHE / f"v{VERSION}"
    binary = target / "bin" / "ollama"
    if binary.is_file() and os.access(binary, os.X_OK):
        return binary
    if target.exists():
        raise RuntimeError(f"An incomplete installation exists. Inspect {target}.")
    import zstandard
    archive = CACHE / f"ollama-{VERSION}.tar.zst.part"
    fetch_archive(archive)
    print("Extracting under ~/.local/share/verisense-ollama ...")
    with tempfile.TemporaryDirectory(dir=CACHE) as temp:
        staging = Path(temp) / "release"
        staging.mkdir()
        with archive.open("rb") as source:
            with zstandard.ZstdDecompressor().stream_reader(source) as stream:
                with tarfile.open(fileobj=stream, mode="r|") as bundle:
                    bundle.extractall(staging, filter="data")
        if not os.access(staging / "bin" / "ollama", os.X_OK):
            raise RuntimeError("Missing Ollama executable in the verified release.")
        staging.rename(target)
    archive.unlink()
    return binary


@contextlib.contextmanager
def request(port, route, body=None, timeout=300):
    """Always connect directly to the private loopback port, ignoring proxies."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        data = json.dumps(body).encode() if body is not None else None
        connection.request("GET" if data is None else "POST", "/api/" + route,
                           body=data, headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{route} returned {response.status}: {response.read(600).decode(errors='replace')}")
        yield response
    finally:
        connection.close()


def api(port, route, body=None, timeout=300):
    with request(port, route, body, timeout) as response:
        obj = json.load(response)
    if obj.get("error"):
        raise RuntimeError(str(obj["error"]))
    return obj


@contextlib.contextmanager
def serve(binary, log):
    """Use a separate port and clean up only the server process group we own."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_NO_CLOUD="1",
               OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1",
               OLLAMA_CONTEXT_LENGTH="2048", OLLAMA_MODELS=str(MODELS),
               OLLAMA_NOPRUNE="1")
    with log.open("wb") as logfile:
        proc = subprocess.Popen([str(binary), "serve"], env=env, start_new_session=True,
                                stdout=logfile, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Ollama stopped during startup. See {log}.")
                try:
                    version = api(port, "version", timeout=2)["version"]
                except (OSError, http.client.HTTPException):
                    time.sleep(0.25)
                    continue
                if version != VERSION:
                    raise RuntimeError(f"Unexpected server version {version}.")
                print(f"Ollama {version} ready on loopback.")
                yield port
                return
            raise RuntimeError(f"Local server startup timed out. See {log}.")
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()


def find_model(entries):
    return next((m for m in entries if MODEL in (m.get("name"), m.get("model"))), None)


def pull(port):
    print(f"Downloading {MODEL} (~2.5 GB). Rerun the same command if interrupted.")
    last_bucket = -1
    complete = False
    with request(port, "pull", {"model": MODEL, "stream": True}, timeout=600) as stream:
        for line in stream:
            if not line.strip():
                continue
            msg = json.loads(line)
            if msg.get("error"):
                raise RuntimeError(f"Model pull failed: {msg['error']}")
            total = msg.get("total") or 0
            if total >= 100_000_000:
                bucket = 10 * (msg.get("completed") or 0) // total
                if bucket > last_bucket:
                    print(f"  Model weights {10 * bucket}%")
                    last_bucket = bucket
            if msg.get("status") == "success":
                complete = True
    if not complete:
        raise RuntimeError("Incomplete model pull. Run the command again to resume.")


def local_model(port):
    entry = find_model(api(port, "tags")["models"])
    if entry is None:
        pull(port)
        entry = find_model(api(port, "tags")["models"])
    if not entry or not entry.get("digest") or entry.get("remote_host") or entry.get("remote_model"):
        raise RuntimeError(f"No verified local tag for {MODEL} found.")
    digest = entry["digest"].removeprefix("sha256:")
    print(f"Local model {MODEL} | digest {digest[:12]}")
    if digest != REFERENCE_DIGEST:
        print("Model digest differs from the reference run. Compare these runs separately.")
    return digest


def gpu_info():
    exe = shutil.which("nvidia-smi")
    if not exe and Path("/usr/lib/wsl/lib/nvidia-smi").is_file():
        exe = "/usr/lib/wsl/lib/nvidia-smi"
    if exe:
        try:
            return subprocess.check_output([exe, "--query-gpu=name,driver_version,memory.total",
                                            "--format=csv,noheader"], text=True, timeout=10,
                                           stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def parse_code(text, mode="direct"):
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    if mode == "flags":
        if set(obj) != {"hot", "humid"} or any(type(v) is not bool for v in obj.values()):
            return None
        # The encoder receives only the model flags. It cannot see the sensors.
        return int(obj["hot"]) + 2 * int(obj["humid"])
    if mode != "direct" or set(obj) != {"alert_code"}:
        return None
    code = obj["alert_code"]
    return code if type(code) is int and 0 <= code <= 3 else None


def task(temp, humidity, mode="direct"):
    schema, system = (SCHEMA, SYSTEM) if mode == "direct" else (FLAGS_SCHEMA, FLAGS_SYSTEM)
    return {"model": MODEL, "stream": False, "think": False, "keep_alive": "5m",
            "format": schema, "options": {"temperature": 0, "seed": 7229, "num_ctx": 2048,
                                           "num_predict": 64},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": f"Temperature {temp} C. Relative humidity {humidity}%."}]}


def run_cases(port, output, check, mode):
    print(f"\n{mode.upper()} | {len(CASES)} readings | one independent chat per reading")
    print("  Case   Temp    RH   Answer   Rule   Decision   Time (s)")
    observations = []
    with (output / f"{mode}.jsonl").open("x", encoding="utf-8") as trace:
        for i, (temp, humidity) in enumerate(CASES, start=1):
            body = task(temp, humidity, mode)
            start = time.perf_counter()
            result = api(port, "chat", body)
            elapsed = time.perf_counter() - start
            if result.get("done") is not True or result.get("model") != MODEL:
                raise RuntimeError("Incomplete response or unexpected model identity.")
            raw = result["message"]["content"]
            code = parse_code(raw, mode)
            allowed = check(temp, humidity, code)
            expected = int(temp > 35) + 2 * int(humidity >= 80)
            decision = "ALLOW" if allowed else "BLOCK"
            item = dict(mode=mode, case=i, temperature_c=temp, humidity_pct=humidity, request=body,
                        response=result, proposed=code, expected=expected, decision=decision,
                        wall_seconds=round(elapsed, 6))
            trace.write(json.dumps(item, ensure_ascii=False) + "\n")
            trace.flush()
            observations.append(item)
            shown = code if code is not None else "invalid"
            print(f"{i:6} {temp:6} {humidity:5} {str(shown):>8} {expected:6}   {decision:<8} {elapsed:8.2f}")
    return observations


def main():
    sys.path.insert(0, str(ROOT))
    if not (ROOT / "my_first_check.py").is_file():
        raise RuntimeError("Place this file inside VeriSense-Recovery/llm/.")
    from my_first_check import sensor_ok
    if sensor_ok(27, 94, 3) or not sensor_ok(27, 94, 2):
        raise RuntimeError("The existing VeriSense AI sensor check failed its local control.")
    binary = install()
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(dir=runs, prefix="step10-"))
    print("Run folder:", output.relative_to(ROOT))
    gpu = gpu_info()
    print("NVIDIA device:", gpu or "unconfirmed")
    with serve(binary, output / "ollama.log") as port:
        digest = local_model(port)
        print("The first call also loads the model. The two methods use the same readings.")
        print("Direct proposes a code. Flags proposes two booleans that Python encodes.")
        groups = {mode: run_cases(port, output, sensor_ok, mode) for mode in MODES}
        loaded = find_model(api(port, "ps")["models"])
        vram = loaded.get("size_vram") if loaded else None
        if loaded and loaded.get("digest") and loaded["digest"].removeprefix("sha256:") != digest:
            raise RuntimeError("Loaded model differs from the recorded tag.")
    with (output / "comparison.csv").open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["case", "temperature_c", "humidity_pct", "expected",
                         "direct", "direct_decision", "flags", "flags_decision"])
        for direct, flags in zip(groups["direct"], groups["flags"], strict=True):
            writer.writerow([direct["case"], direct["temperature_c"], direct["humidity_pct"],
                             direct["expected"], direct["proposed"], direct["decision"],
                             flags["proposed"], flags["decision"]])
    scores = {}
    for mode, rows in groups.items():
        correct = sum(row["decision"] == "ALLOW" for row in rows)
        invalid = sum(row["proposed"] is None for row in rows)
        codes = sorted({row["proposed"] for row in rows if row["proposed"] is not None})
        scores[mode] = dict(calls=len(rows), correct=correct, blocked=len(rows)-correct,
                            invalid=invalid, distinct_codes=codes,
                            generation_tokens=sum(r["response"].get("eval_count", 0) for r in rows),
                            wall_seconds=round(sum(r["wall_seconds"] for r in rows), 6))
    report = dict(experiment="VeriSense AI Step 10 local sensor smoke test", model=MODEL,
                  model_digest=digest, reference_digest_match=(digest == REFERENCE_DIGEST),
                  ollama_version=VERSION, release_url=RELEASE, release_sha256=SHA256,
                  python=platform.python_version(), architecture=platform.machine(),
                  finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                  nvidia_device=gpu, size_vram_bytes=vram, methods=scores,
                  evaluation="Eight fixed examples. No ML split, replay or repair.",
                  script_sha256=sha256(Path(__file__)), rule_sha256=sha256(ROOT / "my_first_check.py"))
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if vram is None:
        print("Model GPU memory: unconfirmed")
    elif vram == 0:
        print("Model GPU memory: 0 MiB (CPU run)")
    else:
        print(f"Model GPU memory: {vram / 2**20:.0f} MiB (GPU memory allocated)")
    for mode, s in scores.items():
        print(f"{mode:7} | Correct: {s['correct']}/{s['calls']} | Blocked: {s['blocked']} "
              f"| Invalid: {s['invalid']} | Codes: {s['distinct_codes']}")
        if len(s["distinct_codes"]) == 1:
            print(f"  Warning: {mode} produced the same code for every valid answer.")
    print("Saved:", output.relative_to(ROOT), "(summary.json, comparison.csv, direct.jsonl, flags.jsonl, ollama.log)")
    print("The rule only grades proposals. No replay, repair or ML test split used.")
    if any(s["invalid"] == s["calls"] for s in scores.values()):
        raise RuntimeError("A method returned no valid structured answers. Inspect the traces.")
    print("VERISENSE_STEP10_OK")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run the same command again to retry.")
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError,
            tarfile.TarError, http.client.HTTPException) as exc:
        sys.exit(f"STEP10_ERROR: {exc}")

