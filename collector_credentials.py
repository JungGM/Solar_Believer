"""Collector credentials supplied by environment or a local untracked env file."""

import os
from pathlib import Path

DATA_GO_KR_API_KEY = ""


def get_api_key(name, env_file=None, environment=None):
    values = os.environ if environment is None else environment
    selected = values.get(name, "").strip()
    if selected:
        return selected
    if env_file is not None and Path(env_file).is_file():
        from dotenv import dotenv_values

        selected = (dotenv_values(env_file).get(name) or "").strip()
        if selected:
            return selected
    defaults = {"DATA_GO_KR_API_KEY": DATA_GO_KR_API_KEY}
    return defaults.get(name, "")
