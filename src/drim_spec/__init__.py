"""The DRIM schemas and the reference validator, drimcheck."""

import pathlib

SPEC_VERSION = "v1beta1"

_HERE = pathlib.Path(__file__).parent
# Installed, the schemas ship inside the package; in a checkout, they sit at
# the repository root.
_SCHEMAS = _HERE / "schemas" if (_HERE / "schemas").is_dir() else _HERE.parents[1] / "schemas"


def schema_path(name: str, version: str = SPEC_VERSION) -> pathlib.Path:
    """Path of a DRIM JSON Schema: ``manifest`` or ``capability-descriptor``."""
    path = _SCHEMAS / version / f"{name}.schema.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    return path
