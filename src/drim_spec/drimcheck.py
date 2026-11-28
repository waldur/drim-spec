"""drimcheck — validate a DRIM manifest against a specific target's capability descriptor.

Three tiers, and they answer different questions:

  1. schema     — is the manifest well-formed?               (target-independent)
  2. semantic   — is it internally coherent?                  (target-independent)
  3. capability — what can THIS target actually honour?       (manifest x descriptor)

Tier 3 is the point. Almost every expensive finding in the lab validation effort was not a crash
but a SILENT DEGRADATION: the restore succeeded and quietly did less than the manifest asked for —
an ICMP rule that no longer exists, a CIDR rule that matches nobody, a device path that moved, a
`quiesced` consistency nobody achieved. A pre-flight report converts each of those from a discovery
made during an outage into a sentence read at onboarding time.

Verdict vocabulary is the one already used for post-restore reporting in §8.5, so that
intended -> predicted -> achieved can be diffed. A field predicted `faithful` that comes back
`degraded` is a target bug; `dropped` in both is a known and accepted limitation.

Pure function: no network, no cluster access. Everything it knows comes from the two input files.
"""

import argparse
import json
import pathlib
import re
import sys

import yaml

from drim_spec import schema_path

SUPPORT_ORDER = ["faithful", "degraded", "dropped", "unsupported", "unknown"]
ICON = {
    "faithful": "ok  ",
    "degraded": "WARN",
    "dropped": "DROP",
    "unsupported": "FAIL",
    "unknown": "??  ",
}


class Report:
    def __init__(self):
        self.rows = []

    def add(self, area, item, support, why, status="verified", evidence=None):
        self.rows.append(
            {
                "area": area,
                "item": item,
                "support": support,
                "why": why,
                "status": status,
                "evidence": evidence,
            }
        )

    @property
    def blocking(self):
        return [r for r in self.rows if r["support"] == "unsupported"]

    @property
    def worst(self):
        return max((SUPPORT_ORDER.index(r["support"]) for r in self.rows), default=0)


def claim(caps, path, default_support="unknown"):
    """Look a capability up by dotted path. A missing claim is `unknown`, never a pass."""
    node = caps
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return {
                "support": default_support,
                "status": "declared",
                "note": f"the descriptor says nothing about `{path}`",
            }
        node = node[part]
    return (
        node
        if isinstance(node, dict) and "support" in node
        else {"support": default_support, "status": "declared", "note": f"`{path}` is not a claim"}
    )


def emit(rep, area, item, c, extra=""):
    note = c.get("note", "")
    why = (extra + (" " if extra and note else "") + note).strip() or "as declared"
    rep.add(area, item, c["support"], why, c.get("status", "declared"), c.get("evidence"))


# ---------------------------------------------------------------- tier 2: semantic


def check_semantics(spec, rep):
    names = {c["name"] for c in spec.get("components", [])}
    by_name = {c["name"]: c for c in spec.get("components", [])}

    for r in spec.get("relationships", []):
        for end in ("from", "to"):
            if r.get(end) not in names:
                rep.add(
                    "manifest",
                    f"relationships[].{end}={r.get(end)}",
                    "unsupported",
                    "names a component that does not exist",
                )

    # cycle detection over depends-on — §6.4 makes this a manifest error, not a hang
    edges = {n: set() for n in names}
    for r in spec.get("relationships", []):
        if r.get("type") == "depends-on" and r.get("from") in names and r.get("to") in names:
            edges[r["from"]].add(r["to"])
    ready, guard = set(), 0
    while len(ready) < len(names) and guard <= len(names):
        guard += 1
        for n in names - ready:
            if edges[n] <= ready:
                ready.add(n)
    if len(ready) < len(names):
        rep.add(
            "manifest",
            "relationships",
            "unsupported",
            f"cycle among {sorted(names - ready)} — §6.4 requires this be rejected before any "
            f"object is created, not presented as a stalled component",
        )

    # the hole that let a one-character typo report PASSED with zero checks executed
    declared_checks = 0
    for lvl in spec.get("validation", {}).get("levels", []):
        if lvl.get("name") not in ("package", "infrastructure", "connectivity", "application"):
            rep.add(
                "manifest",
                f"validation level `{lvl.get('name')}`",
                "unsupported",
                "not a known level name; an orchestrator filtering on the name will silently "
                "skip every check inside it and still report PASSED (measured)",
            )
        for c in lvl.get("checks", []):
            declared_checks += 1
            tgt = c.get("target", "")
            base = tgt.split(":")[0] if tgt else ""
            if base and base not in names:
                rep.add(
                    "manifest",
                    f"check {c.get('type')} target={tgt}",
                    "unsupported",
                    "target does not resolve to any declared component",
                )
            if c.get("from") and c["from"] not in names and c["from"] != "dr-service":
                rep.add(
                    "manifest",
                    f"check {c.get('type')} from={c['from']}",
                    "unsupported",
                    "`from` is neither a component nor dr-service",
                )
            if c.get("expect") == "blocked":
                rep.add(
                    "validation",
                    f"negative assertion on {tgt}",
                    "degraded",
                    "§8.2a: a `blocked` assertion is evidence only if the target is "
                    "independently known to be listening; otherwise report it inconclusive",
                )

    if declared_checks == 0:
        rep.add("validation", "checks", "unsupported", "no checks declared at all")
    else:
        rep.add(
            "validation",
            "check census",
            "faithful",
            f"{declared_checks} checks declared; the report MUST state how many EXECUTED — "
            f"a verdict from zero executed checks is indistinguishable from one from all of them",
        )

    for comp in spec.get("components", []):
        if comp.get("type") == "vm":
            for d in comp.get("disks", []):
                if not d.get("guestIdentity"):
                    rep.add(
                        "disks",
                        f"{comp['name']}.{d['name']}",
                        "degraded",
                        "no guestIdentity declared, and device paths do not survive restore on "
                        "any measured target — a /dev/vdX reference in the guest will move",
                    )
    return by_name


# ---------------------------------------------------------------- tier 3: capability


def check_capabilities(spec, desc, rep):
    caps = desc.get("capabilities", {})
    zones = desc.get("landingZones", {})
    by_name = {c["name"]: c for c in spec.get("components", [])}

    for comp in spec.get("components", []):
        ctype, cname = comp.get("type"), comp["name"]
        if ctype == "external":
            continue
        zone = comp.get("targetRef", ctype)
        z = zones.get(zone)
        if z is None:
            rep.add(
                "landing",
                f"{cname} -> {zone}",
                "unsupported",
                f"this target publishes no landing zone `{zone}` (has: {sorted(zones)})",
            )
            continue
        if ctype not in z.get("accepts", []):
            rep.add(
                "landing",
                f"{cname} -> {zone}",
                "unsupported",
                f"zone `{zone}` accepts {z.get('accepts')}, not `{ctype}`",
            )

        if ctype == "k8s":
            want = comp.get("requirements", {}).get("kubernetesVersion")
            have = claim(caps, "kubernetes.version").get("values", [])
            if want and have and not version_satisfies(have[0], want):
                rep.add(
                    "kubernetes",
                    f"{cname} version",
                    "unsupported",
                    f"requires `{want}`; target runs {have[0]}",
                )
            rc = comp.get("resourceCapture", {})
            if rc.get("clusterScoped"):
                emit(
                    rep,
                    "kubernetes",
                    f"{cname} cluster-scoped capture",
                    claim(caps, "kubernetes.clusterScopedRestore"),
                )
            src_sc = comp.get("source", {}).get("storageClass")
            if src_sc:
                emit(
                    rep,
                    "storage",
                    f"{cname} StorageClass remap ({src_sc})",
                    claim(caps, "storage.storageClassRemap"),
                )

        if ctype == "vm":
            for d in comp.get("disks", []):
                if d.get("guestIdentity"):
                    have = claim(caps, "disks.guestIdentity")
                    unmet = [
                        k
                        for k in d["guestIdentity"]
                        if k not in have.get("values", []) and k not in ("uuid", "label")
                    ]
                    if unmet:
                        rep.add(
                            "disks",
                            f"{cname}.{d['name']} guestIdentity {unmet}",
                            "dropped",
                            f"target honours {have.get('values')} only",
                        )
                    else:
                        emit(rep, "disks", f"{cname}.{d['name']} guestIdentity", have)
            emit(rep, "disks", f"{cname} device paths", claim(caps, "disks.devicePathStable"))

            want = (comp.get("consistency") or {}).get("requested")
            if want == "quiesced":
                methods = {m: claim(caps, f"consistency.{m}") for m in ("fs-freeze", "vm-poweroff")}
                usable = [m for m, c in methods.items() if c["support"] == "faithful"]
                if usable:
                    rep.add(
                        "consistency",
                        f"{cname} requested=quiesced",
                        "faithful",
                        f"achievable via {usable} — the only order-INDEPENDENT methods",
                    )
                else:
                    rep.add(
                        "consistency",
                        f"{cname} requested=quiesced",
                        "unsupported",
                        "no order-independent method available; snapshot-based capture is "
                        "order-dependent and MUST NOT be reported as achieved=quiesced",
                    )

            for n in comp.get("networks", []):
                mode = (n.get("addresses") or {}).get("mode")
                if mode in ("static-remap", "preserve"):
                    emit(
                        rep,
                        "network",
                        f"{cname}/{n['name']} address recovery",
                        claim(caps, "network.addressRecovery"),
                    )
                    emit(
                        rep,
                        "network",
                        f"{cname}/{n['name']} guest self-view",
                        claim(caps, "network.selfAddress"),
                    )

            for a in comp.get("restore", {}).get("guestAdaptation", []):
                c = claim(caps, f"guestAdaptation.{a['type']}")
                if c["support"] in ("unsupported", "unknown") and a.get("required"):
                    rep.add(
                        "guestAdaptation",
                        f"{cname} {a['type']}",
                        "unsupported",
                        "declared required:true and this target cannot perform it",
                    )
                else:
                    emit(rep, "guestAdaptation", f"{cname} {a['type']}", c)

    # security-group topology is target-wide, not per component
    if any("topology" in c or c.get("networks") for c in spec.get("components", [])):
        for kind in ("portAllow", "portDeny", "cidrScoped", "icmp", "egressRules"):
            emit(
                rep,
                "network",
                f"security groups: {kind}",
                claim(caps, f"network.securityGroups.{kind}"),
            )

    # startup gates — the cross-zone case is a reachability question over declared zones
    for r in spec.get("relationships", []):
        g = r.get("startupGate")
        if not g or g.get("check") == "none":
            continue
        a, b = by_name.get(r["from"], {}), by_name.get(r["to"], {})
        za = a.get("targetRef", a.get("type"))
        zb = b.get("targetRef", b.get("type"))
        prober = g.get("from", "dr-service")
        reach = zones.get(zb, {}).get("reachableFrom", [])
        src_zone = (
            prober
            if prober == "dr-service"
            else by_name.get(prober, {}).get("targetRef", by_name.get(prober, {}).get("type"))
        )
        if src_zone not in reach:
            rep.add(
                "orchestration",
                f"gate {r['from']}->{r['to']}",
                "dropped",
                f"`from: {prober}` sits in `{src_zone}` and zone `{zb}` declares no path from "
                f"it — the gate cannot be executed. Declare `check: none` with a delay, which "
                f"is at least an honest statement that ordering is unverified",
            )
        elif za == zb:
            emit(
                rep,
                "orchestration",
                f"gate {r['from']}->{r['to']}",
                claim(caps, "orchestration.startupGateIntraZone"),
            )
        else:
            emit(
                rep,
                "orchestration",
                f"gate {r['from']}->{r['to']}",
                claim(caps, "orchestration.startupGateCrossZone"),
            )

    # stubs vs the contracts they stand in for
    stubs = spec.get("launchModes", {}).get("validation", {}).get("network", {}).get("stubs", [])
    stubbed = {s["component"] for s in stubs} if stubs else set()
    for comp in spec.get("components", []):
        if comp.get("type") != "external":
            continue
        proto = (comp.get("contract") or {}).get("protocol")
        if comp["name"] in stubbed or not stubs:
            c = claim(caps, "orchestration.stubProtocols")
            if proto and proto not in c.get("values", []):
                rep.add(
                    "orchestration",
                    f"stub for {comp['name']} ({proto})",
                    "degraded",
                    f"target stubs speak {c.get('values')}; a `{proto}` contract is not "
                    f"exercised. A level-2 check stronger than tcp must report skipped",
                )

    # transport + codec
    s3 = next((p.get("s3") for p in spec.get("profiles", []) if p.get("s3")), None)
    if s3:
        emit(rep, "transport", "s3", claim(caps, "transport.s3"))
        if s3.get("deliveryMode", "presigned-url") == "presigned-url":
            emit(rep, "transport", "presigned URLs", claim(caps, "transport.presignedUrl"))
    for codec in codecs_in_use(spec):
        emit(rep, "codecs", codec, claim(caps, f"codecs.{codec}"))

    if (
        spec.get("launchModes", {}).get("validation", {}).get("network", {}).get("isolation")
        == "strict"
    ):
        emit(rep, "orchestration", "validation isolation: strict", claim(caps, "network.isolation"))


def codecs_in_use(spec):
    enc = spec.get("packaging", {}).get("encoding")
    return [enc] if enc else ["gzip"]


def version_satisfies(have, expr):
    """Minimal `>=1.28 <1.35` evaluator — enough for the constraint form the spec uses."""

    def tup(v):
        return tuple(int(x) for x in re.findall(r"\d+", v)[:3])

    h = tup(have)
    for op, ver in re.findall(r"(>=|<=|>|<|==)\s*([\d.]+)", expr):
        v = tup(ver)
        hh, vv = h[: len(v)], v
        if op == ">=" and not hh >= vv:
            return False
        if op == "<=" and not hh <= vv:
            return False
        if op == ">" and not hh > vv:
            return False
        if op == "<" and not h[: len(v)] < vv:
            return False
        if op == "==" and hh != vv:
            return False
    return True


# ---------------------------------------------------------------- RTO arithmetic


def check_rto(man, desc, rep):
    """The manifest declares an RTO; the descriptor publishes throughput. The rest is arithmetic —
    and it is the cheapest check here, because it needs nothing but two numbers."""
    spec = man.get("spec", {})
    rto = ((man.get("metadata") or {}).get("labels") or {}).get("rto")
    if not rto:
        return
    m = re.match(r"(\d+)\s*([hmd])", str(rto))
    if not m:
        return
    budget = int(m.group(1)) * {"h": 3600, "m": 60, "d": 86400}[m.group(2)]

    rate = desc.get("throughput", {}).get("importMBps") or {}
    if not rate.get("value"):
        rep.add("rto", "budget", "unknown", "descriptor publishes no throughput; cannot check")
        return

    gib = sum(
        d.get("sizeGiB", 0)
        for c in spec.get("components", [])
        if c.get("type") == "vm"
        for d in c.get("disks", [])
    )
    gib += sum(
        p.get("sizeGiB", 0)
        for c in spec.get("components", [])
        if c.get("type") == "k8s"
        for p in c.get("persistentVolumes", [])
    )
    if not gib:
        return
    secs = gib * 1073.74 / rate["value"] + desc.get("throughput", {}).get("fixedOverheadSeconds", 0)
    verdict = "faithful" if secs <= budget else "unsupported"
    rep.add(
        "rto",
        f"{gib} GiB at {rate['value']} MB/s",
        verdict,
        f"~{secs / 3600:.1f} h to move the data against a declared {rto} budget"
        + (
            ""
            if verdict == "faithful"
            else " — the restore cannot meet its own RTO on this target, before boot or validation"
        ),
        rate.get("status", "declared"),
    )


# ---------------------------------------------------------------- driver


def check(man, desc, schema=None):
    """The pre-flight report of manifest ``man`` on the target ``desc`` describes."""
    spec = man.get("spec", {})
    rep = Report()
    if schema is not None:
        try:
            import jsonschema

            jsonschema.validate(man, json.loads(pathlib.Path(schema).read_text()))
            rep.add("schema", pathlib.Path(schema).name, "faithful", "manifest validates")
        except ImportError:
            rep.add("schema", "jsonschema", "unknown", "module not installed; tier 1 skipped")
        except Exception as e:
            rep.add("schema", pathlib.Path(schema).name, "unsupported", str(e).split("\n")[0][:160])
    check_semantics(spec, rep)
    check_capabilities(spec, desc, rep)
    check_rto(man, desc, rep)
    return rep


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("manifest")
    ap.add_argument("--target", required=True, help="capability descriptor YAML")
    ap.add_argument("--schema", help="drim JSON Schema; defaults to the bundled manifest schema")
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "--strict-unverified",
        action="store_true",
        help="treat `declared` (untested) claims as failures",
    )
    a = ap.parse_args()

    man = yaml.safe_load(open(a.manifest))
    desc = yaml.safe_load(open(a.target))
    rep = check(man, desc, pathlib.Path(a.schema) if a.schema else schema_path("manifest"))

    unverified = [
        r
        for r in rep.rows
        if r["status"] == "declared" and r["support"] in ("faithful", "degraded")
    ]

    if a.json:
        print(
            json.dumps(
                {
                    "target": desc["metadata"]["name"],
                    "rows": rep.rows,
                    "blocking": len(rep.blocking),
                    "unverified": len(unverified),
                },
                indent=2,
            )
        )
    else:
        print(
            f"\n  {man['metadata']['name']}  ->  {desc['metadata']['name']} "
            f"({desc['metadata']['platform']})\n"
        )
        area = None
        for r in sorted(rep.rows, key=lambda r: (r["area"], -SUPPORT_ORDER.index(r["support"]))):
            if r["area"] != area:
                area = r["area"]
                print(f"  {area}")
            mark = "" if r["status"] == "verified" else " ~"
            print(f"    [{ICON[r['support']]}]{mark} {r['item']}")
            for line in wrap(r["why"], 88):
                print(f"           {line}")
        print(
            f"\n  {len(rep.blocking)} blocking, "
            f"{sum(1 for r in rep.rows if r['support'] == 'degraded')} degraded, "
            f"{sum(1 for r in rep.rows if r['support'] == 'dropped')} dropped, "
            f"{len(unverified)} claims marked ~ are DECLARED but untested\n"
        )

    if rep.blocking:
        return 1
    if a.strict_unverified and unverified:
        return 1
    return 0


def wrap(text, width):
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return out


if __name__ == "__main__":
    sys.exit(main())
