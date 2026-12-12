"""PII marks on indexed SQL columns (plans/ontology-features.md, feature 4, D2). The rules are
auto-ontology's metadata-only name rules (rules.py, models.py: Apache-2.0, see
docs/project/third-party-licenses.md): only the column and table names are read, never a value."""

from enigram.domain.pii.models import ColumnInput
from enigram.domain.pii.rules import evaluate_rules

PII_PREFIX = "pii:"  # a column symbol's decorator, e.g. "pii:email_address"


def pii_mark(table: str, column: str) -> str | None:
    """The decorator for a column the rules call PII with confidence ≥ 0.9, else None. A table
    named with its database (umami.session_data) is judged by its own name."""
    decision = evaluate_rules(ColumnInput(column_name=column, table_name=table.split(".")[-1]))
    if decision is None or not decision.should_auto_tag():
        return None
    return f"{PII_PREFIX}{decision.category}"
