# Infosystem Description Format for Disaster Recovery (DRIM)

**DRIM — Disaster Recovery Infosystem Manifest**
Specification version: `drim/v1beta1`
Package format version: `2.0.0`
Status: working draft, revised against an implementation
Date: 2026-08-12
Supersedes: `drim/v1alpha1` (2026-07-17)

> How this version was produced, and the evidence behind each change, are in
> [primer.md](primer.md) and [changes-from-v1alpha1.md](changes-from-v1alpha1.md).

---

## Conventions and conformance

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT",
"RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as
described in BCP 14 [RFC 2119] [RFC 8174] when, and only when, they appear in all capitals, as shown
here.

A requirement applies to one of these roles; an implementation names the roles it conforms to:

| Role | Conforms when it |
|---|---|
| **Producer** | writes packages (§4) whose manifest (§5–§7) and index validate against this version's schema |
| **Restorer** | validates and restores packages (§8, §10) and reports what it achieved |
| **Controller** | issues commands and records events over the protocol (§9) |
| **Validator** | checks a manifest against the schema and a target's capability descriptor (pre-flight) |

A DR service is usually a producer and a restorer. The cases under `conformance/` exercise each role.

---

## 1. Goals and Scope

### 1.1 What the format solves

- Declarative description of an infosystem as a single unit: Kubernetes workloads, virtual machines
  (OpenStack/Cinder volumes; typically CEPH-backed), networks, dependencies.
- Full portability: restoration on a **different** environment under the assumption that the original
  infrastructure is destroyed.
- Two launch modes: **validation** (backup verification on a clone while the live system runs) and
  **recovery** (production restoration).
- Automated verification of system health after restoration.
- Secrets are never captured as values (§7). v1beta1 adds a **declaration** of which secrets a
  restored system needs, because names are not secret and an operator cannot act on an empty list.
- Independence from any controller: the format and the DR service communicate via a versioned task/event
  protocol (§9), but the package is self-sufficient.

### 1.2 What the format deliberately does NOT solve

- It is not an orchestration system by itself — it is data for the DR service.
- It does not store secret values.
- It does not describe CI/CD or the application lifecycle outside the DR context.

### 1.3 The portability rule (new, normative)

> **A package MUST be restorable by a consumer that shares no storage technology with the producer.**

This rule exists because it is easy to violate accidentally. Backend-native delta encodings
(`rbd export-diff`, VMware CBT streams) can only be applied by the same backend family; a package
carrying one is not portable. Such encodings MAY be used for *capture* (§4.4) but MUST NOT appear as
published artifacts.

---

## 2. Terminology

| Term | Meaning |
|---|---|
| Infosystem | Logical unit: a set of components restored together |
| Package | Self-sufficient set in S3: manifest + index + snapshots + data |
| Manifest | YAML document in DRIM format describing the infosystem |
| DR service | Independent service executing backup/validation/recovery on a controller's commands |
| Controller | The system that holds the infosystem description, issues DR commands and records their events (for example Waldur) |
| Profile | Set of mapping parameters for a specific target environment |
| **Landing zone** | A distinct target endpoint a component is restored into. One profile may declare several |
| **Materialisation** | Producing a full, standalone artifact from a base plus deltas, on the DR service's side |

---

## 3. Versioning

### 3.1 Manifest schema version

`apiVersion` is mandatory, format `drim/v<major><maturity>`:

- `drim/v1alpha1` → **`drim/v1beta1`** → `drim/v1` — evolution without breaking changes within a
  major version.
- Breaking change ⇒ `drim/v2`.
- The DR service MUST support reading at least the two latest major versions (N and N−1).

Every change in v1beta1 is additive at the schema level: new optional fields, plus normative
*behaviour* requirements on implementations. A `v1alpha1` manifest remains valid input.

### 3.2 Package version

`packageFormatVersion` in `index.json` is **`2.0.0`** in this revision. The bump is required because
artifact naming changed (§4.2): encoding is no longer implied by the filename. A DR service MUST
support `1.x` packages for restore.

### 3.3 Content version

Each backup is a `revision` (monotonic counter + timestamp + content hash). The manifest inside a
package is frozen at backup time.

---

## 4. Package Structure in S3

```
s3://<bucket>/<infosystem-id>/<revision>/
├── index.json                 # package index: versions, checksums, sizes, ENCODING, artifact map
├── manifest.yaml              # DRIM manifest (this format)
├── manifest.sig               # manifest signature (optional, recommended)
├── snapshots/
│   ├── vm/<vm-name>/
│   │   ├── disk-0             # full volume export — extension NOT significant, see §4.2
│   │   └── disk-0.meta.json   # geometry, resolved storage-backend facts, checksums
│   └── k8s/
│       ├── resources.tar      # dump of resource manifests
│       ├── cluster-scoped.tar # CRDs, ClusterRoles etc. — see §6.2
│       └── pv/<pvc-name>.tar  # PV data
├── artifacts/                 # application artifacts (§6.5)
├── representation-info/       # OAIS-style self-description (§4.1)
│   ├── drim-schema-v1beta1.json
│   ├── format-notes.md
│   ├── tool-versions.json
│   └── producer.json          # NEW: which implementation produced this package
├── manifest-sha256.txt        # BagIt-compatible checksum manifest (§4.3)
├── bag-info.txt               # BagIt metadata (optional)
└── logs/
    └── backup.log            # backup journal
```

**Invariants:**

1. The package is self-sufficient: the whole system can be restored from it (except secret delivery).
2. `index.json` contains SHA-256 **and the encoding** of every artifact. Validation starts with
   checksum verification.
3. Encryption at rest is mandatory (SSE-KMS or client-side). Keys are versioned separately from the
   data and delivered outside the package. **See §4.5 for how this interacts with incremental
   capture — the ordering is a hard constraint.**
4. Retention and immutability (S3 Object Lock) are an infosystem-level policy, set in `backupPolicy`.
5. Cross-region replication of packages with independent credentials is strongly recommended.

### 4.1 Representation information (OAIS)

Unchanged from v1alpha1, plus `producer.json`: the name and version of the implementation that
produced the package. Capture correctness varies by producer, and a package restored years later
should say what made it.

### 4.2 Artifact encoding is declared, not encoded in the filename (CHANGED)

`v1alpha1` named artifacts `disk-0.raw.zst`, `resources.tar.zst`, `pv/<pvc>.tar.zst` — hard-coding
both the container format and the compression codec into the layout.

**This is now forbidden.** Artifact names carry no encoding significance; `index.json` declares it:

```json
{
  "artifacts": {
    "snapshots/vm/db-primary/disk-0": {
      "sizeBytes": 1627411784,
      "sha256": "…",
      "format": "raw",
      "compression": "gzip",
      "uncompressedSizeBytes": 10737418240,
      "uncompressedSha256": "…"
    }
  }
}
```

`format`: `raw` | `qcow2` | `tar`.
`compression`: `none` | `gzip` | `xz` | `zstd`.

**Why.** The mandated codec was `zstd`. Measured against a real target (KubeVirt CDI v1.65.0): zstd is
implemented but **undocumented** — the vendor lists `gz` and `xz` only — and imports failed
non-deterministically, with three different decoder errors for the same valid artifact across runs,
while `gzip` of identical bytes succeeded every time. A producer following `v1alpha1` literally ships
the one codec its target does not advertise. Declaring the encoding lets a DR service transcode to
something the target claims to support instead of discovering the gap as a crash-looping importer.

**Recommendation:** default to `gzip` unless the target is known to accept otherwise.

### 4.3 BagIt compatibility

Unchanged. `manifest-sha256.txt` and optional `bag-info.txt` alongside `index.json`.

### 4.4 Package independence, and what it does *not* constrain (CLARIFIED)

Every **published package** is fully standalone: each revision is a complete backup with no references
to any other revision. Any single revision can be restored or pruned in isolation; there are no
base/delta chains in the archive, no cross-revision reference counting, and prune is a prefix delete.

> **This constrains the published package, not the capture method.** A DR service MAY capture
> incrementally and materialise a full, standalone artifact before publishing ("synthetic full").

`v1alpha1` read as forbidding incremental anywhere, which discourages the one variant that costs
nothing. Measured on two independent Ceph deployments: a base `export-diff` from zero plus an
incremental `export-diff`, materialised with `import-diff`, produced a **byte-identical SHA-256** to a
true full export of the same snapshot. Increments were **3.13 %** and **0.51 %** of a full export.

Two consequences worth stating:

- **Sparse-aware full export is a free win.** `rbd export-diff` from zero produced the same standalone
  content as `rbd export` at **15.2 %** of the size and a quarter of the time, because it writes only
  allocated extents. Producers SHOULD prefer a sparse-aware full export.
- **True delta chains in the archive remain forbidden**, because they break §1.3 (portability) and the
  restore/prune invariants, and because storage cost is already mitigated by S3 lifecycle tiering.

### 4.5 Requirements introduced by incremental capture (NEW)

A DR service that captures incrementally MUST satisfy all of the following. These do not apply to
full-always capture, which is why they are stated separately.

1. **Anchor retention (source side).** The source must retain the anchor snapshot until the next
   capture succeeds. Its deletion MUST be transactional with that success; otherwise the next run
   silently degrades to a full and may exceed the backup window.
2. **Base availability (DR side).** Materialisation needs the previous revision's bytes, so the
   **backup path acquires a read dependency on the archive**. The service MUST fall back to a full
   capture when the base cannot be obtained, and MUST record which mode was used (§4.6).
3. **Encryption ordering.** `capture → delta → materialise → compress → encrypt`. Encryption MUST be
   outermost. Deltas of ciphertext are worthless — a small plaintext change rewrites the whole stream.
4. **Key lifetime.** With client-side encryption, producing revision N+1 requires *decrypting*
   revision N, so the previous key MUST remain available for at least one further cycle.
   **SSE-KMS avoids this** and is RECOMMENDED where incremental capture is used.
5. **Drift detection.** A materialised full inherits any error in the held base and still matches its
   own `index.json`, because the index is computed from the drifted bytes. Implementations MUST take a
   genuine full at `backupPolicy.chain.fullEvery`, and SHOULD verify a materialised artifact against a
   source-side digest before publishing.

### 4.6 Capture provenance (NEW)

`index.json` MUST record how the package was produced:

```json
{
  "capture": {
    "mode": "full | synthetic-full",
    "method": "rbd-export-diff | volume-upload-to-image | csi-snapshot | filesystem",
    "basedOnRevision": "2026-08-11T20-23Z",
    "fullSince": "2026-08-05T03-00Z"
  }
}
```

Without this, an archive of synthetic fulls is indistinguishable from an archive of true fulls, and
the drift risk in §4.5(5) is unauditable.

---

## 5. Manifest: Top-Level Structure

```yaml
apiVersion: drim/v1beta1
kind: Infosystem
metadata:
  name: billing-system
  id: "0d9f7c2e-..."            # UUID, stable across revisions
  owner: "org:acme/project:billing"
  runbook: |                    # free text shown at WAITING_INPUT (§11)
    ...
  labels:
    criticality: tier-1
    rpo: "4h"
    rto: "8h"
spec:
  components: []                 # §6
  relationships: []              # §6.4
  secretsRequired: []            # §7 — NAMES ONLY, never values
  validation: {}                 # §8
  launchModes: {}                # §8.3
  profiles: []                   # §10
  backupPolicy: {}               # schedule, retention, encryption, chain
```

The keys `secrets` and `vaults` remain **reserved** and MUST be rejected by v1beta1 validators.
`secretsRequired` (§7) is deliberately a different key: it carries no values.

---

## 6. Components

Key principle unchanged: **abstract requirements instead of concrete resources**. Source-environment
specifics go into `source` blocks (for audit); mapping to the target lives in profiles.

### 6.0 Landing zone binding (NEW)

```yaml
- name: billing-api
  type: k8s
  targetRef: tenant-cluster      # names a key under profiles[].platform
```

`targetRef` defaults to the component `type`, preserving v1alpha1 behaviour.

**Why.** `v1alpha1` binds a component to a platform implicitly by type, which works only while there
is exactly one target per type. In the implementation, a `vm` component lands on a management cluster
while a `k8s` component lands in a *tenant* cluster, and two `k8s` components may belong to different
tenant clusters. A hybrid package therefore requires the DR service to fan out to distinct endpoints,
and the manifest had no way to say so — the fan-out had to be hard-coded.

### 6.1 Virtual machine

```yaml
- name: db-primary
  type: vm
  targetRef: vm
  requirements:
    cpu: 8
    memoryGiB: 32
    architecture: x86_64
  consistency:                  # §6.6
    requested: quiesced
  disks:
    - name: root
      role: system
      sizeGiB: 40
      guestIdentity:            # NEW — see §6.7
        uuid: "d28d0cf1-…"
        label: "drimA"
        serial: "root"
    - name: data
      role: data
      sizeGiB: 500
      performance: { minIops: 3000 }
  networks:
    - name: backend
      addresses:
        mode: static-remap      # a REQUEST, not a guarantee — §6.8
        fallback: dhcp          # NEW, required when mode != dhcp
  source:                       # discriminated union on `platform` — §6.9
    platform: openstack
    region: ee-tll-1
    serverId: "9c1e..."
    volumes:
      - { id: "a1b2...", volumeType: ssd, bootable: true }
  restore:
    method: volume-import
    bootOrder: 10
    guestAgent: qemu-ga         # OPTIONAL — absence must not fail level-1 (§8.1)
    guestAdaptation: []         # NEW — §6.10
```

**Layering rule for `source` (unchanged, and validated):** the manifest records platform-level
identity only. Storage-backend specifics — driver, pool, image name — are *resolved by the DR service
at capture time* and recorded in the per-disk `meta.json`. This was exercised end to end: a Cinder
volume UUID resolves to `volumes/volume-<uuid>` with snapshot `@snapshot-<uuid>`, which is what makes
a backend-native export possible without putting backend facts in the manifest.

### 6.2 Kubernetes workload

```yaml
- name: billing-api
  type: k8s
  targetRef: tenant-cluster
  requirements:
    kubernetesVersion: ">=1.28 <1.35"    # upper bound now expected — see below
    namespaces: ["billing"]
  workloads:
    - { kind: Deployment, name: billing-api, replicas: 3 }
  persistentVolumes:
    - { claim: billing-db-cache, sizeGiB: 20, role: cache, backupMethod: snapshot }
  resourceCapture:
    include: ["Deployment", "Service", "ConfigMap", "Ingress", "PVC", "NetworkPolicy"]
    exclude: ["Secret"]
    clusterScoped:                        # NEW
      include: ["CustomResourceDefinition", "ClusterRole", "ClusterRoleBinding"]
      onConflict: fail                    # fail | skip | overwrite
    stripFields: []                       # ADDITIVE to the normative baseline — §6.3
  restore:
    bootOrder: 20
```

**`clusterScoped` (new).** `v1alpha1`'s capture is namespace-scoped only. Anything non-trivial also
needs CRDs, ClusterRoles and similar; an operator-backed application restored without its CRDs simply
never reconciles, and the manifest had nowhere to say so. This is the largest gap for sources other than the measured KubeVirt target
— an RKE2 cluster typically carries cert-manager, an ingress controller and several operators, all
cluster-scoped. Cluster-scoped restore is **merge** semantics, not create: the target may already hold
a different version of the same CRD, hence `onConflict`.

**`kubernetesVersion` upper bound.** A lower bound alone cannot be satisfied safely: in the
implementation, tenant cluster versions are capped by the newest available node image, not by the
management cluster, so `>=1.28` was unsatisfiable in practice without a ceiling.

### 6.3 Normative `stripFields` baseline (NEW, normative)

Implementations MUST strip the following **before** applying the manifest's own `stripFields`, which
is additive. Every field in this table caused a silent failure in testing.

**All kinds:**

| Field | Failure if retained |
|---|---|
| `metadata.uid`, `metadata.resourceVersion`, `metadata.generation`, `metadata.creationTimestamp` | Rejected or misleading |
| `metadata.managedFields` | Bloat; server-side-apply confusion |
| **`metadata.namespace`** | **`kubectl apply -n <other>` is rejected outright — no namespace remap is possible, which makes §8.2's temporary-namespace validation mode unimplementable** |
| `metadata.ownerReferences` | Dangling UIDs; garbage-collected immediately after restore |
| `metadata.finalizers` | Deletion of a failed restore hangs |
| `status` | Stale |

**`Service`:** `spec.clusterIP`, `spec.clusterIPs`, `spec.ipFamilies`, `spec.ipFamilyPolicy`.

**`PersistentVolumeClaim`:** `spec.volumeName`, **and the binding annotations** —
`pv.kubernetes.io/bind-completed`, `pv.kubernetes.io/bound-by-controller`,
`volume.kubernetes.io/storage-provisioner` (and its `volume.beta.kubernetes.io` alias),
`volume.kubernetes.io/selected-node`.

> Stripping `spec.volumeName` alone is **not** sufficient. With `bind-completed: yes` retained, the
> binding controller believes the claim was already bound, finds no PV, and parks it in **`Lost`** —
> where it stays, with pods `Pending` and nothing explaining why. The provisioner annotations
> additionally name the *source* cluster's CSI driver, contradicting a remapped StorageClass.

**Mandatory exclusions.** Implementations MUST NOT capture auto-generated objects that carry
cluster-specific trust, notably the per-namespace **`kube-root-ca.crt` ConfigMap**, which holds the
*source* cluster's CA bundle. A naive include-list captures it.

### 6.4 Relationships and ordering

```yaml
relationships:
  - from: billing-api
    to: db-primary
    type: depends-on
    startupGate:
      check: tcp                # tcp | http | script | none
      from: dr-service          # NEW: who probes — dr-service | <component>
      target: "db-primary:5432"
      timeoutSeconds: 600
```

**Ordering is the graph, not the number (clarified).** The `depends-on` edges form a DAG and that DAG
is the ordering authority; `restore.bootOrder` breaks ties **within** a dependency level and MUST NOT
override an edge. A cycle among `depends-on` edges is a **manifest validation error** — implementations
MUST reject the manifest before creating any object, and MUST NOT present it as a stalled component.

**A gate blocks (clarified).** A `startupGate` that does not pass within `timeoutSeconds` MUST prevent
the dependent component from being created, and the run MUST terminate with a `precondition-failed`
reason naming the edge. Recording a failed gate while proceeding makes it a metric, not a gate.

**Sizing `timeoutSeconds`.** A gate against a *closed* port resolves in seconds — the target answers
with a refusal. A gate against a *dropped* flow consumes the entire budget. Measured: 15.8 s against a
closed port versus the full budget against a black hole. Because the production failure mode is
usually a drop (a policy, a missing route, an unfinished network), a `timeoutSeconds` calibrated
against a refusing target in a lab will be far too short.

**`from` and `check: none` (new).** A gate assumes the checker can reach the target. In a hybrid
package the two components land in **different clusters** with no guaranteed path — nothing in the
tenant cluster could open a TCP connection to a VM on the management cluster's pod network. The gate
then either silently never runs or fails for the wrong reason. `check: none` with a plain delay is an
honest declaration that the ordering cannot be verified.

### 6.5 Application artifacts

Unchanged from v1alpha1 (`sourceRepos`, `containerImages`, `dependencies`, `buildEnvironment`, `sbom`),
except that artifact encoding follows §4.2.

### 6.6 Consistency (REPLACES the v1alpha1 open question)

`v1alpha1` §14.1 proposed a component-level `consistency: crash | quiesced` flag. As proposed it is
**unfalsifiable**, so v1beta1 requires recording what was *achieved*, not only what was wanted:

```yaml
consistency:
  requested: quiesced           # crash | quiesced
  achieved: crash               # written by the DR service at capture time
  method: independent-snapshots # fs-freeze | vm-poweroff | group-snapshot | independent-snapshots
  skewObservedMs: 4000          # optional, when measurable
```

**Why, with evidence.** A multi-disk VM was captured two ways under one write load, with an
application-level cross-disk invariant (payload fsync'd to disk A, then its checksum fsync'd to disk B):

- Two independent per-volume snapshots, 4 s apart → **torn**: disk B held 47 index entries whose
  payloads did not exist on disk A.
- A Cinder *consistent group snapshot* → clean. **But it is not atomic.** `rbd group list` on the pool
  was empty; the driver had issued two ordinary per-volume snapshots 1 s apart. It was clean only
  because it happened to snapshot B before A, and since the writer always writes A then B, an older B
  can only lag.

> **Consistency was a function of snapshot order versus application write order, not of any atomicity
> guarantee.** A DR service that set `quiesced` because the platform advertises consistency groups
> would be recording a guarantee it does not have.

The only order-independent mechanisms are `fs-freeze` and `vm-poweroff`. Implementations SHOULD prefer
them, and MUST NOT report `achieved: quiesced` for a snapshot-ordering-dependent method.

### 6.7 Disk identity is not preserved (NEW)

> **Normative:** device paths and device order are NOT preserved across restore. A guest that
> references block devices by path will not survive.

Measured: disks captured from OpenStack as `vdb`/`vdc` arrived on the target as `vdc`/`vdd`, because
the target attaches its own cloud-init disk first. In the same boot, `UUID=` mounts succeeded and a
`/dev/vdb1` fstab entry silently did not mount — with `nofail` the guest boots and the filesystem is
simply absent; without it the guest drops to emergency mode.

`disks[].guestIdentity` lets a disk declare the identity it expects in the guest. A target that can
honour it SHOULD (e.g. by setting a virtio serial, yielding `/dev/disk/by-id/...`); a target that
cannot MUST report so in the validation summary.

Implementations SHOULD run a **pre-flight check at capture time**: scan the guest's `/etc/fstab` and
bootloader configuration for device-path references and warn while the source still exists to fix.

### 6.8 Network modes are requests (CHANGED)

`mode: static-remap | dhcp | preserve` are **requests**. A `fallback` is REQUIRED when `mode` is not
`dhcp`, and the DR service MUST report the mode actually achieved in the validation summary.

Silently downgrading `preserve` to `dhcp` and declaring success is worse than saying so. On the
implementation's default VM binding only `dhcp` is honourable; on OpenStack `preserve` is usually
impossible too, since floating IPs and Neutron port bindings do not travel.

### 6.8a Network topology and firewall state (NEW)

`v1alpha1` models network *attachment* — a logical name and an addressing mode — and nothing else. It
has no concept of a security group, a firewall rule, a subnet as captured state, a router or a
floating IP. A faithful restore therefore lands a component under the **target's default security
posture**: unreachable or wide open, with nothing in the manifest or the validation levels to notice.

Components MAY declare captured topology. It is **captured truth**, like `source`, not a request:

```yaml
- name: db-primary
  type: vm
  topology:
    interfaces:
      - name: primary
        network: backend
        macAddress: "fa:16:3e:1c:1a:0f"     # informational: MAC is NOT preserved (§6.7)
        addresses: [{ ip: "10.90.0.150", subnet: backend }]
        portSecurity: true
        securityGroups: [db-tier]
    networks:
      - name: backend
        cidr: "10.90.0.0/24"
        gateway: "10.90.0.1"
        dns: ["8.8.8.8"]
    securityGroups:
      - name: db-tier
        rules:
          - { direction: ingress, protocol: tcp, ports: "22",   remote: "0.0.0.0/0" }
          - { direction: ingress, protocol: tcp, ports: "5432", remoteRef: app-tier }   # PREFER a ref
          - { direction: ingress, protocol: icmp }
          - { direction: egress,  protocol: any,  remote: "0.0.0.0/0" }
```

**`remoteRef` is the important addition.** Measured: a rule allowing tcp/5432 from `10.90.0.0/24`
restored cleanly, was enforced correctly — and **matched nobody**, because on the target that CIDR
addressed only a VIP range and no workload lived there. The service was reachable from its subnet
before and from nothing after, with every status green. A literal CIDR is a *source-environment
coordinate*; it does not survive renumbering. Rules SHOULD therefore reference a peer **group** that
the profile maps, and a DR service MUST report any rule it restored as an unmapped literal CIDR.

Normative requirements:

1. A restore MUST report, per rule, whether it was applied **faithfully**, **degraded** (semantics
   changed — e.g. an unmapped CIDR) or **dropped** (inexpressible on the target).
2. Rules outside TCP/UDP port matching MAY be inexpressible. Measured: ICMP allowed at source was
   blocked after restore — not by policy but because the target's address-recovery mechanism only
   forwards enumerated ports. This MUST be reported as `dropped`, not silently omitted.
3. **Egress MUST be captured** when the source expresses it. An infosystem whose security depends on
   egress restriction is otherwise restored without it.
4. Address recovery, where offered, recovers the **addressable identity**, not the guest's own view.
   Implementations MUST NOT report `preserve` as achieved when only the external address was
   recovered — the guest still sees a different address, so in-guest static configuration,
   certificates with IP SANs and **peer rules keyed on this machine's source address** all break.

### 6.9 `source` is a discriminated union (CHANGED)

`platform` is the discriminator; each platform contributes its own identity block. `v1alpha1`'s
`source` was OpenStack-shaped (`serverId`, Cinder `volumes`), which forced invention when capturing
from anything else.

```yaml
source: { platform: openstack, region: …, serverId: …, volumes: [...] }
source: { platform: kubevirt,  cluster: …, namespace: …, vmName: …, claims: [...] }
source: { platform: kubernetes, cluster: …, namespace: …, storageClass: … }
source: { platform: vmware,    vcenter: …, moref: … }
```

### 6.10 Guest adaptation (NEW)

```yaml
restore:
  guestAdaptation:
    - type: ssh-ca-trust        # target's access plane needs its CA inside the guest
      required: true
    - type: reset-instance-id
      required: false
```

**Why.** DRIM v1alpha1 had no notion of adapting a restored guest to the *target's* access plane. On a
platform whose SSH trust anchor is a per-site CA, a guest imported from elsewhere carries the wrong
trust: the VM boots, the guest agent connects, every health check passes, and **every human login is
rejected**. Any target with a host-side trust anchor (SSH CA, agent enrolment, monitoring endpoint)
has this problem.

A useful measured detail: on KubeVirt the NoCloud `instance-id` is derived from the *new VM*, so a
restored guest with cloud-init and NoCloud in its datasource list **does** re-run cloud-init and picks
up the target's configuration unaided. Guests without cloud-init, or whose datasource list excludes
NoCloud, need explicit adaptation.

---

## 7. Secrets

The hard rules are unchanged:

1. Secret **values** are never stored in the manifest, never captured as package artifacts, never
   written to logs.
2. Secrets baked into VM images/disks are restored implicitly with the snapshot.
3. Provisioning secrets at recovery time is an operator responsibility, guided by
   `metadata.runbook` and surfaced through `WAITING_INPUT`.

### 7.1 `secretsRequired` (NEW)

Names are not secret. `v1alpha1` told the operator to act at `WAITING_INPUT` without telling them
*what* to supply — in testing, the only way to discover the missing item was to read a pod's
`CreateContainerConfigError`.

```yaml
secretsRequired:
  - name: billing-db-password
    kind: k8s-secret
    consumedBy: ["billing-api"]
    description: "Postgres password; rotate on restore"
```

Values in this block are a **validation error**. Declarative delivery sources, in-system vaults and
`WAITING_UNSEAL` remain deferred to v2.

---

## 8. Validation

### 8.1 Check levels

Levels are as in v1alpha1 (`package`, `infrastructure`, `connectivity`, `application`), with three
changes:

1. **Checksums are verified on the artifact, before restore.** A landed volume legitimately does not
   match its artifact hash — importers resize an image to the target volume (measured: a 112 MiB image
   landed as a 1 GiB file). An implementation that checks the restored volume will conclude the package
   is corrupt.
2. **…and SHOULD also be verified after landing, where the target allows.** A truncated *raw* import
   has no integrity check at all and lands silently corrupt; compressed formats fail loudly only
   because they validate.
3. **A `guest-agent` check MUST NOT fail a component whose `restore.guestAgent` is unset.**

### 8.2 Application-level invariants (STRENGTHENED)

> **Normative:** level 3 MUST include at least one check that would detect a torn or partial capture.

A restored VM that boots, and a Deployment that reaches `Ready`, prove nothing about data integrity.
In testing, a torn multi-disk capture produced a VM that booted cleanly, mounted both filesystems and
passed every infrastructure check — the tear was invisible until a cross-disk application invariant
was evaluated. Phase checks are necessary and radically insufficient.

### 8.2a Reachability and non-reachability (NEW)

Level 2 MUST, where the manifest declares `topology.securityGroups`, assert **both** that permitted
flows work **and that non-permitted flows do not**. A restore that silently opened a port passes every
other check in this specification.

Measured: a probe of the recovered address found tcp/22 and tcp/80 reachable, as intended. The
corresponding **negative** probes (tcp/3306, tcp/5432) were **inconclusive** — the in-guest listeners
had silently failed to start, and from outside a closed port is indistinguishable from a denied one.

That inconclusiveness is itself an argument for this section, and adds a requirement to it: a negative
assertion is evidence only if the positive case is independently known to work. Implementations MUST
establish that a target is listening before asserting that a flow to it is denied, and MUST report an
unestablished negative as `inconclusive` rather than `passed`. A separate controlled run — identical
probe, identical target, varying only the policy — did show an isolation policy blocking as declared,
and that A/B is the shape a level-2 negative check has to take to mean anything.

### 8.3 Launch modes

Unchanged (`validation` with `isolation`, `ttlSeconds`, stubs, scale/sizing overrides; `recovery`
with `from-profile` addressing and manual `dnsCutover`), with three additions.

**Namespace remap.** Validation mode requires one, which is only possible because §6.3 now strips
`metadata.namespace`.

**Teardown is `finally` semantics (new).** A validation run MUST tear down its environment on **every**
exit path, including a failed gate, a failed check, and an aborted run. `ttlSeconds` is a backstop for
the orchestrator itself dying, **not** the normal exit path. Cleanup conditional on success leaks
precisely on the failure path — the one where an operator is already occupied with the failure.

**Stubs are a contract obligation (new).** `network.stubs` substitutes an `external` component. The
spec says nothing about what a stub must *do*: a stub that accepts a TCP connection satisfies a level-2
`tcp` check trivially, but an `external` declaring `contract: {protocol: smtp}` is not exercised by
that at all. Where a level-2 check for a stubbed external is stronger than `tcp`, the stub MUST satisfy
the declared protocol or the check MUST be reported `skipped`, never `passed`.

### 8.4 Validating synthetic fulls (NEW)

Where `capture.mode` is `synthetic-full`, `backupPolicy.validateEvery` MUST additionally verify that a
materialised artifact matches what a true full capture produces. A drifted synthetic full still
matches its own `index.json` and is otherwise undetectable.

---

## 9. Controller ↔ DR Service Protocol

Transport, command and event shapes are unchanged from v1alpha1 (STOMP for signalling, REST as source
of truth; `accepted` / `started` / `state-changed` / `progress` / `package-stored` /
`validation-summary` / `completed` / `failed` / `aborted`; `protocolVersion` mandatory).

Six additions:

- `failed` / `aborted` carry an enumerated **cause** with references to manifest names and an opaque incident reference (§9.7).
- Operation **gates** (§9.6): `spec.gates` in the manifest for `recover`, `validate` and `failback`,
  placed between named steps or before a boot level, and a live `gates` section in each of those
  commands that tells a waiting DR service when a gate has cleared.
- A **`failback`** operation that returns a recovered system to its primary target (§9.8).
- `validation-summary` gains, per check, the **mode achieved** where a request/achieved distinction
  exists (§6.6, §6.8) — verdicts only, no internals.
- `package-stored` gains `capture: {mode, method, basedOnRevision}` (§4.6).
- `failed.reasonCode` gains `base-unavailable` — an incremental capture whose base could not be
  obtained and which did not fall back (§4.5(2)).

The §9.5 information boundary is unchanged and remains a hard rule: only status, coarse progress,
generic stage names, package metadata, per-check verdicts and enumerated reason codes cross to the controller.

### 9.6 Operation gates (NEW)

An operation that must stop for people — a release approved by N distinct people, key custodians
confirming their shares, an operator step — declares those stops as **gates**, not as free text.
`metadata.runbook` is rendered from them for humans; the DR service acts on the structure. Gates
apply to the three operations that restore something: `recover`, `validate` and `failback` (§9.8).
`backup` has none.

```yaml
spec:
  gates:
    - id: 3f2a…            # stable, [a-z0-9-]
      operation: recover   # recover | validate | failback
      position: before-transfer
      kind: approval       # approval | secret | manual
      title: Cross-border release
      approvalsRequired: 2
      timeoutSeconds: 86400
    - id: 9c1d…
      operation: recover
      position: before-level
      level: 2             # stop before boot level 2
      kind: secret
      title: Unseal the vault
      secrets: [vault-unseal]       # names from secretsRequired — never values
      confirmationsRequired: 3
    - id: 41aa…
      operation: validate
      position: before-teardown
      kind: manual
      title: Inspect the clone
      timeoutSeconds: 3600
```

**Positions.** Each operation is a fixed sequence of steps, and a gate stops it at one of the points
between them:

| Position | `recover` | `validate` | `failback` | Stops |
|---|---|---|---|---|
| `before-freeze` | — | — | ✓ | before writes stop at the DR site |
| `before-transfer` | ✓ | ✓ | ✓ | before the package (or the delta) is moved |
| `after-restore` | ✓ | ✓ | ✓ | volumes restored, nothing booted |
| `before-level` + `level` | ✓ | ✓ | ✓ | before boot level `level` (below) |
| `before-applications` | ✓ | ✓ | ✓ | between the infrastructure and the applications (below) |
| `before-checks` | ✓ | ✓ | ✓ | everything booted, before the application checks |
| `before-switchover` | — | — | ✓ | before traffic moves back to the primary |
| `before-handover` | ✓ | — | ✓ | before the operation completes and hands over |
| `before-teardown` | — | ✓ | — | before the validation clone is deleted |
| `before-decommission` | — | — | ✓ | before the DR site's copy is deleted |

A gate at a position its operation does not have is a **manifest validation error**.

**Boot levels.** The dependency DAG of §6 orders the boot: level 1 holds the components that depend on
nothing, level *n* those whose deepest `depends-on` chain is *n − 1* long; `restore.bootOrder` only
breaks ties within a level. A `before-level` gate with `level: n` stops the operation after every
component of levels 1 … *n − 1* has booted and passed its startup gates, and before any of level *n*
is created. `level` is an integer ≥ 2 (a gate before level 1 is `after-restore`). The levels are
those of the manifest the operation runs, which is frozen at request time; a controller SHOULD warn
when a gate's level does not exist in it, and a DR service MUST then stop at the gate after the
last level, before `before-checks`, rather than skip it.

**Where `before-applications` falls.** Components declare a `role` (`web`, `application`,
`database`, `storage`, `access`, `infrastructure`, `other`). The operation boots, in dependency
order, first every component that is not `web` or `application` and whose dependency closure
contains none; then it stops at the `before-applications` gates; then it boots the `web` and
`application` components and everything that depends on them. A vault to unseal or a database to
check before applications connect to it is the case this serves. A manifest without roles places
these gates at `before-checks`, and an implementation SHOULD say so when it does. Where both
`before-level` and `before-applications` gates fall between the same two components, the
`before-level` gates come first.

The two can contradict each other: a `web` or `application` component at level 1 and a component
the applications do not need at level 2 cannot both boot before the `before-applications` gates
and after a `before-level: 2` gate. Boot levels win the boot order. When honoring them would boot
a component the applications do not need after the first `web` or `application` component, and the
operation has `before-applications` gates, the manifest cannot be run as written: the DR service
MUST refuse it before creating anything, with `precondition-failed` and cause
`unsupported-operation` naming the `before-applications` gate, and a controller SHOULD report the
conflict when the gates are edited.

Several gates at one position run in the order they are listed: the second waits until the first
has cleared.

**Flow.** On reaching a gate the DR service posts `state-changed` to `WAITING_INPUT` with
`instructionsRef: manifest:gates/<id>` and stops. The controller records approvals and confirmations
(who, when — never secret values: custodians act on the target and confirm) and, once the gate's
requirement is met, reports it in the command it serves for that operation:

```json
"gates": [{"id": "3f2a…", "position": "before-transfer", "kind": "approval",
           "state": "cleared", "clearedAt": "2026-11-25T04:12:00Z"},
          {"id": "9c1d…", "position": "before-level", "level": 2, "kind": "secret",
           "state": "pending"}]
```

The command lists only the gates of its own operation. `state` is `pending`, `cleared` or
`timed-out`. A DR service waiting at a gate re-reads the command (REST is the source of truth; a
STOMP poke MAY announce the change), and on `cleared` posts `state-changed` to `RUNNING` and
continues. On `timed-out` the controller has already failed the operation with `input-timeout`; the
DR service stops and tears down as for an abort. A DR service that cannot stop at a position the
manifest uses MUST refuse the operation before creating anything, with `precondition-failed` and
cause `unsupported-operation`, rather than run past the gate.

Rules: an approval gate needs distinct people, and the person who requested the operation never
counts; a secret gate counts confirmations per secret name; gates are fixed in the operation's
manifest when the operation is requested, so editing a policy's gates never changes a running
operation. Implementations MUST NOT carry secret values in events, commands or the manifest.

**Compatibility.** An earlier draft of this section placed recovery gates under
`spec.recovery.gates`, without `operation`, at four positions. A validator SHOULD accept that form
as `spec.gates` with `operation: recover`; a writer MUST emit `spec.gates`.

### 9.7 Failure causes (NEW)

A `failed` event names a `reasonCode` from §9's fixed list, and nothing else
says why. An operator watching the controller sees only a status. This
section adds an **enumerated cause**, references to names the manifest
already carries, and an opaque **incident** reference. All of it stays inside
the §9.5 boundary: no free text, no ids, no addresses, no host names, no
exception text.

#### Event shape

`failed` and `aborted` events MAY carry, in their `detail` object:

```json
{"event": "failed", "reasonCode": "precondition-failed",
 "detail": {"cause": "target-not-configured", "profile": "lab-dr-tenant",
            "incident": "a12c8152-0007"}}
```

- `cause`: one of the causes below; REQUIRED when `detail` is present
- `component`: a component name from the manifest
- `artifact`: a package path (`snapshots/vm/db-1/disk-0`, `index.json`, `manifest.yaml`)
- `gate`: a recovery gate id (§9.6), or, for a startup gate, the name of its target component
- `profile`: a target profile name (§10)
- `resource`: `compute`, `volume`, `image`, `network`, `store` or `quota`
- `limit`: the quota hit: `instances`, `cores`, `ram`, `volumes`, `gigabytes`, `snapshots`, `ports`,
  `networks`, `subnets`, `routers`, `floating-ips`, `security-groups`, `security-group-rules`,
  `key-pairs`
- `incident`: `<first 8 characters of the task id>-<4-digit counter>`

A controller MUST drop any other key, and any value that is not a manifest
name, package path, gate id, profile name or enumerated value. A DR service
MUST NOT put exception text in an event. It SHOULD log the full error, with
its traceback, under the incident reference, so that an operator holding
the reference can find it in the DR service's own log.

#### Causes

A cause belongs to exactly one reason code.

### `precondition-failed`

- `target-not-configured`: no recovery or validation target for this profile or operation; a mapped
  network unusable. References: `profile`, `resource`.
- `project-not-allowed`: a server or volume outside the DR service's allowed projects, or a target
  scoped elsewhere. References: `component`, `resource`.
- `store-mismatch`: the command names another bucket or endpoint than the configured store.
  References: `resource: store`.
- `store-not-configured`: no credentials or endpoint for the command's store. References: `resource:
  store`.
- `profile-missing`: a recover command names no profile
- `signing-key-missing`: no usable signing key for evidence the operation must sign
- `schema-invalid`: the command's manifest or parameters are malformed (no VM, gates malformed, a
  bad revision name). References: `component`.
- `dependency-cycle`: the `depends-on` edges form a cycle (§6.4)
- `unsupported-operation`: the DR service cannot perform this operation
- `startup-gate-refused`: a startup gate that cannot be honoured: a `script` check, no target, a
  target that does not boot first. References: `component` (dependent), `gate` (target).
- `startup-gate-failed`: a startup gate did not pass within `timeoutSeconds` (§6.4 requires
  `precondition-failed`). References: `component` (dependent), `gate` (target).
- `probe-image-unusable`: the probe image is missing, ambiguous, foreign or inactive; or none is
  configured. References: `resource: image`.
- `flavor-unavailable`: no flavor on the target meets a component's requirements. References:
  `resource: compute`.
- `package-missing`: the store holds no (complete) package of the named revision

### `validation-failed`

- `index-mismatch`: `index.json` does not match the expected checksum, or names a path outside the
  package. References: `artifact: index.json`.
- `index-identity-mismatch`: `index.json` is of another infosystem or revision. References:
  `artifact: index.json`.
- `artifact-mismatch`: an artifact's size or SHA-256 (compressed or raw) differs from the index.
  References: `artifact`.
- `artifact-missing`: an artifact the index or manifest names is not in the store. References:
  `artifact`.
- `manifest-invalid`: the package's manifest is missing or unusable. References: `artifact:
  manifest.yaml`.

### `storage-error`

- `store-unreachable`: the store cannot be reached, or fails a read. References: `resource: store`.
- `store-denied`: the store refuses the credentials. References: `resource: store`.
- `object-missing`: an object the operation reads is not there. References: `resource: store`.
- `upload-failed`: writing the package failed. References: `resource: store`.

### `input-timeout`

- `gate-timed-out`: the DR service gave up waiting at a recovery gate; the controller normally fails
  the operation itself first (§9.6). References: `gate`.

### `internal-error`

- `cloud-api-error`: a cloud API call failed, or a resource went to an error state. References:
  `resource`, `component`.
- `quota-exceeded`: the target's quota refused a resource. References: `resource`, `limit`.
- `boot-timeout`: a server did not become active in time. References: `component`.
- `boot-failed`: a server's console shows a failed boot. References: `component`.
- `guest-unreachable`: the guest or probe needed for a check could not be reached. References:
  `component`, `gate`.
- `image-upload-failed`: streaming a disk into the image service kept breaking off. References:
  `component`, `artifact`.
- `unexpected`: anything else; the incident leads to the log

### `aborted` (on the `aborted` event)

- `abort-requested`: the controller asked the operation to stop
- `interrupted`: the DR service restarted or was signalled mid-operation
- `operator-abort`: an operator stopped an offline (break-glass) run

---

### 9.8 Failback (NEW)

`failback` returns a system that runs at a DR site after a `recover` to its primary target, carrying
what changed while it ran there. It is the reverse of a recovery plus a switch, and it runs these
steps in order, each a point a gate can stop at (§9.6):

1. **freeze** — writes stop at the DR site: the DR service quiesces the components (stops services
   or sets them read-only, per the components' `restore.quiesce` hooks, else it stops the VMs);
2. **capture** — a final package is captured from the DR site, incremental against the revision the
   recovery restored where the platform allows (§4.5), and stored like any backup
   (`package-stored`, with `capture.basedOnRevision`);
3. **transfer** and **restore** to the **return target**, the profile named by the command's
   `returnProfile` (normally the profile the system was backed up from);
4. **boot** by level at the return target, with startup gates, then the application checks (§8);
5. **switchover** — traffic moves to the return target. What moves it (DNS, a load balancer, a
   floating address) is the profile's `switchover` hook; with none the step is the
   `before-switchover` gate itself, done by people;
6. **decommission** — the DR site's copy is deleted, unless the command sets `keepDrCopy: true`.

The command names the running copy with `profile` (the DR profile it was recovered into) and the
recovery it came from with `recoveryRef`; `revision` is absent, since the package is captured during
the operation. Until switchover the DR site's copy is left frozen, not deleted: a failure before
switchover MUST thaw it (undo step 1) and tear down what was created at the return target, so the
system keeps running where it was. After switchover a failure MUST NOT thaw the DR copy; the DR
service reports `failed` and leaves both copies for people to resolve.

A DR service that does not implement `failback` answers it with `failed`, `precondition-failed`,
cause `unsupported-operation`.

## 10. Target Environment Profiles

A profile maps abstract requirements onto a concrete environment. `platform` is now a **map of landing
zones** rather than a fixed pair, keyed by the names components reference via `targetRef` (§6.0).

```yaml
profiles:
  - name: dr-site-frankfurt
    platform:
      vm:                        # landing zone "vm"
        provider: openstack
        region: eu-fra-1
        flavorMapping:
          - match: { cpu: 8, memoryGiB: 32 }
            flavor: m2.2xlarge
          - matchAtLeast: { cpu: 4, memoryGiB: 8 }   # NEW: nearest-fit
            flavor: m2.large
        storage:
          data: { volumeType: ssd-3000iops }
          system: { volumeType: standard }
      tenant-cluster:            # landing zone "tenant-cluster"
        provider: kubernetes
        kubeconfigRef: controller-api
        storageClass: rbd-ssd
        provisioning:            # NEW: the zone may not exist yet
          onMissing: create
          readyCondition: "Cluster.status.phase == Provisioned"
    networks:
      backend: { subnet: "10.42.0.0/24" }
    externals:
      smtp-relay: { endpoint: "smtp.dr.example.com:587" }
    s3:
      endpoint: "https://s3.eu-fra-1.example.com"
      deliveryMode: presigned-url    # NEW — see below
```

**`matchAtLeast` (new).** Exact `match` cannot be satisfied by a finite flavor catalog. In testing the
target's catalog topped out well below the spec's own worked example, so a faithful restore stalled at
`WAITING_INPUT` — correct behaviour, bad experience.

**`provisioning` (new).** A landing zone may have to be created before restore, which makes ordering a
property of the profile, not only of `relationships`.

**`deliveryMode: presigned-url` (new, RECOMMENDED).** An `s3://` source requires credentials in the
*restore target's* namespace, where the tenant can read them. A presigned URL puts nothing there.
Validated end to end. The signature covers the `Host` header, so the URL must be signed for the
endpoint the *importer* will use, not the one the operator can reach.

Resolution rule unchanged: profile → manifest `default` → `WAITING_INPUT` if mandatory and absent.

### 10.5 Target capability descriptors (NEW)

A profile says *where* to restore. It does not say **what that place can actually honour**, and a
manifest field the target cannot express is the dominant failure mode in this specification: not a
crash, but a restore that succeeds while quietly doing less than was asked. An ICMP rule that no
longer exists. A CIDR rule that matches nobody. A device path that moved. A `quiesced` consistency
nobody achieved. Every one of those was discovered *after* a restore, and every one is statically
knowable beforehand.

Targets therefore **SHOULD** publish a **capability descriptor**
(`drim.capability/v1`, `kind: TargetDescriptor`), and a DR service **SHOULD** produce a pre-flight
report from `(manifest × descriptor)` before accepting an infosystem for protection.

**Capabilities are per-deployment, not per-platform.** A table of "OpenStack supports X" in the DR
service is wrong on arrival, and measurement says so: one KubeVirt/Ceph deployment is CephFS-only while
another does RBD and CephFS; RHOSP's `consistent_group_snapshot_enabled` is a *per-volume-type*
setting; a nested hypervisor blocks enforcement features real hardware allows. The descriptor is
published by the target, the way a CSI driver answers `ControllerGetCapabilities`.

**Claim vocabulary is the §8.5 restore-report vocabulary**, deliberately:

| value | meaning |
|---|---|
| `faithful` | honoured as declared |
| `degraded` | accepted, semantics changed — the CIDR case |
| `dropped` | inexpressible on this target; the manifest asks and nothing happens |
| `unsupported` | the target refuses. The **only** blocking value |

Reusing it lets `intended → predicted → achieved` be diffed. A field predicted `faithful` that comes
back `degraded` is a target bug; `dropped` at both ends is a known and accepted limitation.

**A claim MUST carry `status: verified | declared`.** `verified` means a conformance run exercised
it. This is not bookkeeping: a descriptor of confident, untested claims manufactures precisely the
false assurance the report exists to remove, and is worse than no report at all. Reports MUST render
the distinction, and a missing claim MUST be reported `unknown` — never treated as a pass.

**Throughput is part of the descriptor**, because the cheapest useful check is arithmetic. Measured:
the same 560 GiB manifest declaring `rto: 8h` lands at **~2.9 h** against a target publishing
59 MB/s and **~8.8 h** against one publishing the 19.1 MB/s of a Cinder/Glance export path — the
second cannot meet its own RTO before a single guest has booted. Neither the manifest nor the profile
contains enough information to notice that; the two numbers together do.

A reference implementation (`drimcheck.py`) and two descriptors built from measured runs accompany
this specification.

---

## 11. Recommendations

1. **RPO/RTO as metadata** — a controller can alert when the age of the last valid backup exceeds RPO.
2. **Drift report** on every backup, compared against the previous manifest.
3. **Manifest signature** (`manifest.sig`).
4. **Runbook section** — now a first-class `metadata.runbook`, shown at `WAITING_INPUT`.
5. **Validation test schedule** — `backupPolicy.validateEvery: 7d`. "A backup that has never been
   restored is not a backup."
6. **Licenses and activations** — `licenseRebindRequired: true`.
7. **Clocks and TLS** — NTP check at level 1.
8. **Storage lifecycle** — pair retention with S3 lifecycle rules; this remains the answer to storage
   cost, in preference to delta chains (§4.4).
9. **Prefer a backend-native, sparse-aware export where the DR service can reach the storage layer**
   (§4.4). Measured: 23× faster than the platform's API export path for the same standalone artifact.
   The cost is blast radius — such credentials typically read *every* tenant's volumes — so this is a
   per-site decision, not a default.
10. **Capture from a snapshot, never a live volume**, and record the snapshot identity in
    `disk-N.meta.json`.

---

## 12. `backupPolicy`

```yaml
backupPolicy:
  schedule: "0 */4 * * *"
  retention: { hourly: 6, daily: 14, weekly: 8 }
  validateEvery: 7d
  encryption: { mode: sse-kms, keyRef: "kms://dr-packages" }
  immutability: { objectLockDays: 14 }
  chain:                        # NEW — capture policy, not archive layout
    mode: synthetic-full        # full | synthetic-full
    fullEvery: 7d               # drift reset; REQUIRED when mode != full
    maxChainLength: 14
```

---

## 13. JSON Schema

Maintained alongside the DR service code; skeleton in
[`schema/drim-v1beta1.schema.json`](schema/drim-v1beta1.schema.json).

---

## 14. Open questions for the next iteration

Carried forward or newly opened. Questions **closed** by this revision are listed in
[changes-from-v1alpha1.md](changes-from-v1alpha1.md).

1. **Backup method for K8s PVs not on CEPH** — filesystem archive vs CSI VolumeSnapshot export.
2. **Formalisation of a stub catalog** for validation mode.
3. **DR service multi-tenancy** — one service for all infosystems, or per-organisation isolation.
4. **Relation to TOSCA** — whether to provide a DRIM → TOSCA export.
5. **Registry mirroring depth** for `dependencies.capture: registry-mirror`.
6. **PREMIS-style preservation-event metadata** for formal digital-preservation obligations.
7. **NEW — Portable delta application.** Synthetic full keeps deltas on the DR side because no
   portable delta encoding exists. If a storage-agnostic changed-block format became consumable by
   targets, archive-side incremental could be revisited — this is the only thing standing between
   DRIM and true incremental-forever.
8. **NEW — Cluster-scoped restore conflict semantics.** `onConflict` is declared but its behaviour for
   partially-overlapping CRD versions is unspecified.
9. **NEW — Key delivery to ephemeral validation environments.** §8.2 validation runs in a throwaway
   environment that must decrypt the package; §7 defers secret delivery to v2, leaving this manual.
10. **NEW — Quantifying tear width.** The consistency probe detected tearing reliably but its
    skew arithmetic was not internally consistent; a fixed-width sequence probe is needed before a
    tear width can be quoted as a number.
