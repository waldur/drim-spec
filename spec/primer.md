# DRIM primer

Why `drim/v1beta1` is shaped the way it is. Not normative: the specification is
[drim.md](drim.md).

## How this version was produced

`v1alpha1` was written before anyone had implemented it. This
revision folds in what was learned building a real target and capturing from a real source: VM and
Kubernetes restore paths exercised on KubeVirt/Ceph, capture from RHOSP 17 (Cinder on Ceph),
packages published to and retrieved from S3, and a multi-disk consistency experiment. Every
normative change below carries the observation that motivated it. Where a change is *not* backed by
a measurement, it says so.

Changes are catalogued with evidence in [`CHANGES-from-v1alpha1.md`](CHANGES-from-v1alpha1.md).

## One manifest, two targets

The same manifest, two targets, materially different answers — which is the whole argument for
validating against a *deployment* rather than a platform name:

| | kubevirt-ceph-lab | rhosp17 |
|---|---|---|
| `billing-api` (k8s) | lands — but requires `<1.35` on a 1.35.7 cluster → **blocking** | **no `tenant-cluster` zone at all** → blocking |
| security groups | ICMP and egress **dropped**, CIDR **degraded** | all **faithful** — expressed natively |
| guest's own IP | **dropped** (masqueraded pod IP) | **faithful** |
| `ssh-ca-trust` adaptation | faithful (libguestfs retrust) | **unsupported** → blocking, it is `required: true` |
| RTO vs 560 GiB | ~2.9 h against an 8 h budget | **~8.8 h — misses its own RTO** |

Neither target is better. That is the point.

## The five changes that matter most

Ordered by how expensive they were to discover.

1. **`stripFields` needs a normative per-kind baseline.** The spec's four-line example is a trap.
   `metadata.namespace` blocks namespace remapping outright — which makes the spec's own validation
   mode unimplementable — and the PVC binding annotations park a restored claim in `Lost` with pods
   `Pending` and nothing explaining why.
2. **`consistency: crash | quiesced` is unfalsifiable as proposed.** Two independent per-volume
   snapshots 4 s apart tore a multi-disk VM; a Cinder "consistent group snapshot" did not — but it is
   **not atomic** (`rbd group list` was empty), it just happened to snapshot the disks in the
   favourable order. Consistency was a function of snapshot order versus write order. v1beta1 records
   `requested` / `achieved` / `method`.
3. **Don't hard-code the codec in the package layout.** v1alpha1 mandates `.zst` everywhere; the
   validated target implements zstd but doesn't document it, and imports failed non-deterministically
   while `gzip` of identical bytes worked every time. Encoding moves into `index.json`.
4. **A component can't say where it lands.** `type → platform` breaks the moment there are two
   targets of the same type, which is the normal case for a hybrid package. Added
   `components[].targetRef` and made `profiles[].platform` a map of landing zones.
5. **Device identity does not survive a restore.** Disks captured as `vdb`/`vdc` arrived as
   `vdc`/`vdd`; a `/dev/vdb1` fstab entry silently stopped mounting while `UUID=` entries were fine.
   Now a normative non-guarantee plus `disks[].guestIdentity`.

## The one constraint that relaxed

§4.3's "every package is fully standalone" turned out to constrain the **published package**, not the
**capture method**. Capturing incrementally and materialising a full artifact before publishing
("synthetic full") produced a **byte-identical SHA-256** to a true full export on two independent Ceph
deployments, with increments at **3.13 %** and **0.51 %** of a full. Every §4.3 invariant survives.

That also surfaced a free win needing no incremental at all: a sparse-aware full export
(`rbd export-diff` from zero) is the *same standalone content* at 15.2 % of the size and a quarter of
the time — 23× faster than the platform's API export path.

v1beta1 therefore keeps the invariant, states that it applies to the archive rather than the capture,
and adds `backupPolicy.chain` plus the availability and encryption requirements incremental capture
introduces (§4.5) — chiefly that the backup path acquires a **read** dependency on the archive, and
that **you cannot delta ciphertext**, so encryption must be outermost.

## What this revision is not

- **Not fully validated.** Changes are marked **measured** or *reasoned* in `CHANGES-…`. The
  cluster-scoped capture (§6.2) and several protocol additions are reasoned, not exercised.
- **Not a v2.** Every manifest change is additive; a v1alpha1 manifest is still valid input. Only
  `packageFormatVersion` breaks, because artifact naming changed.
- **Not a schema implementation.** The JSON Schema is a skeleton, as in v1alpha1.

## Provenance

The measurements were made in two labs, a KubeVirt/Ceph platform and Red Hat
OpenStack 17 (Cinder on Ceph). Where the specification cites a measurement, the raw lab notes
behind it are kept by the authors and are not published.
