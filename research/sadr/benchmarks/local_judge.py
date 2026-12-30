"""Optional paired comparison with a LOCAL Ollama completion judge. Separate from the pilot."""
from __future__ import annotations
import argparse
import hashlib
import http.client
import json
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from benchmarks.run_experiment import quiet
from benchmarks.workflows import Case, DOMAINS, FAULTS, POLICIES, trial

RULES = {
    "sensor": "Given [temperature,humidity], add 1 if temperature > 35 and 2 if humidity >= 80, starting from 0.",
    "orders": "Given [units,unit_price], multiply them. For 5 or more units, multiply the product by 0.9 and round down to an integer.",
    "stock": "Given [on_hand,requested], use max(0, requested - on_hand)."
}
SCHEMA = {"type": "object", "properties": {"valid": {"type": "boolean"}},
          "required": ["valid"], "additionalProperties": False}


def local(path, request=None):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=300)
    try:
        payload = None if request is None else json.dumps(request).encode()
        conn.request("GET" if payload is None else "POST", path, payload,
                     {"Content-Type": "application/json"})
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError(f"Local model returned HTTP {reply.status}")
        return json.loads(reply.read())
    finally:
        conn.close()


def prompt(case, directory):
    outputs = {p.name: p.read_text(encoding="utf8") for p in sorted(directory.iterdir())}
    return ("Judge whether the four files implement the task exactly. "
            "Input positions start at 0. For every input i, emit [i, value] on one JSON line "
            "in part-(i modulo 4).jsonl, in increasing order. All four files must exist. "
            "No missing, extra, reordered or wrong records. Ignore JSON whitespace. "
            + RULES[case.domain] + " Return one JSON object with a boolean field valid.\n"
            + json.dumps({"input": case.inputs(), "files": outputs}, sort_keys=True))


def decide(model, text, seed, call=local):
    request = {"model": model, "format": SCHEMA, "stream": False,
               "options": {"temperature": 0, "seed": seed, "num_ctx": 8192},
               "messages": [{"role": "user", "content": text}]}
    data = call("/api/chat", request)
    content = data["message"]["content"]
    try:
        result = json.loads(content)
        if (type(result) is not dict or set(result) != {"valid"} or
                type(result["valid"]) is not bool or data.get("done") is not True or
                data.get("done_reason") == "length"):
            result = {}
    except (ValueError, TypeError):
        result = {}
    return {"judge": result.get("valid"), "raw": content, "request": request,
            "prompt_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count"),
            "response_model": data.get("model")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="exact installed local tag, including :version")
    parser.add_argument("--policy", choices=list(POLICIES), default="select_verify")
    parser.add_argument("--domain", choices=DOMAINS, default="sensor")
    parser.add_argument("--steps", type=int, choices=(10, 50, 100), default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    quiet()
    models = local("/api/tags")["models"]
    model = next((m for m in models if m["name"] == args.model), None)
    if (not model or not model.get("digest") or model.get("remote_host")
            or "cloud" in args.model.lower() or model.get("remote_model")):
        parser.error("Use an installed local tag with a digest. Cloud models are excluded.")
    order = list(FAULTS)
    random.Random(args.seed).shuffle(order)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as f:
        for fault in order:
            c = Case(args.domain, args.steps, args.seed, fault)
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                row = trial(c, args.policy, root)
                question = prompt(c, root / "out")
            # Only inputs, rules and output files are sent. No labels, verdict or fault type.
            answer = decide(args.model, question, args.seed)
            if answer["judge"] is None:
                print("Invalid model output logged as missing.")
            answer.update(row, model_digest=model["digest"],
                          prompt_sha256=hashlib.sha256(question.encode()).hexdigest())
            f.write(json.dumps(answer, sort_keys=True) + "\n")
            f.flush()
    print("10 decisions logged. Check missing decisions and context limits before analysis.")


if __name__ == "__main__":
    main()
