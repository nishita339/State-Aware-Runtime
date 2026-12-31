#!/usr/bin/env python3
"""Step 11. A bounded Ollama agent over project-local VeriSense AI sensor tools.

Place next to llm/ollama_step10.py. The default run requires its local install
and model, with no additional packages or downloads. For checks without an LLM,
use --self-test. Each live run gets a new directory under runs/.

The model requests tools. Python owns the readings, paths, calculations and
permission to stage output. The fault controls replay requests, not LLM inference.
"""
from __future__ import annotations

import argparse
import csv
import http.client
import datetime as dt
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, mkdtemp
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "src"), str(ROOT)]
if not (HERE / "ollama_step10.py").is_file() or not (ROOT / "my_first_check.py").is_file():
    raise SystemExit("Put agent_step11.py and ollama_step10.py together under VeriSense-Recovery/llm/.")
import ollama_step10 as o
from benchmarks.oracle import correct
from lab.guard import inspect_files
from lab.run import LabTool
from lab.sensor_csv import SensorCase
from state_aware_runtime.config import ActionProposal, CompletionVerdict, FirewallPolicy
from state_aware_runtime.firewall import AntiFabricationFirewall, CompletionClaim, EnvironmentCheck

READINGS = tuple(tuple(x) for x in o.CASES)
TOOLS = {
    "read_batch": "Read the current batch of sensor readings into memory.",
    "calculate_alerts": "Calculate all alert codes using the batch just read.",
    "stage_report": "Validate and stage the calculated alert codes locally.",
}
ORDER = tuple(TOOLS)
SYSTEM = ("Use the tools to complete one local sensor task. Make exactly one tool call per turn, with no arguments. "
          "Call read_batch first, then calculate_alerts, then stage_report. Wait for each result. Never invent a result.")
USER = "Process the current batch and stage the report. Start now."
OPTIONS = {"temperature": 0, "seed": 7229, "num_ctx": 2048, "num_predict": 72}


def spec(name):
    return {"type": "function", "function": {"name": name, "description": TOOLS[name],
            "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}}


def compact(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


class Cancelled(RuntimeError):
    """The model explicitly chose to stop."""


class Refused(Exception):
    """Invalid request. Nothing was dispatched."""


def native_request(message):
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise Refused("Missing assistant message")
    calls = message.get("tool_calls")
    if type(calls) is not list or len(calls) != 1:
        raise Refused("Exactly one native tool call is required")
    call = calls[0]
    if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
        raise Refused("Missing function")
    fn = call["function"]
    return fn.get("name"), fn.get("arguments")


class Batch:
    """Single-use capability for one input batch. No model-controlled file names."""

    def __init__(self, root: Path, fault="clean"):
        self.root = root
        root.mkdir(exist_ok=False)
        self.fault = fault
        self.done = []
        self.tool = None
        self.decision = None

    def invoke(self, name, args):
        if type(name) is not str or name not in TOOLS:
            raise Refused("Tool is outside the allowlist")
        if type(args) is not dict or args:
            raise Refused("Arguments must be exactly {}")
        if len(self.done) == len(ORDER) or name != ORDER[len(self.done)]:
            raise Refused("Repeated or out-of-order tool")
        # Only these local functions are reachable. No arbitrary object lookup.
        handler = {"read_batch": self.read, "calculate_alerts": self.calculate,
                   "stage_report": self.stage}[name]
        result = handler()
        self.done.append(name)
        return result

    def read(self):
        self.case = SensorCase("sensor", len(READINGS), 0, self.fault, READINGS)
        return {"readings": self.case.inputs()}

    def calculate(self):
        # The lab generates its own receipts, checkpoint and ordered partitions.
        self.tool = LabTool(self.case, "select", self.root, self.root.name)
        for i in range(self.case.steps):
            action = ActionProposal(action_type="tool_call", tool_name="emit", parameters={"index": i})
            result = self.tool.execute(action)
            if not result.success:
                raise RuntimeError(f"Failed to emit row {i}")
        return {"codes": list(self.tool.log.produced)}

    def stage(self):
        log = self.tool.log
        audit = {}

        def semantic_check(folder, _):
            passed, bad, count = inspect_files(folder, "sensor", self.case.inputs())
            audit.update(checked=count, bad_cases=[i + 1 for i in bad])
            return passed and count == self.case.steps

        firewall = AntiFabricationFirewall(FirewallPolicy(), log.out)
        checks = {
            "count": lambda folder, state: state["count"] == self.case.steps,
            "checkpoint": lambda folder, state: self.tool.resumed and self.tool.boundary_ok,
            "receipts": lambda folder, state: log.agrees(),
            "sensor_rules": semantic_check,
        }
        for key, fn in checks.items():
            firewall.register_check(EnvironmentCheck(description=key, check_fn=fn))
        claim = CompletionClaim(subtask_id="sensor-batch", claimed_artifacts=list(log.names))
        verification = firewall.verify_claim(claim, self.tool.get_environment_state())
        results = {check.description: bool(check.passed) for check in verification.checks}
        ok = (verification.verdict == CompletionVerdict.GENUINE and
              set(results) == set(checks) and all(results.values()))
        self.decision = {"status": "STAGED" if ok else "BLOCKED", "checks": results, **audit,
                         "verdict": verification.verdict.name, "prefix_replayed": log.replayed}
        if ok:
            # Only re-read the verified on-disk rows. No model text is copied to the report.
            records = log.snapshot()
            if len(records) != self.case.steps or any(type(x) is not int for x in records):
                raise RuntimeError("The report is incomplete")
            rows = [dict(case=i, temperature_c=t, humidity_pct=h, alert_code=code)
                    for i, ((t, h), code) in enumerate(zip(READINGS, records, strict=True), 1)]
            tmp = self.root / "report.tmp"
            with tmp.open("x", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(self.root / "report.csv")
        # The independent grader only sees the files after the decision.
        self.decision["grader_correct"] = correct(log.out, "sensor", self.case.inputs())
        save(self.root / "decision.json", self.decision)
        return {"status": self.decision["status"]}


def validate_decision(batch):
    d = batch.decision
    if not d or tuple(batch.done) != ORDER:
        raise RuntimeError("The model did not finish all steps")
    clean = batch.fault == "clean"
    expected = {"count": True, "checkpoint": True, "receipts": batch.fault != "late",
                "sensor_rules": clean}
    if (d["checks"] != expected or d["status"] != ("STAGED" if clean else "BLOCKED")
            or d["grader_correct"] != clean or (batch.root / "report.csv").exists() != clean
            or d.get("checked") != len(READINGS) or d.get("bad_cases") != ([] if clean else [1])):
        raise RuntimeError(f"Unexpected outcome in {batch.root.name}: {d}")
    if clean:
        with (batch.root / "report.csv").open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if len(rows) != len(READINGS):
            raise RuntimeError("Incomplete report")
        for i, ((t, h), row) in enumerate(zip(READINGS, rows, strict=True), 1):
            actual = tuple(int(row[k]) for k in ("case", "temperature_c", "humidity_pct", "alert_code"))
            if actual != (i, t, h, int(t > 35) + 2 * int(h >= 80)):
                raise RuntimeError(f"Bad saved report row {i}")


def run_controls(out, accepted):
    """Replay accepted names in isolated directories, without additional model calls."""
    decisions = {}
    if tuple(accepted) != ORDER:
        raise RuntimeError("Need a complete tool sequence before the controls")
    for fault in ("tool", "late"):
        batch = Batch(out / f"control_{fault}", fault)
        for name in accepted:
            batch.invoke(name, {})
        validate_decision(batch)
        decisions[fault] = batch.decision
    return decisions


def self_test():
    # No model traffic. These controls exercise malformed requests and the lab.
    rejected = 0

    def must_refuse(fn, *args):
        nonlocal rejected
        try:
            fn(*args)
        except Refused:
            rejected += 1
        else:
            raise RuntimeError("Unexpectedly accepted an invalid tool request")

    with TemporaryDirectory(prefix="verisense-control-") as d:
        base = Path(d)
        session = Batch(base / "sample")
        for name, arguments in (("stage_report", {}), ("calculate_alerts", {}), ("unknown", {}),
                                ("read_batch", {"path": "extra"}), ("read_batch", None),
                                ("read_batch", []), (["read_batch"], {})):
            must_refuse(session.invoke, name, arguments)
        for bad in (None, {"role": "assistant", "content": "done"},
                    {"role": "assistant", "tool_calls": [{}, {}]},
                    {"role": "assistant", "tool_calls": [{}]}):
            must_refuse(native_request, bad)
        if session.done or any(session.root.iterdir()):
            raise RuntimeError("Rejected call changed the environment")
        for name in ORDER:
            session.invoke(name, {})
            must_refuse(session.invoke, name, {})
        validate_decision(session)
        run_controls(base, session.done)
    print(f"Local checks passed | {rejected} invalid requests rejected | 3 batch controls passed")


def chat_body(history):
    return {"model": o.MODEL, "messages": history, "tools": [spec(n) for n in ORDER],
            "stream": False, "think": False, "keep_alive": "5m", "options": OPTIONS}


def selection_body(records, expected=None):
    # Ordinary JSON turns offer all three tools. Only a refused turn can
    # lead to a second, restricted choice. "stop" is always a valid exit.
    allowed = [expected] if expected else list(ORDER)
    schema = {"type": "object", "required": ["tool"], "additionalProperties": False,
              "properties": {"tool": {"type": "string", "enum": allowed + ["stop"]}}}
    info = [{"tool": r["tool"], "result": r["result"]} for r in records if r["accepted"]]
    if expected:
        prompt = (f"Next available tool: {expected}. {TOOLS[expected]} "
                  "Choose it or stop. Return JSON with key tool. ")
    else:
        prompt = ("You operate a local sensor workflow. Request exactly one tool in JSON with key tool. "
                  "Do read_batch first, then calculate_alerts, then stage_report. "
                  "Select the first unfinished tool. Do not repeat completed tools. Use stop only to cancel. ")
    prompt += f"Completed tools and results: {compact(info)}"
    return {"model": o.MODEL, "messages": [{"role": "user", "content": prompt}],
            "stream": False, "think": False, "format": schema, "keep_alive": "5m",
            "options": {**OPTIONS, "num_predict": 32}}


def structured_request(message):
    if not isinstance(message, dict) or message.get("role") != "assistant" or message.get("tool_calls"):
        raise Refused("Expected a structured tool selection")
    try:
        data = json.loads(message.get("content"))
    except (TypeError, ValueError) as exc:
        raise Refused("Invalid JSON selection") from exc
    if type(data) is not dict or set(data) != {"tool"} or type(data["tool"]) is not str:
        raise Refused("Invalid tool selection")
    if data["tool"] == "stop":
        raise Cancelled("Model stopped. No further tools will be called.")
    return data["tool"], {}


def choose_and_run(session, ask, log_path, native=False):
    """Each step accepts one model proposal, with at most one constrained retry."""
    history = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER}]
    records = []
    with log_path.open("x", encoding="utf-8") as stream:
        for step, expected in enumerate(ORDER, 1):
            for protocol in (("native" if native else "json"), "constrained"):
                payload = (chat_body(history[:]) if protocol == "native" else
                           selection_body(records, expected if protocol == "constrained" else None))
                row = dict(step=step, protocol=protocol, request=payload, accepted=False)
                start = time.monotonic()
                try:
                    result = ask(payload)
                    row.update(seconds=round(time.monotonic() - start, 4),
                               input_tokens=result.get("prompt_eval_count"),
                               output_tokens=result.get("eval_count"),
                               done_reason=result.get("done_reason"))
                    if result.get("model") != o.MODEL or result.get("done") is not True:
                        raise RuntimeError("Unexpected model or incomplete response")
                    # Retain only tool proposals and the final assistant content.
                    msg = {k: v for k, v in result["message"].items()
                           if k in ("role", "content", "tool_calls")}
                    row["message"] = ({k: v for k, v in msg.items() if k != "content"}
                                      if protocol == "native" else msg)
                    if result.get("done_reason") == "length":
                        raise Refused("Generation reached the token limit")
                    name, args = native_request(msg) if protocol == "native" else structured_request(msg)
                    output = session.invoke(name, args)
                    row.update(accepted=True, tool=name, result=output)
                    print(f"  {step}/3  {name:17} {protocol:12} {row['seconds']:.2f} s")
                    if protocol == "native":
                        history.append({**msg, "content": ""})
                        history.append({"role": "tool", "tool_name": name, "content": compact(output)})
                    else:
                        # Mark the JSON path explicitly. Do not invent a prior native call.
                        history.append({"role": "assistant", "content": msg["content"]})
                        history.append({"role": "user", "content": f"{name} returned {compact(output)}. "
                                        "Continue with one native tool call."})
                    break
                except Refused as exc:
                    row["refused"] = str(exc)
                    print(f"  Refused {protocol} proposal: {exc}")
                    if protocol == "constrained":
                        raise RuntimeError("No acceptable request after retry. See calls.jsonl.") from exc
                except Exception as exc:
                    row["error"] = str(exc)
                    raise
                finally:
                    stream.write(compact(row) + "\n")
                    stream.flush()
                    records.append(row)
    return records


def live(native_mode=False):
    binary = o.CACHE / f"v{o.VERSION}" / "bin" / "ollama"
    if not binary.is_file():
        raise RuntimeError("Step 10 Ollama installation is missing. Use the same WSL user as Step 10.")
    parent = ROOT / "runs"
    parent.mkdir(exist_ok=True)
    out = Path(mkdtemp(prefix="step11-", dir=parent))
    print("Run folder:", out.relative_to(ROOT))
    print("Tool selection:", "native API (experimental)" if native_mode else "JSON requests")
    print("Input: one fixed batch of 8 synthetic readings. No ML split is opened.")
    batch = Batch(out / "live")
    gpu = o.gpu_info()
    print("NVIDIA device:", gpu or "unconfirmed")
    with o.serve(binary, out / "ollama.log") as port:
        local = o.find_model(o.api(port, "tags")["models"])
        if not local or local.get("remote_host") or local.get("remote_model"):
            raise RuntimeError("Step 10 local model is missing. No download was started.")
        digest = local["digest"].removeprefix("sha256:")
        if digest != o.REFERENCE_DIGEST:
            print("Model version differs from the Step 10 reference. Compare results separately.")
        print(f"Using cached {o.MODEL} | {digest[:12]} | first turn includes model loading")
        records = choose_and_run(batch, lambda payload: o.api(port, "chat", payload, timeout=600),
                                 out / "calls.jsonl", native=native_mode)
        model = o.find_model(o.api(port, "ps")["models"]) or {}
        if model.get("digest") and model["digest"].removeprefix("sha256:") != digest:
            raise RuntimeError("Model digest changed during inference")
        vram = model.get("size_vram")
    validate_decision(batch)
    controls = run_controls(out, batch.done)
    accepted = [r for r in records if r["accepted"]]
    native = sum(r["protocol"] == "native" for r in accepted)
    normal = sum(r["protocol"] == "json" for r in accepted)
    restricted = len(accepted) - normal - native
    print(f"Live model | JSON: {normal} | native: {native} | restricted retries used: {restricted}"
          f" | rejected attempts: {len(records)-3}")
    print("Live clean batch   | STAGED  | 8/8 tool-computed codes verified")
    print("Control: bad code  | BLOCKED | receipts matched, sensor rule failed")
    print("Control: file edit | BLOCKED | both receipts and sensor rule failed")
    print("Fault controls replayed the tool sequence. No extra model inference or repair.")
    print("Model GPU memory:", "unconfirmed" if vram is None else f"{vram / 2**20:.0f} MiB")
    sources = [Path(__file__).resolve(), HERE / "ollama_step10.py", ROOT / "my_first_check.py",
               ROOT / "lab/guard.py", ROOT / "lab/run.py", ROOT / "lab/sensor_csv.py",
               ROOT / "benchmarks/workflows.py", ROOT / "benchmarks/oracle.py",
               ROOT / "src/state_aware_runtime/firewall.py", ROOT / "src/state_aware_runtime/partition_recovery.py"]
    save(out / "summary.json", {
        "study": "Step 11 guided tool use on one synthetic batch",
        "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "model": o.MODEL, "model_digest": digest, "ollama_version": o.VERSION,
        "nvidia_device": gpu, "size_vram_bytes": vram, "action_order": batch.done,
        "model_turns": len(records), "json_accepted": normal, "native_accepted": native,
        "constrained_accepted": restricted,
        "refused_attempts": len(records)-3, "live": batch.decision, "replayed_controls": controls,
        "input_tokens": sum(r["input_tokens"] or 0 for r in records),
        "output_tokens": sum(r["output_tokens"] or 0 for r in records),
        "elapsed_chat_seconds": round(sum(r["seconds"] for r in records), 4),
        "source_sha256": {str(p.relative_to(ROOT)): o.sha256(p) for p in sources},
        "interpretation": "Tool-use integration only. The calculator computes every code. "
                          "The order is specified in the prompt and enforced by the controller."})
    print("Report:", (out / "live/report.csv").relative_to(ROOT))
    print("Evidence: summary.json, calls.jsonl and per-batch decision.json")
    print("VERISENSE_STEP11_OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Only run deterministic checks without Ollama")
    parser.add_argument("--native", action="store_true", help="Experimental native API with a bounded JSON retry")
    args = parser.parse_args()
    try:
        self_test()
        if args.self_test:
            print("VERISENSE_STEP11_SELF_TEST_OK")
        else:
            live(args.native)
    except KeyboardInterrupt:
        sys.exit("Stopped. Rerun to start a new folder.")
    except (ValueError, TypeError, OSError, RuntimeError, KeyError, http.client.HTTPException) as exc:
        sys.exit(f"STEP11_ERROR: {exc}")

