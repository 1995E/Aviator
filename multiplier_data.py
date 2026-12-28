"""Utilities for turning a live Excel crash-game feed into binned probability data.

Intervals are right-open [low, high) plus one special row for the instant crash:
a multiplier of exactly 1.00 is its own outcome in most crash games, so it is
reported separately instead of being hidden inside the first range.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd

# 1.0 | 1.0-1.5 | 1.5-2.5 | 2.5-3.5 | 3.5-4.5 | 4.5-5.5 | 5.5-10 | 10-15 | 15-20 | 20+
DEFAULT_EDGES = (1.0, 1.5, 2.5, 3.5, 4.5, 5.5, 10.0, 15.0, 20.0, float('inf'))

# values this close to 1.0 count as the instant crash (they display as 1.00x)
INSTANT_EPS = 0.005

_MULT_ALIASES = ('multiplicador', 'multiplier', 'odd', 'odds', 'mult', 'value', 'result')
_TIME_ALIASES = ('data_hora', 'datetime', 'timestamp', 'data', 'time', 'date', 'hora', 'criado_em')
_INF_TOKENS = ('inf', '+', 'max', 'infinity', '+inf', 'infinito')


def uses_instant(edges) -> bool:
    """True when the first edge is 1.0, i.e. an instant-crash bin makes sense."""
    values = [float(e) for e in edges]
    return len(values) >= 2 and values[0] <= 1.0 + 1e-9


def n_bins(edges, instant: bool = True) -> int:
    return len(edges) - 1 + (1 if (instant and uses_instant(edges)) else 0)



def _key(name) -> str:
    return re.sub(r'[\s_\-]+', '', str(name)).strip().lower()


def _find_column(columns, aliases):
    lookup: dict[str, object] = {}
    for column in columns:
        lookup.setdefault(_key(column), column)
    for alias in aliases:
        if _key(alias) in lookup:
            return lookup[_key(alias)]
    return None


def _fmt_edge(value: float) -> str:
    value = float(value)
    return 'inf' if math.isinf(value) else f'{value:g}'


def parse_edges(text: str) -> list[float]:
    if text is None:
        raise ValueError('edges text cannot be None')
    tokens = [t.strip() for t in re.split(r'[,;]', str(text)) if t.strip()]
    edges: list[float] = []
    for token in tokens:
        if token.lower() in _INF_TOKENS:
            edges.append(float('inf'))
            continue
        try:
            edges.append(float(token))
        except ValueError as exc:
            raise ValueError(f'invalid edge value: {token!r}') from exc
    if len(edges) < 1:
        raise ValueError('at least one edge is required')
    # the top interval is always open: a trailing finite number becomes its
    # floor ('..., 20' -> '... , 20, inf', i.e. the last row is '>20')
    if not math.isinf(edges[-1]):
        edges.append(float('inf'))
    if len(edges) < 2:
        raise ValueError('at least two edges are required')
    for low, high in zip(edges, edges[1:]):
        if not low < high:
            raise ValueError(f'edges must be strictly increasing: {edges[: -1]}')
    return edges


def edges_to_text(edges) -> str:
    return ', '.join(_fmt_edge(edge) for edge in edges)


def _edge_text(value: float) -> str:
    """1.0, 1.5, 10, 20 — short but keeps the .0 on the low edges."""
    if math.isinf(value):
        return '\u221e'
    return f'{value:.0f}' if value >= 2 and float(value).is_integer() else f'{value:.2f}'.rstrip('0').rstrip('.')


def bin_labels(edges, instant: bool = True) -> list[str]:
    """Labels for every row, with '=1.00' first when the instant bin is on."""
    values = [float(edge) for edge in edges]
    labels = [
        ('>' + _edge_text(low) if math.isinf(high) else f'{_edge_text(low)}\u2013{_edge_text(high)}')
        for low, high in zip(values, values[1:])
    ]
    if instant and uses_instant(values):
        labels[0] = f'1.01\u2013{_edge_text(values[1])}'
        labels.insert(0, '=1.00')
    return labels


def assign_bins(values, edges, instant: bool = True) -> np.ndarray:
    """Bin index per value; index 0 is the instant crash when `instant` is on."""
    bounds = np.asarray([float(edge) for edge in edges], dtype=float)
    data = np.asarray(values, dtype=float)
    positions = np.searchsorted(bounds, np.nan_to_num(data, nan=-np.inf), side='right') - 1
    positions = np.clip(positions, 0, max(len(bounds) - 2, 0)).astype(int)
    if not instant or not uses_instant(bounds):
        return positions
    shifted = positions + 1
    instant_rows = (positions == 0) & (np.nan_to_num(data, nan=np.inf) < 1.0 + INSTANT_EPS)
    shifted[instant_rows] = 0
    return shifted


def _parse_one(value) -> float:
    if isinstance(value, (float, np.floating)) and math.isnan(value):
        return float('nan')
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        return float(value)
    if value is None:
        return float('nan')
    text = str(value).strip()
    if not text:
        return float('nan')
    text = text.lower().rstrip('x\u00d7').strip()
    if ',' in text:
        if ',' in text and '.' in text or text.count(',') > 1:
            text = text.replace(',', '')
        else:
            text = text.replace(',', '.')
    try:
        return float(text)
    except ValueError:
        return float('nan')


def parse_multiplier(series) -> pd.Series:
    values = pd.Series(series)
    if pd.api.types.is_numeric_dtype(values):
        return values.astype(float)
    parsed = [_parse_one(value) for value in values.to_numpy(dtype=object)]
    return pd.Series(parsed, index=values.index, dtype=float)


@dataclass
class Dataset:
    frame: pd.DataFrame
    source: str = ''
    mtime: float | None = None
    dropped_invalid: int = 0
    dropped_duplicate: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        return int(len(self.frame))

    @property
    def multipliers(self) -> np.ndarray:
        return self.frame['multiplier'].to_numpy(dtype=float)

    @property
    def times(self) -> pd.Series:
        return pd.to_datetime(self.frame['time'], errors='coerce')

    @property
    def last_time(self) -> datetime | None:
        valid = self.times.dropna()
        return valid.iloc[-1].to_pydatetime() if len(valid) else None

    @property
    def updated_at(self) -> datetime | None:
        return None if self.mtime is None else datetime.fromtimestamp(float(self.mtime))


def normalize(frame, source: str = '', mtime: float | None = None) -> Dataset:
    if not isinstance(frame, pd.DataFrame):
        raise ValueError('frame must be a pandas DataFrame')
    df = frame.copy()
    df.columns = [c.strip() if isinstance(c, str) else c for c in df.columns]
    df = df.replace(r'^\s*$', np.nan, regex=True)
    raw_rows = len(df)
    df = df.dropna(how='all').dropna(axis=1, how='all')
    warnings: list[str] = []

    mult_col = _find_column(df.columns, _MULT_ALIASES)
    if mult_col is None:
        raise ValueError(f'no multiplier column found; columns: {list(df.columns)}')
    time_col = _find_column(df.columns, _TIME_ALIASES)

    mult = parse_multiplier(df[mult_col])
    keep = mult.notna().to_numpy()
    dropped_invalid = int((~keep).sum()) + (raw_rows - len(df))
    mult = mult.to_numpy(dtype=float)[keep]
    times = pd.Series(pd.NaT, index=range(len(mult)), dtype='datetime64[ns]')
    if time_col is None:
        warnings.append('timestamp column missing; input order kept')
    else:
        times = pd.to_datetime(df[time_col].to_numpy()[keep], errors='coerce')
        times = pd.Series(times.to_numpy(), index=range(len(mult)))

    clamped = int((mult < 1.0).sum())
    if clamped:
        mult = np.clip(mult, 1.0, None)
        warnings.append(f'{clamped} multiplier value(s) below 1.0 clamped to 1.0')

    work = pd.DataFrame({'time': times.to_numpy(), 'multiplier': mult.astype(float)})
    dropped_duplicate = 0
    if time_col is not None and work['time'].notna().any():
        work = work.sort_values('time', kind='mergesort').reset_index(drop=True)
        before = len(work)
        work = work.drop_duplicates(subset=['time', 'multiplier'], keep='last').reset_index(drop=True)
        dropped_duplicate = before - len(work)

    return Dataset(frame=work, source=source, mtime=mtime, dropped_invalid=dropped_invalid,
                   dropped_duplicate=dropped_duplicate, warnings=warnings)


def read_excel(path, retries: int = 6, delay: float = 0.35) -> pd.DataFrame:
    target = Path(path)
    last_error: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            if target.suffix.lower() == '.csv':
                return pd.read_csv(target)
            return pd.read_excel(target, engine='openpyxl')
        except Exception as exc:  # file may be mid-save by another program
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(delay)
    raise last_error


def load_dataset(path: str | Path) -> Dataset:
    target = Path(path)
    frame = read_excel(target)
    mtime = target.stat().st_mtime if target.exists() else None
    return normalize(frame, source=target.name, mtime=mtime)


def load_bytes(raw: bytes, name: str) -> Dataset:
    buffer = BytesIO(raw)
    if str(name).lower().endswith('.csv'):
        frame = pd.read_csv(buffer)
    else:
        frame = pd.read_excel(buffer, engine='openpyxl')
    return normalize(frame, source=str(name), mtime=None)



