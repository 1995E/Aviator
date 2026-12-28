# Multiplier Interval Predictor

## What it does

A small Streamlit app that predicts the probability that the next crash-game
multiplier lands in a given interval. Intervals are 1.0-1.5, 1.5-2.0, 2.0-2.5,
3.0-4.0, 5.0-10.0, 10.0-20.0, 20.0-50.0 and 50.0+ by default. It reads a live
Excel workbook whose rows are appended as rounds happen, refits four models on
the history it finds, compares them, and shows the chosen model's probabilities.

Files:

- `app.py` — the Streamlit interface, live file loading, interval handling.
- `multiplier_data.py` — reading and cleaning the workbook, parsing rows.
- `multiplier_models.py` — the four models and the walk-forward comparison.

## How to run

1. `pip install -r requirements.txt`
2. Put the workbook next to `app.py` as `multipliers.xlsx`, or type its path in
   the sidebar.
3. `streamlit run app.py`

## Expected columns

The sheet needs `Data_Hora` (timestamp of the round) and `Multiplicador`,
written like `2.84x`. An extra `Historico_Recente` column is ignored.

## How the live feed is handled

The file is re-read only when its modification timestamp or size changes, so
the app does not parse the workbook on every rerun. If another program holds
the file open, reads are retried. Duplicate rows are dropped before modelling.
The page re-renders every few seconds, so new rounds appear on their own.

## The four models

- **Power law** — fits `P(X >= k) = c / k` to the observed multipliers.
- **Empirical histogram** — the smoothed frequency of each interval in history.
- **First-order Markov** — transition probabilities between intervals.
- **Random forest** — trained on lag features of the previous multipliers.

The app compares them strictly walk-forward: each model is scored on rounds it
had not seen yet, using log loss. Auto mode picks the lowest score. You can
also force a model from the sidebar.

## Changing the intervals

Edit the edges text field in the sidebar, e.g. `1,1.5,2,2.5,3,4,5,10,20,50,inf`.
Intervals are right-open, so a multiplier of exactly 1.5 belongs to 1.5-2.0.

## What this data says

Measured on the 196-round sample:

- The fitted tail constant is c = 0.9575, which is a 4.2 percent house edge.
- Uniformity test p = 0.85. No autocorrelation exceeds the band. Runs test
  p = 0.32. Transition-table permutation test p = 0.53.
- Walk-forward log loss over the last 60 rounds: 1.964 for the empirical
  histogram, 1.974 for the random forest, 1.983 for the power law, 2.100 for
  the Markov chain.

Because the sequence carries no measurable memory, these numbers describe the
base distribution of the game rather than a forecast of the next round, and the
app says so on screen. The honest conclusion is that the only thing to predict
here is the shape of the distribution, and it is already close to c/k.
