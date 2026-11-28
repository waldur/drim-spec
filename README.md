# DRIM: Disaster Recovery Infosystem Manifest

DRIM describes an *infosystem* (the virtual machines, Kubernetes workloads, volumes, networks and
dependencies that together make one service) so that it can be backed up as a self-contained
package and restored somewhere else, after the original infrastructure is gone.

It has three parts:

- a **manifest** describing the infosystem, frozen into each backup;
- a **package** layout in S3-compatible storage: the manifest, an index with every artifact's
  checksum, and the disk and resource artifacts;
- a **protocol** between a *controller*, which holds the description and issues commands, and a
  *DR service*, which backs up, validates and recovers.

A target publishes a **capability descriptor** saying what it can honor, so a manifest can be
checked against a specific deployment before an outage rather than during one.

**Status:** `drim/v1beta1`, a working draft revised against two implementations. See
[IMPLEMENTATIONS.md](IMPLEMENTATIONS.md).

## Reading

| Document | What it is |
|---|---|
| [spec/drim.md](spec/drim.md) | The specification (normative) |
| [spec/primer.md](spec/primer.md) | Why it is shaped this way, and what was measured |
| [spec/changes-from-v1alpha1.md](spec/changes-from-v1alpha1.md) | Every change from `v1alpha1`, with its evidence |
| [proposals/](proposals/) | Changes under discussion |
| [schemas/](schemas/) | JSON Schemas, also served at `https://drim.waldur.com/schemas/<version>/` |
| [examples/](examples/) | A manifest and two capability descriptors |
| [conformance/](conformance/) | Cases an implementation runs to show it conforms |

## Checking a manifest

`drimcheck`, the reference validator, reports what a target would do with a manifest: whether it is
well-formed, coherent, and which of its requests that target honors faithfully, degrades or drops.

```sh
pip install drim-spec
drimcheck examples/manifests/hybrid-billing-system.yaml --target examples/capability/rhosp17.yaml
```

The bundled schemas are available to code as `drim_spec.schema_path("manifest")`.

## Contributing

Changes start as a proposal; see [CONTRIBUTING.md](CONTRIBUTING.md). Releases are described in
[RELEASES.md](RELEASES.md), and decisions in [GOVERNANCE.md](GOVERNANCE.md).

## License

The specification and documentation are licensed under
[Creative Commons Attribution 4.0](LICENSE) (CC-BY-4.0). The JSON Schemas, the conformance cases and
`drimcheck` are licensed under the [Apache License 2.0](LICENSE-CODE), which includes a patent grant
for implementers.
