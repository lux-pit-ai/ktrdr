"""
ktrdr-autoresearch harness.

FIXED — do not modify. This file defines the experiment boundaries:
  - Training window (agent trains on this)
  - Validation window (metric is measured here; agent optimizes against this)
  - Test window (NEVER used during the loop; held for final manual review)
  - The single metric: Sharpe ratio on the validation window

The agent modifies strategies/autoresearch.yaml only.

Prerequisites:
  - ktrdr backend + training worker + backtest worker must be running
  - Historical data for EURUSD 1h must be available locally

Usage:
  cd <ktrdr-root>
  uv run python autoresearch/harness.py
"""

import json
import os
import subprocess
import sys
import time

# ---------------------------------------------------------------------------
# API URL resolution
# ---------------------------------------------------------------------------
# The ktrdr CLI reads KTRDR_API_URL from the environment.
# When running inside a Docker container, localhost won't reach the host's
# ktrdr backend — use host.docker.internal instead.

def _resolve_api_url() -> str:
    if "KTRDR_API_URL" in os.environ:
        return os.environ["KTRDR_API_URL"]
    try:
        import urllib.request
        urllib.request.urlopen(
            "http://host.docker.internal:8000/api/v1/health", timeout=2
        )
        return "http://host.docker.internal:8000"
    except Exception:
        return "http://localhost:8000"

KTRDR_API_URL = _resolve_api_url()

# ---------------------------------------------------------------------------
# Fixed experiment parameters — do not change during a run
# ---------------------------------------------------------------------------

STRATEGY_NAME = "autoresearch"

TRAIN_START = "2020-01-01"
TRAIN_END   = "2023-12-31"

VAL_START   = "2024-01-01"
VAL_END     = "2024-12-31"

# TEST_START = "2025-01-01"  # LOCKED — never used in the autoresearch loop

MAX_TRAIN_SECONDS    = 1800   # 30 min hard cap
MAX_BACKTEST_SECONDS = 300    # 5 min hard cap

VALIDATION_SPLIT = "0.2"
COMMISSION       = "0.001"   # 0.1%
SLIPPAGE         = "0.0005"  # 0.05%

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def run_ktrdr(args: list, timeout: int, label: str) -> dict:
    cmd = ["uv", "run", "ktrdr", "--json"] + args
    env = os.environ.copy()
    env["KTRDR_API_URL"] = KTRDR_API_URL
    env.setdefault("UV_CACHE_DIR", "/tmp/uv-cache-autoresearch")

    print(f"[harness] {label}: {' '.join(cmd)}", flush=True)
    t0 = time.time()

    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{label} timed out after {timeout}s")

    elapsed = time.time() - t0
    print(f"[harness] {label} done in {elapsed:.1f}s (exit={result.returncode})", flush=True)

    if result.returncode != 0:
        raise RuntimeError(
            f"{label} failed (exit {result.returncode}):\n"
            f"STDOUT: {result.stdout[-2000:]}\n"
            f"STDERR: {result.stderr[-2000:]}"
        )

    stdout = result.stdout.strip()
    if not stdout:
        raise RuntimeError(f"{label} produced no output.\nSTDERR: {result.stderr[-1000:]}")

    # The ktrdr CLI emits INFO log lines on stdout alongside the final JSON.
    # The JSON block (indented, multi-line) starts at the last bare '{' line.
    # Find the last occurrence of a bare '{' and parse from there.
    lines = stdout.splitlines()
    json_start = None
    for i, line in enumerate(lines):
        if line.strip() == "{":
            json_start = i
    if json_start is not None:
        candidate = "\n".join(lines[json_start:])
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    raise RuntimeError(f"{label} no JSON found in output.\nRaw: {stdout[:3000]}")


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------

def run_experiment() -> float:
    # Train
    train_result = run_ktrdr(
        ["train", STRATEGY_NAME,
         "--start", TRAIN_START, "--end", TRAIN_END,
         "--validation-split", VALIDATION_SPLIT, "--follow"],
        timeout=MAX_TRAIN_SECONDS,
        label="train",
    )
    model_path = train_result.get("results", {}).get("model_path")
    if not model_path:
        raise RuntimeError(
            f"No model_path in training results.\nGot: {json.dumps(train_result.get('results', {}), indent=2)}"
        )
    print(f"[harness] Model: {model_path}", flush=True)

    # Backtest on validation window
    backtest_result = run_ktrdr(
        ["backtest", STRATEGY_NAME,
         "--start", VAL_START, "--end", VAL_END,
         "--model-path", model_path,
         "--commission", COMMISSION, "--slippage", SLIPPAGE, "--follow"],
        timeout=MAX_BACKTEST_SECONDS,
        label="backtest(val)",
    )
    sharpe = backtest_result.get("results", {}).get("sharpe_ratio")
    if sharpe is None:
        raise RuntimeError(
            f"No sharpe_ratio in backtest results.\nGot: {json.dumps(backtest_result.get('results', {}), indent=2)}"
        )
    return float(sharpe)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print(f"[harness] API:      {KTRDR_API_URL}", flush=True)
    print(f"[harness] Strategy: {STRATEGY_NAME}", flush=True)
    print(f"[harness] Train:    {TRAIN_START} → {TRAIN_END}", flush=True)
    print(f"[harness] Val:      {VAL_START} → {VAL_END}", flush=True)
    print(flush=True)

    try:
        sharpe = run_experiment()
        print()
        print("---")
        print(f"val_sharpe: {sharpe:.6f}")
        sys.exit(0)
    except RuntimeError as e:
        print(f"\n[harness] CRASH — {e}", file=sys.stderr)
        sys.exit(1)
