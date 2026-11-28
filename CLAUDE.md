# drim-spec

The DRIM specification (Disaster Recovery Infosystem Manifest): the spec text, its JSON Schemas,
the conformance cases, and `drimcheck`, the reference validator, published as the `drim-spec`
package. Public: mirrored from GitLab to GitHub, schemas served at `https://drim.waldur.com/`.

- **Vendor-neutral.** The spec speaks of a *controller* and a *DR service*; Waldur appears only as
  an example controller and in IMPLEMENTATIONS.md. No customer or platform names, no references to
  private repositories or lab notes.
- **Requirements** use BCP 14 key words in capitals and name the role they apply to (producer,
  restorer, controller, validator). Rationale goes in `spec/primer.md` or a proposal.
- **Changes to what implementations do** go through `proposals/` (CONTRIBUTING.md); a requirement
  enters `spec/drim.md` only once implemented by a producer/restorer and a controller.
- **Published schemas never change in place.** `schemas/<version>/` is frozen once released; its
  `$id` is `https://drim.waldur.com/schemas/<version>/<name>.schema.json`.
- **Licenses:** spec text CC-BY-4.0 (`LICENSE`), schemas, cases and code Apache-2.0 (`LICENSE-CODE`).
- Implementations live elsewhere: Waldur (`waldur-mastermind`, `infosystem/drim/`, controller) and
  `waldur-drim-agent` (producer, restorer). A schema change is mirrored there.
- Check: `uv run pytest && uv run ruff check . && uv run ruff format --check .`
- Commit format: `Description [waldur/waldur-mastermind#1323]`.
