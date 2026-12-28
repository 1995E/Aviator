# Crash multiplier intervals — live Streamlit app

Shows the probability that the **next** crash-game multiplier lands in each interval,
reading an Excel workbook that keeps growing while the app runs.

Rows shown, in order:

| row | meaning |
|-----|---------|
| `=1.00` | instant crash, multiplier below 1.005 |
| `1.01–1.5` | between the instant crash and 1.5 |
| `1.5–2.5` | |
| `2.5–3.5` | |
| `3.5–4.5` | |
| `4.5–5.5` | |
| `5.5–10` | |
| `10–15` | |
| `15–20` | |
| `>20` | open-ended top |

## Why there is a `1.01–1.5` row

The list of intervals you gave starts at `1.5–2.5`, but about a third of all rounds
land between 1.01 and 1.49 (65 of 196 in this file). Dropping them would leave a hole in
the distribution and make every other row wrong, so they are kept as their own row.
`=1.00` is separate because an instant crash is an outcome, not a range.

If you would rather fold that row into the `=1.00` row, say so and I will change the
default — it is a one-line edit in `multiplier_data.py`.

## Run

```
pip install -r requirements.txt
streamlit run app.py
```

Put the workbook next to `app.py` as `multipliers.xlsx`, or type its full path in the
sidebar (`C:\Users\you\Documents\multipliers.xlsx`). Accepted columns: a timestamp
(`Data_Hora`, `timestamp`, `time`, …) and a multiplier (`Multiplicador`, `multiplier`,
`odd`, …) written as `2.84x`, `2,84x` or `2.84`. Extra columns such as `Historico_Recente`
are ignored.

## How the live file is handled

* The app stats the workbook on every refresh and keeps a signature of
  `(mtime_ns, size)`. The file is re-read **only** when that signature changes, so a
  3-second refresh costs milliseconds when nothing moved.
* On a change it reloads the rows, refits every model, and the `Next round` table shows
  a `Δ vs last update (pp)` column — how far each probability moved in percentage points.
  The header carries the time of the last refit and how many rows arrived.
* Reads retry while another program holds the file (Excel saving, a writer script).
* Rows are sorted by timestamp and repeated `(time, multiplier)` pairs are dropped, so a
  writer that rewrites its last line does not double-count.
* Each forecast is written to `prediction_ledger.json` next to the app. When the next row
  lands it is scored against what actually happened, which is the **Live track record**
  tab: log loss, Brier, top-1 and top-2 hit rates.
* Two practical notes. Excel must **save** for changes to be visible — a cell being typed
  is not in the file yet. And if Excel has the workbook open, its lock can block another
  program from appending; keep the writer and the viewer on the same saved file, or close
  Excel while a script appends.
* This all works because the app runs on the same computer as the file. Hosted elsewhere
  it cannot see your local disk — use the snapshot upload in the sidebar there.

## Models

* **Power law (memoryless)** — one parameter, `P(X ≥ k) = c/k`, fitted by least squares on
  the empirical survival curve; the instant share is split off with the observed rate.
* **Empirical frequencies** — Laplace-smoothed histogram of the past rows.
* **Markov** — first-order transition matrix over intervals, rows smoothed to the marginal.
* **Random forest** — small forest on lag features (last 5 multipliers, window stats,
  previous two intervals).
* `auto` picks the model with the lowest **walk-forward** log loss: refit on rounds
  `0…i-1`, score round `i`, for every round in the window. Nothing is trained on the future.

## Files

| file | what it does |
|------|--------------|
| `app.py` | Streamlit UI, live file watching, prediction ledger |
| `multiplier_data.py` | reading/cleaning the workbook, interval edges and labels |
| `multiplier_models.py` | the four models, walk-forward backtest, signal tests |
| `requirements.txt` | dependencies |

## What this data says

On the 196-round sample:

* survival fits `c = 0.939`, i.e. about a 6 % edge in the payout curve;
* uniformity test p = 0.44, runs test p = 0.32, interval-to-interval permutation p = 0.24,
  no autocorrelation outside the band;
* walk-forward log loss over the last 60 rounds: random forest 1.846, Markov 1.866,
  power law 1.870, empirical 1.879.

Every gap there is inside sampling noise (roughly 0.03 at this size), and no signal test
flagged structure. So the app treats the numbers as the base distribution of the game,
not as a forecast of the next round, and says so in the banner on top. That is the honest
reading: a memoryless game's next multiplier cannot be predicted from its past, and the
only stable thing to estimate is the shape of the distribution, which is already close to
`c/k`. Watch the **Live track record** tab as the file grows — if a model ever beats the
baseline out-of-sample by more than noise, that tab is where it would show up.


