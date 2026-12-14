# Specs

Each feature lives in `specs/NNN-short-name/`:

| File | Contains |
| --- | --- |
| `spec.md` | Problem, requirements (`FR-NNN`), acceptance criteria (`AC-NNN`), out of scope, open questions, status |
| `plan.md` | Design: files, data flow, risks, test approach (when the change is not obvious) |
| `tasks.md` | Ordered, testable tasks (`- [ ] T001 ...`) for larger features |

Status values: `Draft`, `Approved`, `In progress`, `Implemented`, `Blocked` (names the decision), `On hold`.
Start a feature by copying `_template/` to the next free number.

| Spec | Status |
| --- | --- |
| [001 v2 foundation: Mac, two-model setup, worker](001-v2-foundation/spec.md) | Implemented, awaiting review and the manual checks on the Mac |
| [002 Locked dependencies and security checks](002-locked-dependencies-security/spec.md) | Implemented; lock files superseded by 003 |
| [003 One locked environment with Pixi](003-pixi-environment/spec.md) | Implemented, awaiting review and the manual checks |
| [005 Gemma 3 for every text step](005-gemma3-only/spec.md) | Implemented, awaiting review and the manual check |
