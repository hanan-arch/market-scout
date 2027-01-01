"""Settings files (YAML) and keys (.env). Keys never go in a settings file or in the repo."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "configs"


class SetupError(Exception):
    """Something the person has to set up. Shown as a plain message, without a traceback."""


def load_env(path=ROOT / ".env"):
    """Read KEY=value lines. A variable that is already set wins, so a server can override the file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and value.strip() and not name.lstrip().startswith("#"):
            value = value.split(" #")[0].strip().strip("'\"")      # allow a comment after the value
            os.environ.setdefault(name.strip(), value)


def require_key(name, why):
    value = os.environ.get(name)
    if not value:
        raise SetupError(f"{name} is missing. {why}. Copy .env.example to .env and fill it in.")
    return value


def read(path):
    path = Path(path)
    if not path.exists():
        raise SetupError(f"Settings file not found: {path}")
    try:
        values = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise SetupError(f"{path} is not valid YAML: {error}") from None
    if not isinstance(values, dict):
        raise SetupError(f"{path} should hold settings as 'name: value' lines")
    return values


def write(path, values):
    """Write to a temporary file first, so a crash cannot leave half a settings file."""
    path = Path(path)
    draft = path.with_suffix(".tmp")
    draft.write_text(yaml.safe_dump(values, sort_keys=False, allow_unicode=True), encoding="utf-8")
    draft.replace(path)
