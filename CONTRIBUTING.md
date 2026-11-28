# Contributing

## Small changes

Typos, clarifications that do not change what an implementation must do, and new examples: open a
merge request.

## Changes to what implementations do

Anything that adds, removes or changes a requirement, a schema field or a protocol message starts as
a **proposal** in [`proposals/`](proposals/), numbered `NNNN-short-name.md`:

1. **Proposed.** The problem, the change, and what it costs existing implementations. A proposal
   names a *champion* who answers feedback; one without a champion is not reviewed.
2. **Draft.** The spec text and schema changes are written, in the same merge request or a linked
   one, together with conformance cases for the new behavior.
3. **Accepted.** At least one producer or restorer *and* one controller implement it, and pass its
   conformance cases. Only then is the text merged into `spec/drim.md`.
4. **Rejected** or **withdrawn**, with the reason kept in the file.

A requirement nobody has implemented does not enter the specification. Where a change rests on
reasoning rather than measurement, the proposal says so, as `spec/changes-from-v1alpha1.md` does.

## Writing requirements

- Use the BCP 14 key words (MUST, SHOULD, MAY…) in capitals for requirements, and not otherwise.
- Say which role a requirement applies to.
- Keep rationale out of normative sections: it goes in the primer or the proposal.

## Checks

```sh
uv sync
uv run pytest          # the conformance cases against drimcheck
uv run ruff check .
```
