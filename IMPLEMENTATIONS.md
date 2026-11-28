# Implementations

An implementation lists the roles it conforms to (spec, "Conventions and conformance") and the
version it was checked against. To add one, open a merge request.

| Implementation | Roles | Version | Notes |
|---|---|---|---|
| [Waldur](https://github.com/waldur/waldur-mastermind) (`infosystem` app) | controller, validator (pre-flight) | `drim/v1beta1` | Issues backup, validate, recover and prune commands; records §9 events; derives recovery plans with gates |
| [waldur-drim-agent](https://github.com/waldur/waldur-drim-agent) | producer, restorer | `drim/v1beta1` | OpenStack (Cinder, optionally reading Ceph RBD directly); offline break-glass recovery |
| Kubernetes in-cluster agent | producer, restorer | `drim/v1beta1` | Proof of concept: namespaces with CloudNativePG databases |
