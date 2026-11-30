"""Compatibility name for the established 0.7 federation API, including its shared module state."""

import sys

from backend.domains.federation import legacy

sys.modules[__name__] = legacy
