# ./authorization/request.py
"""Backward-compatible import location for authorization requests.

There must be one request type: agents create it and authorizers consume it.
"""

from models import AuthorizationRequest

__all__ = ["AuthorizationRequest"]
