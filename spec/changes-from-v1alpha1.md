# `drim/v1alpha1` → `drim/v1beta1` — every change, with the evidence

Each row states what changed, why, and what was actually observed. Rows marked **measured** come from
an implementation; rows marked *reasoned* do not, and are flagged as such deliberately.

## Compatibility

- **Manifest:** every change is additive at the schema level — new optional fields plus normative
  behaviour requirements. A `v1alpha1` manifest remains valid input.
- **Package:** `packageFormatVersion` goes to **2.0.0** because artifact naming changed (§4.2).
  Readers must still restore `1.x`.

---

## A. Changes that fix a silent failure

These are the ones that cost real time. Every one produced a system that *looked* healthy.

### A1 · `stripFields` gains a normative per-kind baseline (§6.3) — **measured**

`v1alpha1`'s example (`metadata.uid`, `metadata.resourceVersion`, `status`, `spec.clusterIP`) reads
like the answer. It is not.

| Missing from the example | Observed |
|---|---|
| `metadata.namespace` | `kubectl apply -n <other>` rejected outright. **No namespace remap is possible — which makes the spec's own validation mode (a clone in a temporary namespace) unimplementable.** |
| PVC `pv.kubernetes.io/bind-completed`, `bound-by-controller` | Restored claim goes straight to **`Lost`**. Pods `Pending`, nothing explaining why. Broke the first restore attempt. |
| PVC `volume.kubernetes.io/storage-provisioner` (+ beta alias) | Names the **source** CSI driver, contradicting a remapped StorageClass |
| PVC `volume.kubernetes.io/selected-node` | Names a node that does not exist in the target |
| `metadata.ownerReferences` | Dangling UIDs; garbage-collected immediately after restore |
| `metadata.finalizers` | Deletion of a failed restore hangs |

Also normative: **never capture `kube-root-ca.crt`** — a naive namespace include-list picks it up, and
it carries the *source* cluster's CA bundle into the target.

### A2 · Consistency becomes requested/achieved/method (§6.6) — **measured**

`v1alpha1` §14.1 proposed `consistency: crash | quiesced`. As proposed it is unfalsifiable.

One multi-disk VM, one write load, an application-level cross-disk invariant (payload fsync'd to disk
A, then its checksum fsync'd to disk B):

| capture | gap | result |
|---|---|---|
| two independent per-volume snapshots | 4 s | **torn** — disk B held 47 index entries whose payloads were absent from disk A |
| Cinder "consistent group snapshot" | 1 s | clean |

But the clean one is **not atomic**: `rbd group list` on the pool was empty, so the driver issued two
ordinary snapshots. It was clean only because it happened to snapshot B before A, and the writer
always writes A then B, so an older B can only lag.

> Consistency was a function of **snapshot order versus application write order**. A DR service
> setting `quiesced` because the platform advertises consistency groups would record a guarantee it
> does not have.

Hence: record what was *achieved*, name the `method`, and forbid claiming `quiesced` for an
order-dependent method. Only `fs-freeze` and `vm-poweroff` are order-independent.

An earlier run of the same probe saw **no** tearing on the naive path — absence of tearing in one
sample is not evidence of safety, which is itself an argument for the `method` field.

### A3 · Disk identity is not preserved (§6.7) — **measured**

Disks captured as `vdb`/`vdc` arrived as `vdc`/`vdd`; the target attaches its own cloud-init disk
first. In the same boot, `UUID=` mounts succeeded and a `/dev/vdb1` fstab entry **silently did not
mount**. With `nofail` the guest boots and the filesystem is simply absent.

Added: a normative non-guarantee, `disks[].guestIdentity`, and a recommended pre-flight fstab scan at
capture time — while the source still exists to fix.

### A4 · Guest adaptation to the target's access plane (§6.10) — **measured**

Not modelled at all in `v1alpha1`. On a platform whose SSH trust anchor is a per-site CA, an imported
guest carries the wrong trust: the VM runs, the guest agent connects, health checks pass, and **every
human login is rejected**. Generalises to any target with a host-side trust anchor.

Measured nuance: on KubeVirt the NoCloud `instance-id` derives from the *new VM*, so a guest with
cloud-init and NoCloud **does** re-run it and self-adapts. Guests without cloud-init, or with a
datasource list excluding NoCloud, do not.

### A5 · Level 3 must include a tear-detecting check (§8.2) — **measured**

A torn capture produced a VM that booted, mounted both filesystems, and passed every infrastructure
check. The tear was invisible until an application-level cross-disk invariant was evaluated.

---

## B. Changes that fix a portability or interop assumption

### B1 · Artifact encoding is declared, not encoded in the filename (§4.2) — **measured**

`v1alpha1` hard-codes `.zst` throughout its layout. Against a real target (KubeVirt CDI v1.65.0):

- zstd is **implemented but undocumented** — the vendor lists `gz` and `xz` only.
- Imports failed **non-deterministically**: three different decoder errors for the same valid artifact
  across runs (`reserved block type encountered`, `window size exceeded`, `unexpected EOF`).
- Eliminated as causes: the artifact (`zstd -t` passes; single-frame, 2 MiB window), the transport
  (byte-exact SHA-256 on 6/6 fetches, reproduced over two independent transports), and the content
  (a controlled trio inverted the apparent pattern).
- The same bytes as **gzip**, and as **raw**, imported every time — including six-for-six in a later
  run.

So a producer following the spec literally ships the one codec its target does not advertise.

### B2 · The portability rule is stated (§1.3) — *reasoned, with a measured basis*

Backend-native deltas (`rbd export-diff`) can only be applied by the same backend family. Checking the
target rather than assuming: CDI *does* have staged-import machinery (`Checkpoints[]`,
`previous`/`current`, `finalCheckpoint`) — but only for VDDK and imageio sources. For `http`/`s3`,
the DRIM transport, **there is no delta application at all**.

### B3 · `source` becomes a discriminated union (§6.9) — **measured**

`v1alpha1`'s `source` is OpenStack-shaped. Capturing from KubeVirt and from Kubernetes required
inventing platform-specific blocks with `cluster`/`namespace`/`claim` fields.

### B3a · Network topology and firewall state (§6.8a) — **measured**

`v1alpha1` has **no** concept of a security group, firewall rule, subnet-as-captured-state, router or
floating IP. A source VM pinned to `10.90.0.150` behind four SG rules was captured and restored:

| probe | source intent | after restore | evidential value |
|---|---|---|---|
| tcp/22, tcp/80 | allow | ✅ reachable | **measured** |
| tcp/3306 | not in the SG | blocked | *inconclusive* — listener never started |
| tcp/5432 | allow from `10.90.0.0/24` | blocked | *inconclusive* — same |
| icmp | allow | ❌ **dropped — inexpressible via a port-forwarding VIP** | **measured** |

The addressable identity *was* recoverable exactly. What broke did so silently: a literal CIDR is a
source-environment coordinate that does not survive renumbering, and the guest's own address is never
preserved, so peer rules keyed on this machine's source IP break too. That the CIDR rule can no longer
match anyone is *reasoned* from the restored policy text against the target's address plan, not
measured — the probe that was meant to show it could not distinguish a denied port from a dead one.
Hence `remoteRef`, the faithful/degraded/dropped reporting requirement, and §8.2a — which gained the
requirement that an unestablished negative is reported `inconclusive`, never `passed`.

### 8.2b / 6.4 / 7 — orchestration semantics the spec left implicit — **measured**

A ~130-line orchestrator implementing §6.4, §7 and §8.2 literally, run against a five-scenario
suite, produced four normative additions:

| finding | why the spec needed it |
|---|---|
| `relationships` is the ordering authority; `bootOrder` is a **tiebreak within a dependency level** | reading it the other way round starts a dependent first whenever the numbers disagree with the edges |
| a cycle in `relationships` is a **manifest validation error** | otherwise the orchestrator waits forever on a component waiting on it — the failure presents as a hang |
| a failed `startupGate` MUST **block** the dependent, not merely be recorded | the difference between a gate and a metric |
| validation-mode teardown is **`finally` semantics**; `ttlSeconds` is a backstop for the orchestrator dying | conditional cleanup leaks exactly on the failure path, where a human is already busy |

Plus a practical note now in §7: gates **fail fast on a refusal and slowly on a drop** (15.8 s vs the
full budget, measured). A `timeoutSeconds` tuned against a refusing target is far too short in
production, where the failure mode is a drop.

### B4 · `resourceCapture.clusterScoped` (§6.2) — *reasoned*

Namespace-scoped capture cannot carry CRDs or ClusterRoles, so an operator-backed application never
reconciles after restore. Largest gap for sources other than the measured KubeVirt target, such as RKE2, which typically carries
cert-manager, an ingress controller and several operators. Not exercised — the validated workload was
deliberately simple.

### B5 · `kubernetesVersion` upper bound expected (§6.2) — **measured**

Tenant cluster versions were capped by the newest available node image, not by the management
cluster, so `>=1.28` alone was unsatisfiable in practice.

---

## C. Changes that make the format expressible

### C1 · `components[].targetRef` and profile landing zones (§6.0, §10) — **measured**

A hybrid package (one `vm` + one `k8s` component) restored into **two different clusters**. Binding
components to platforms implicitly by type works only while there is one target per type; the fan-out
had to be hard-coded because the manifest could not express it. `profiles[].platform` becomes a map,
and gains `provisioning.onMissing` because a landing zone may not exist yet.

### C2 · `secretsRequired` (§7.1) — **measured**

The restored Deployment would not start until a human supplied a Secret — `WAITING_INPUT` working
exactly as designed. But the manifest never says *which* secrets exist, so the only way to learn was
reading a pod's `CreateContainerConfigError`. Names are not secret; values in this block are a
validation error.

### C3 · `startupGate.from` and `check: none` (§6.4) — **measured**

Nothing in the tenant cluster could open a TCP connection to a VM on the management cluster's pod
network. The gate would silently never run, or fail for the wrong reason.

### C4 · Network modes are requests with a required fallback (§6.8) — **measured**

Only `dhcp` is honourable on the validated target's default VM binding; on OpenStack `preserve` is
usually impossible too. Silently downgrading and declaring success is worse than saying so.

### C5 · `flavorMapping.matchAtLeast` (§10) — **measured**

Exact `match` cannot be satisfied by a finite catalog. The target's catalog topped out well below the
spec's own worked example, so a faithful restore stalled at `WAITING_INPUT`.

### C6 · `deliveryMode: presigned-url` (§10) — **measured**

An `s3://` source needs credentials in the restore target's namespace, where the tenant can read them.
A presigned URL puts nothing there. Validated end to end; the signature covers `Host`, so the URL must
be signed for the endpoint the *importer* will use.

---

## D. Incremental capture

### D1 · §4.4 clarified: the invariant constrains the published package, not the capture method — **measured**

`v1alpha1` reads as forbidding incremental anywhere. Validated on two independent Ceph deployments: a
base `export-diff` from zero plus an incremental `export-diff`, materialised with `import-diff`,
produced a **byte-identical SHA-256** to a true full export of the same snapshot.

| | 1 GiB image, +30 MiB | 10 GiB volume, +40 MiB |
|---|---|---|
| base (`export-diff` from zero) | 29.3 % of a full | 15.2 % |
| increment | 3.13 % (32×) | 0.51 % (197×) |
| synthetic == true full | **identical** | **identical** |

Also: `export-diff` from zero is **sparse-aware** where `export` is not — the same standalone content
at 15.2 % of the size and a quarter of the time. Against the platform's API export path for the same
artifact, **23× faster with no format change at all**.

### D2 · §4.5 — requirements incremental capture introduces — **measured + reasoned**

Full-always reads the source and writes S3, never reading back. Incremental changes that:

- **Anchor retention** on the source, deleted transactionally with capture success (measured cost: one
  increment of pinned extents, 33 MB / 54 MB).
- **The backup path acquires a read dependency on the archive** — an S3 outage stops backups, not just
  restores. Explicit fallback to full required.
- **Encryption must be outermost**: you cannot delta ciphertext. Order is
  `capture → delta → materialise → compress → encrypt`.
- **Client-side encryption forces decrypt-on-backup** — producing revision N+1 requires decrypting N,
  so the previous key must outlive rotation by a cycle. SSE-KMS avoids this.
- **Drift is undetectable from inside the package**: a drifted synthetic full matches its own
  `index.json`. Hence `fullEvery` and §8.4.

### D3 · `index.json.capture` and `backupPolicy.chain` (§4.6, §12) — *reasoned*

Without capture provenance, an archive of synthetic fulls is indistinguishable from an archive of true
fulls and the drift risk is unauditable.

---

## E. Smaller corrections

| Change | Basis |
|---|---|
| Checksums verified on the **artifact**, before restore (§8.1) | **measured** — importers resize; a 112 MiB image landed as 1 GiB, so the landed volume legitimately never matches |
| …and SHOULD be verified after landing too (§8.1) | **measured** — a truncated *raw* import has no integrity check and lands silently corrupt; compressed formats failed loudly only because they validate |
| `guestAgent` optional; absence must not fail level 1 (§8.1) | *reasoned* — an imported foreign image may not have it |
| `producer.json` in `representation-info/` (§4.1) | *reasoned* — capture correctness varies by producer |
| `metadata.runbook` promoted to a first-class field (§5) | *reasoned* — `v1alpha1` referenced `manifest:/metadata/runbook` in the protocol but never defined it |
| `failed.reasonCode` gains `base-unavailable` (§9) | follows D2 |
| Recommendation 9: prefer backend-native sparse export where reachable (§11) | **measured** — 23× faster; cost is blast radius, since such credentials read every tenant's volumes |

---

### E-gates · §9.6 operation gates and §9.8 failback — *reasoned*

Gates moved from `spec.recovery.gates` (recovery only, four positions) to `spec.gates`, each naming
its `operation` (`recover`, `validate`, `failback`). The positions are the points between each
operation's steps (table in §9.6), plus `before-level` with a `level`, which stops before a boot
level of the dependency DAG. Operators asked to stop a recovery after the database tier rather than
only "before the applications", and to hold a validation clone for inspection before teardown. The
old form is read as `operation: recover`. `failback` (§9.8) is new: freeze at the DR site, capture,
restore and boot at the return target, switch over, decommission, with a thaw on failure before
switchover. Two hooks support it: `restore.quiesce` on a component and `switchover` on a profile.

## F. Open questions closed by this revision

| `v1alpha1` §14 | Resolution |
|---|---|
| 1 · Hybrid snapshot consistency; is quiesce needed? | **Closed, and the proposed flag was insufficient.** Yes for any real guarantee — only `fs-freeze`/`vm-poweroff` are order-independent. Replaced by requested/achieved/method (§6.6, A2). |

Questions 2–7 of `v1alpha1` §14 remain open and are carried forward, joined by four new ones (§14).

---

## G. What `v1alpha1` got right

Worth recording, because the above is all criticism:

- **`index.json` + BagIt** made an S3 round trip verifiable in ten lines of code.
- **Standalone revisions** meant restore never had to resolve a chain — and proved to be compatible
  with incremental capture after all, which is the best kind of constraint.
- **The secrets posture** produced exactly the intended stop-and-ask behaviour, observed rather than
  asserted.
- **`bootOrder` + `relationships`** were sufficient to drive a two-zone fan-out once the destination
  could be named.
- **The §6.1 layering rule** — platform identity in the manifest, backend facts resolved at capture
  time — held up exactly as written, and is what makes a backend-native export possible without
  putting backend specifics in the manifest.
- **The §9.5 information boundary** needed no change.

### §8.2 / §10.5 — validation levels were unvalidated, and targets were unqueryable — **measured**

Two holes found by asking "are health checks validated?" and "can we tell up front what a target
supports?". They turned out to be the same gap at two scopes.

**Target-independent.** `validation.levels[]` was `{"type": "object"}` — free-form. Nothing checked
that a check `type` was known, that a `target` named a real component, or that the level names meant
anything. Measured consequence: a **one-character typo** in a level name (`connectivity` →
`connectivty`) caused all six connectivity checks to be skipped and the run to report **PASSED**.
The schema now closes the level and check vocabularies with `additionalProperties: false` and
per-type required fields, and §8.2 requires the report to state how many checks **executed**, not
only the verdict — a verdict from zero executed checks is indistinguishable from one from all of them.

This is the same error shape as the two corrections above: *absence of a negative signal read as a
positive result.* It appeared three times in one validation effort (a probe blocked because nothing
was listening; a negative assertion with no established positive; zero checks reported green), which
is why it is now a stated requirement rather than a note.

**Target-dependent (§10.5, new).** A profile says *where* to restore, never *what that place can
honour*. Since a manifest field the target cannot express fails silently rather than loudly, this is
the dominant failure mode in the spec. Targets now publish a `drim.capability/v1 TargetDescriptor`,
and a DR service produces a pre-flight report from `(manifest × descriptor)` using the §8.5
`faithful | degraded | dropped | unsupported` vocabulary, so `intended → predicted → achieved` can be
diffed. Every claim carries `verified` or `declared`, and a missing claim reports `unknown` — never a
pass.

Capabilities are **per-deployment, not per-platform**: one KubeVirt/Ceph deployment is CephFS-only and another
does RBD+CephFS; RHOSP's `consistent_group_snapshot_enabled` is per-volume-type. A hard-coded
platform table cannot express that, which is why the descriptor is published by the target.

Run against the §13 example, the reference validator returned findings that no amount of reading the
manifest would surface — including one in the example itself (`kubernetesVersion: ">=1.28 <1.35"`
against a 1.35.7 cluster) and an RTO that **fails by arithmetic** on one of the two targets: 560 GiB
needs ~2.9 h at the 59 MB/s one target publishes and ~8.8 h at the 19.1 MB/s Cinder/Glance path of
the other, against a declared `rto: 8h`.
