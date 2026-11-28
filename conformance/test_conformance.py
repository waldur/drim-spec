"""Run the conformance cases against drimcheck, the reference validator."""

import copy
import json
import pathlib

import jsonschema
import pytest
import yaml

from drim_spec import schema_path
from drim_spec.drimcheck import check

ROOT = pathlib.Path(__file__).resolve().parents[1]
HERE = pathlib.Path(__file__).parent


def load(path):
    text = (ROOT / path).read_text()
    return yaml.safe_load(text) if path.endswith((".yaml", ".yml")) else json.loads(text)


def _pointer(path):
    return [p.replace("~1", "/").replace("~0", "~") for p in path.split("/")[1:]]


def apply_patch(doc, patch):
    """The add, remove and replace operations of RFC 6902."""
    doc = copy.deepcopy(doc)
    for op in patch:
        *parents, last = _pointer(op["path"])
        target = doc
        for part in parents:
            target = target[int(part)] if isinstance(target, list) else target[part]
        key = int(last) if isinstance(target, list) and last != "-" else last
        if op["op"] == "remove":
            del target[key]
        elif op["op"] == "replace":
            target[key] = op["value"]
        elif op["op"] == "add":
            if isinstance(target, list):
                target.insert(len(target) if key == "-" else key, op["value"])
            else:
                target[key] = op["value"]
        else:
            raise ValueError(f"unsupported op {op['op']}")
    return doc


def cases(kind):
    return sorted((HERE / kind).glob("*.json"))


@pytest.mark.parametrize("case", cases("manifests"), ids=lambda p: p.stem)
def test_manifest(case):
    spec = json.loads(case.read_text())
    manifest = apply_patch(load(spec["base"]), spec["patch"])
    schema = json.loads(schema_path("manifest").read_text())
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(manifest))
    assert (not errors) == spec["valid"], [e.message for e in errors] or spec["description"]


@pytest.mark.parametrize("case", cases("preflight"), ids=lambda p: p.stem)
def test_preflight(case):
    spec = json.loads(case.read_text())
    report = check(load(spec["manifest"]), load(spec["target"]), schema_path("manifest"))
    got = [{"area": r["area"], "item": r["item"], "support": r["support"]} for r in report.rows]
    assert len(report.blocking) == spec["expect"]["blocking"]
    assert got == spec["expect"]["rows"]


def test_schemas_are_valid_json_schemas():
    for name in ("manifest", "capability-descriptor"):
        schema = json.loads(schema_path(name).read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        assert schema["$id"] == f"https://drim.waldur.com/schemas/v1beta1/{name}.schema.json"


@pytest.mark.parametrize(
    "descriptor", sorted((ROOT / "examples/capability").glob("*.yaml")), ids=lambda p: p.stem
)
def test_example_descriptors_validate(descriptor):
    schema = json.loads(schema_path("capability-descriptor").read_text())
    jsonschema.validate(yaml.safe_load(descriptor.read_text()), schema)
