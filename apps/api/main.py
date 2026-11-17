"""Tenant HTTP entrypoint. Authentication is deliberately closed until P1."""
from core.http import create_app

app = create_app("api")
