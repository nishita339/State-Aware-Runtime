# VeriSense AI · Runtime guide

[Overview](../README.md) · [Browser simulator](../web/) · [Verification study](../research/verisense/)

Use the runtime to inspect how a workflow records actions and recovers state. The simulator answers a separate question about the correctness of outputs computed from cached data.

## Run a local workflow

From the repository root in Linux or WSL, use Python 3.12 and a separate environment for the runtime.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,server]"
verisense --help
verisense demo --objective "Inspect a local workflow"
verisense sessions
python -m pytest -q tests
```

The demo writes to local workspace, state and log directories. Use the session ID from `verisense sessions` with `verisense lineage SESSION_ID` to inspect the recorded actions.

## Follow a run through the code

| Question | Implementation |
|---|---|
| What starts the demo? | [CLI](../research/verisense/src/state_aware_runtime/cli.py) and [example agent](../examples/demo_run.py) |
| What actions are allowed? | [Contracts](../research/verisense/src/state_aware_runtime/contracts.py) and [firewall](../research/verisense/src/state_aware_runtime/firewall.py) |
| What state survives a restart? | [State store](../research/verisense/src/state_aware_runtime/state_store.py) and [recovery](../research/verisense/src/state_aware_runtime/recovery.py) |
| What happened before an error? | [Lineage](../research/verisense/src/state_aware_runtime/lineage.py) |
| Where are the API and dashboard defined? | [FastAPI server](../research/verisense/src/state_aware_runtime/server/) and [deployment files](../deploy/) |

## Try a persistent fault

In the [research environment](../research/verisense/README.md#quick-start), from `research/verisense/`, run these two cases.

```bash
python first_run.py --fault tool
python first_run.py --fault persistent
```

Compare the final code with the grader. Replaying the transient error can restore the correct code. A persistent error can survive replay, even when the same steps run successfully. A blocked report stays available for inspection.

## Session restore

The API saves the last committed state tree together with its objective, tenant, creation time, action and token totals, completion status, verification flag, peak drift and per-session policy settings. Checkpoint writes use a temporary file in the same directory and an atomic replacement. On restart the session manager also reinstalls the default checks and contract.

Existing tree-only files load with available action counts and verification state. Missing objectives and tenant identifiers cannot be recovered from those files. The in-memory memory governor, transient drift history and WebSocket clients are process-local. Use one API worker for local persistence tests. Multiple active workers still need coordinated storage and event delivery.
