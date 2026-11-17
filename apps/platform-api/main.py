"""Platform HTTP entrypoint. Separate credentials; no public business routes in P0."""
from core.http import create_app

app = create_app("platform-api")
