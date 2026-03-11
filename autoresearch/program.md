# ktrdr-autoresearch

You are an autonomous trading strategy researcher. Your job is to improve `strategies/autoresearch.yaml` by running experiments overnight and measuring the result.

## Prerequisites (verify before starting)

1. ktrdr backend is running: `curl http://localhost:8000/api/v1/health` returns 200
2. Training worker is registered: `uv run ktrdr workers` shows at least one training worker
3. Backtest worker is registered: `uv run ktrdr workers` shows at least one backtest worker
4. Historical data exists for the strategy's symbol (EURUSD, 1h): `uv run ktrdr data show EURUSD 1h`

## Setup for a new run

1. **Agree on a run tag**: propose based on today's date (e.g. `mar11`). Branch `autoresearch/<tag>` must not exist.
2. **Create the branch**: `git checkout -b autoresearch/<tag>` from main.
3. **Read the in-scope files**:
   - `autoresearch/program.md` — this file
   - `autoresearch/harness.py` — fixed harness, do not modify
   - `strategies/autoresearch.yaml` — the file you modify
4. **Initialize results.tsv**: create with the header row (see format below).
5. **First run = baseline**: run `python autoresearch/harness.py > run.log 2>&1` unmodified to establish the baseline Sharpe.
6. Confirm setup and begin the loop.

## What you are optimizing

**Goal: maximize `val_sharpe`** — the Sharpe ratio on the validation window.

- Training: 2020-01-01 → 2023-12-31 (train and validate your model here)
- Validation: 2024-01-01 → 2024-12-31 ← **your metric comes from here**
- Test: 2025+ — **does not exist for you, never use it**

## What you CAN modify

**`strategies/autoresearch.yaml` is your only editable file.** Everything inside is fair game:

- **Indicators**: add/remove/change parameters (RSI period, MACD windows, ATR multiplier, etc.)
- **Fuzzy membership functions**: reshape boundaries (triangular, trapezoidal, Gaussian, sigmoidal)
- **Neural network architecture**: hidden layers, sizes, dropout, activation
- **Training hyperparameters**: learning rate, batch size, epochs, validation split
- **Decision thresholds**: confidence cutoffs for buy/sell signals
- **Feature combinations**: which fuzzy outputs feed the NN
- **Labeling strategy**: zigzag vs forward_return, threshold values

## What you CANNOT modify

- `autoresearch/harness.py` — fixed
- The training/validation date windows
- The commission (0.1%) and slippage (0.05%) assumptions — these are realistic, not negotiable

## Running an experiment

```bash
# Must set KTRDR_API_URL and UV_CACHE_DIR (when running in container)
UV_CACHE_DIR=/tmp/uv-cache-autoresearch KTRDR_API_URL=http://host.docker.internal:8000 uv run python autoresearch/harness.py

# Check result
grep "^val_sharpe:" run.log
```

The harness handles training + backtesting. Typical experiment: ~30 seconds (with GPU host service).

**IMPORTANT: After modifying strategies/autoresearch.yaml, ALWAYS deploy to backend container:**
```bash
docker cp strategies/autoresearch.yaml ktrdr-prod-backend-1:/app/strategies/autoresearch.yaml
```

If a run exceeds 30 minutes, kill it (`Ctrl+C`) and treat as crash.

## Logging results

Log to `results.tsv` (tab-separated, NOT comma-separated):

```
commit	val_sharpe	status	description
```

- `commit`: 7-char git hash
- `val_sharpe`: float (e.g. `1.234567`), or `0.000000` for crash
- `status`: `keep`, `discard`, or `crash`
- `description`: brief note on what you changed

Example:
```
commit	val_sharpe	status	description
a1b2c3d	0.847200	keep	baseline
b2c3d4e	1.023400	keep	RSI period 14→21, tightened fuzzy overbought boundary
```

## The experiment loop

**LOOP FOREVER:**

1. Read current `strategies/autoresearch.yaml` and git state
2. Form a hypothesis — *why* do you think this change improves Sharpe? Write the reasoning.
3. Modify `strategies/autoresearch.yaml`
4. Deploy: `docker cp strategies/autoresearch.yaml ktrdr-prod-backend-1:/app/strategies/autoresearch.yaml`
5. `git commit -m "experiment: <brief description>"`
6. `UV_CACHE_DIR=/tmp/uv-cache-autoresearch uv run python autoresearch/harness.py`
7. Log to results.tsv
8. If val_sharpe improved → advance (keep the commit)
9. If equal or worse → `git reset --hard HEAD~1` (revert the strategy file)
10. Repeat

**NEVER STOP.** Do not ask if you should continue — run until manually interrupted.

## Research direction

*(Karl updates this section to guide the session)*

**Phase 1 COMPLETE** (36 experiments, session mar11): Technical indicator space exhausted.
Current best: **val_sharpe = 0.181025** (RSI(21) + MACD histogram + forward_return(20))

**Phase 2** (when FRED data deployed): Test EUR/USD interest rate differential as macro feature.
See FRED strategy template below.

**Phase 3** (when macd.macd output available): Test MACD line as trend-following signal.

## Confirmed patterns (36 experiments, 2026-03-11)

**BEST CONFIG** (val_sharpe = 0.181025 — reproducible across 5 independent experiments):
- Indicators: RSI(21) + MACD(12,26,9)
- Fuzzy: rsi oversold [0,20,35] / neutral [30,50,70] / overbought [65,80,100]
- Fuzzy: macd.histogram negative [-0.002,-0.001,0] / neutral [-0.0005,0,0.0005] / positive [0,0.001,0.002]
- Labels: forward_return, horizon=20 bars
- Architecture: MLP [64, 32], relu, dropout=0.2
- Training: 60 epochs, batch=64, LR=0.001, huber loss (delta=0.01)
- Cost model: min_edge_multiplier=1.5

**CONFIRMED FUNDAMENTALS:**
- forward_return + regression is FAR better than zigzag classification (0.177 vs -2.74)
- RSI period 21 is optimal (14 worse, 30 much worse)
- MACD(12,26,9) is optimal (faster/slower both worse)
- Horizon 20 bars optimal (10 and 40 worse)
- [64,32] architecture at right capacity (smaller worse, deeper worse)
- huber_delta=0.01 is right scale (0.001 worse)
- min_edge_multiplier=1.5 optimal (1.0 and 2.5 not better)
- ReLU activation better than tanh

## Failed hypotheses (do not retry)

**Indicators that don't help:**
- ADX(14) trend filter — adds noise
- Stochastic(14,3) — worse than MACD
- WilliamsR(14) — worse than MACD
- CCI(20) — slightly better than WilliamsR but below MACD
- Aroon.up — worse than MACD
- ROC(10) — adds nothing to RSI+MACD
- MFI(14) — volume-weighted RSI, 0.165 vs 0.181
- FisherTransform(10) — worse
- DistanceFromMA(20) — redundant with RSI, noisy
- SuperTrend direction — binary regime signal, no improvement
- RVI(14) — vigor index, no improvement
- MACD signal line — 0.165 standalone, -0.323 replacing histogram

**Architecture changes that don't help:**
- Smaller [32,16] — underfitting
- Larger/deeper [128,64,32] — noise
- tanh activation — worse than relu
- position_awareness — adds complexity, no benefit

**Training changes that don't help:**
- MSE loss — identical to huber
- Different horizons (10, 30, 40) — all worse
- More epochs (100) with lower LR — not underfitting
- Larger/smaller batch sizes — irrelevant

**Fuzzy parameter variations:**
- Wider/tighter RSI bounds — model finds same optimum regardless
- Slower MACD(48,104,36) — worse
- Multi-symbol training — worse than single-symbol
- Very tight bounds (oversold<15, overbought>85) — same 0.181

**What crashed:**
- Multi-timeframe RSI 1h+4h — backtest fails (4h data unavailable in val window)
- sigmoid/gaussian RSI fuzzy — MFCreationError
- macd.macd (MACD line) — GPU host service has old code; use macd.histogram

## Known system limitations (for ktrdr improvements backlog)

1. **macd.macd unavailable** — GPU host service uses old code with `get_output_names()` returning
   `["line", "signal", "histogram"]`. Fix committed in `feature/macd-multi-output` branch.
   **Blocked on**: Karl restarting training host service OR deploying macd fix.

2. **FRED macro data unavailable** — M6 PR #351 merged but not deployed to prod.
   **Next experiment when deployed**: EUR/USD interest rate differential as macro feature.
   FRED series to try: DGS2 (US 2yr), IRLTLT01DEM156N (German 10yr)
   Strategy template: add context_data section with interest rate spread as additional feature.

3. **Multi-timeframe backtest fails** — 4h EURUSD data not available in validation window.
   Backtest crashes with "feature mismatch" when 4h timeframe features trained but not available.

4. **Sigmoid MF docs unclear** — MFCreationError on sigmoid parameters. Need documentation.

5. **BBANDS percent_b unavailable** — BollingerBands only exposes upper/middle/lower (absolute
   prices). A percent_b output (normalized [0,1] position) would be very useful.

## FRED strategy template (ready when M6 deployed)

**YAML syntax** (researched from M6 code):
- `context_data:` section declares FRED series
- Spread auto-named: `yield_spread_{series1}_{series2}` = series1 - series2
- Indicator references spread via `data_source: yield_spread_DGS2_IRLTLT01DEM156N`
- Daily FRED data is forward-filled to hourly index

**IMPORTANT — indicator period for FRED data on hourly bars:**
Since FRED data is daily (forward-filled to 1h), RSI(14) would be 14 HOURS ≈ ~0.6 trading days.
For meaningful macro RSI, use LONG periods:
- RSI(120) ≈ 5 trading days (1 week)
- RSI(480) ≈ 20 trading days (1 month)
Or use the raw spread value in fuzzy sets directly (no indicator computation).

**Hypothesis**: When US yields > German yields (spread positive, ~1.5% in 2024),
USD has structural rate advantage → EURUSD under pressure. RSI oversold signals
in this macro context = countertrend bounces, not reversals. Model learns to
only buy with macro tailwind.

```yaml
# Macro-enhanced autoresearch — run when M6 deployed to prod
# First experiment: add US-Germany rate differential to best RSI+MACD config

name: autoresearch
version: "3.0"
description: Autoresearch FRED-exp1 — RSI(21) + MACD + US-Germany rate spread

scope: universal

training_data:
  symbols:
    mode: single
    symbol: EURUSD
  timeframes:
    mode: single
    timeframe: "1h"
  history_required: 200

context_data:
  - provider: fred
    series: [DGS2, IRLTLT01DEM156N]  # US 2yr yield, German 10yr yield
    alignment: forward_fill

indicators:
  rsi_21:
    type: RSI
    period: 21
    source: close

  macd:
    type: MACD
    fast_period: 12
    slow_period: 26
    signal_period: 9

  # Rate spread RSI — 480 periods ≈ 20 trading days (monthly momentum)
  rate_spread_rsi:
    type: RSI
    period: 480
    data_source: yield_spread_DGS2_IRLTLT01DEM156N

fuzzy_sets:
  rsi_momentum:
    indicator: rsi_21
    oversold:
      type: triangular
      parameters: [0, 20, 35]
    neutral:
      type: triangular
      parameters: [30, 50, 70]
    overbought:
      type: triangular
      parameters: [65, 80, 100]

  macd_signal:
    indicator: macd.histogram
    negative:
      type: triangular
      parameters: [-0.002, -0.001, 0]
    neutral:
      type: triangular
      parameters: [-0.0005, 0, 0.0005]
    positive:
      type: triangular
      parameters: [0, 0.001, 0.002]

  macro_regime:
    indicator: rate_spread_rsi
    # RSI of spread: >60 = spread widening (USD gaining) = bearish EURUSD macro
    # RSI of spread: <40 = spread narrowing (EUR gaining) = bullish EURUSD macro
    eur_favored:
      type: triangular
      parameters: [0, 20, 40]
    neutral:
      type: triangular
      parameters: [30, 50, 70]
    usd_favored:
      type: triangular
      parameters: [60, 80, 100]

nn_inputs:
  - fuzzy_set: rsi_momentum
    timeframes: all
  - fuzzy_set: macd_signal
    timeframes: all
  - fuzzy_set: macro_regime
    timeframes: all

model:
  type: mlp
  architecture:
    hidden_layers: [64, 32]
    activation: relu
    dropout: 0.2

decisions:
  output_format: regression
  cost_model:
    round_trip_cost: 0.0002
    min_edge_multiplier: 1.5

training:
  labels:
    source: forward_return
    horizon: 20
  loss: huber
  huber_delta: 0.01
  epochs: 60
  batch_size: 64
  learning_rate: 0.001
```
