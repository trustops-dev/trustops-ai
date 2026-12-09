"""FastAPI composition and HTTP adapters for TrustOps AI."""

from .bootstrap import AppContainer, build_container
from .main import create_app

__all__ = [
    "AppContainer",
    "build_container",
    "create_app",
]
