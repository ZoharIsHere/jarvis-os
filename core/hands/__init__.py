"""PC-control tools (agent SENSES). Importing this package registers every tool.

Platform libs are imported lazily inside the Windows implementations, so import is safe anywhere.
"""
from . import apps, files, input, media, scripts, system, windows  # noqa: F401  (registration side effects)
