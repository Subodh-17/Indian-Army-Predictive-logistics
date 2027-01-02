"""Build provenance (audit findings F-02 and F-18): which commit this API process is running.

Set GIT_SHA at image build time (`docker build --build-arg GIT_SHA=$(git rev-parse HEAD)`) or at run time. Render also exposes
RENDER_GIT_COMMIT, which is used as a fallback. Anything that is not a hex commit id is reported as "unknown", never echoed.
"""

from __future__ import annotations

import os
import re
from typing import Mapping

_HEX = re.compile(r"^[0-9a-f]{7,40}$")
UNKNOWN = "unknown"


def git_sha(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    for key in ("GIT_SHA", "RENDER_GIT_COMMIT"):
        value = (env.get(key) or "").strip().lower()
        if _HEX.match(value):
            return value
    return UNKNOWN


GIT_SHA = git_sha()
