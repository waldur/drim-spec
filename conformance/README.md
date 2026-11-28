# Conformance cases

Plain JSON, so that an implementation in any language can run them. Paths are relative to the
repository root.

## `manifests/`

Each case applies a [JSON Patch (RFC 6902)](https://www.rfc-editor.org/rfc/rfc6902) to a base
manifest and says whether the result is a valid manifest of this version:

```json
{"description": "…", "base": "examples/manifests/….yaml",
 "patch": [{"op": "remove", "path": "/apiVersion"}], "valid": false}
```

A **producer** never writes a manifest a case marks invalid; a **restorer** and a **validator**
reject each one before acting on it.

## `preflight/`

Each case pairs a manifest with a target's capability descriptor and gives what a **validator**
predicts: the number of blocking findings and the verdict (`faithful`, `degraded`, `dropped`,
`unsupported`, `unknown`) for each request. Wording is free; the area, item and verdict are not.

## Running them

`test_conformance.py` runs every case against `drimcheck`, the reference validator:

```sh
uv run pytest
```

Another implementation runs the same files with its own harness.
