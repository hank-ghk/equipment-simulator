from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from simulator.config.models import Profile
from simulator.config.validator import ConfigError, validate_profile


def load_profile(path: str | Path) -> Profile:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    try:
        profile = Profile.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError([f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]) from exc
    errors = validate_profile(profile)
    if errors:
        raise ConfigError(errors)
    return profile
