# models.py

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuthorizationRequest:
    agent_id: str
    service: str
    action: str
    resource: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
