"""Compatibility ASGI entrypoint for Uvicorn.

Allows running:
    uvicorn backend:app --reload
from the backend directory.
"""

from main import app

