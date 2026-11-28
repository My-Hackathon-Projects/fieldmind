"""The model input: an entry together with the entries written just before it in the same report.

A problem flag covers a whole stretch of non-productive time and an activity code depends on the
operation in progress, so a single line is often not enough to label it.
"""

import pandas as pd

NO_EARLIER = "none"


def previous_entries(entries: pd.DataFrame, n: int) -> pd.DataFrame:
    """Columns prev_1..prev_n: the comments 1..n positions earlier in the same report."""
    ordered = entries.assign(_t=pd.to_datetime(entries["t_start"], errors="coerce", utc=True))
    ordered = ordered.sort_values(["doc", "_t"], kind="stable")
    by_report = ordered.groupby("doc", sort=False)["comment"]
    shifted = {f"prev_{k}": by_report.shift(k).fillna("") for k in range(1, n + 1)}
    return pd.DataFrame(shifted).reindex(entries.index)


def model_input(comment: str, earlier: list[str]) -> str:
    """Earlier entries oldest first, then the entry to classify."""
    lines = [f"{i}. {text}" for i, text in enumerate([e for e in earlier if e], start=1)]
    history = "\n".join(lines) if lines else NO_EARLIER
    return f"Earlier entries in this report:\n{history}\n\nEntry to classify:\n{comment}"


def add_model_inputs(entries: pd.DataFrame, n: int) -> pd.Series:
    prev = previous_entries(entries, n)
    columns = [f"prev_{k}" for k in range(n, 0, -1)]
    return pd.Series([model_input(comment, list(earlier))
                      for comment, earlier in zip(entries["comment"],
                                                  prev[columns].itertuples(index=False),
                                                  strict=True)],
                     index=entries.index)
