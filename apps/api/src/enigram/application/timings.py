"""Where an answer's wall-clock went: extra["timings"], in seconds. `total` is the whole answer;
the STAGES run one after the other, and one that called no model is null. Inside the loop,
`final_turn` is the last model call, the one that wrote the answer, and `tool_turns` how many
calls came before it."""

import dataclasses
import time
from typing import Any

from enigram.domain.answer import QueryResult

STAGES = ("rewrite", "route", "documents", "loop", "repair", "guard", "verify")
_EMPTY = dict.fromkeys(("total", *STAGES, "final_turn", "tool_turns"))


def with_timings(result: QueryResult, start: float, **stages: float | None) -> QueryResult:
    """`stages` added to the ones an inner step recorded; `total` runs from `start` to now."""
    timings: dict[str, Any] = {**_EMPTY, **(result.extra.get("timings") or {}), **stages}
    timings["total"] = time.perf_counter() - start
    rounded = {k: round(v, 3) if isinstance(v, float) else v for k, v in timings.items()}
    return dataclasses.replace(result, extra={**result.extra, "timings": rounded})


def decision_secs(before: QueryResult, after: QueryResult, start: float) -> float | None:
    """The time since `start` of a stage that turned `before` into `after`, or None when it
    asked the decider nothing."""
    asked = len(after.extra.get("decisions") or []) > len(before.extra.get("decisions") or [])
    return time.perf_counter() - start if asked else None
