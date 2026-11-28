# Releases

The working draft is `spec/drim.md`. A release:

1. Moves accepted proposals in and updates `spec/changes-from-<previous>.md`.
2. Copies `spec/drim.md` to `spec/versions/<version>.md`; that copy is never edited again.
3. Freezes `schemas/<version>/`. A schema's `$id` is
   `https://drim.waldur.com/schemas/<version>/<name>.schema.json`, and the file is served there for
   as long as the version is supported. A published schema is never changed in place.
4. Tags the repository `<version>` (for example `v1beta1`) and publishes `drim-spec` to PyPI.
5. Updates IMPLEMENTATIONS.md as implementations confirm the new version.

Versions follow `drim/v<major><maturity>`, as the specification's §3 defines: changes within a major
version are additive, and a breaking change is a new major version. The `drim-spec` package has its
own semantic version.
