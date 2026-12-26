"""Writing the audit log (plans/improve-3-agent-surfaces.md, 3.3)."""

import logging
from typing import Any

from enigram.application.ports import AuditLog

log = logging.getLogger(__name__)


async def record(
    audit: AuditLog, workspace: str | None, actor: str, action: str, target: str, **details: Any
) -> None:
    """Called once the change is made. A failure to store the entry goes to the log with the
    entry in it, and does not fail the request: the change stands, and a new key is only in that
    one answer."""
    try:
        await audit.add(workspace, actor, action, target, details)
    except Exception:
        log.exception("[audit] not stored: %s %s %s %s", workspace, actor, action, target)
