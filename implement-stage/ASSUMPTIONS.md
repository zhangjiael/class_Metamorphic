# Assumption Ledger — ClassEval function rename migration
<!-- ASK mode: never -->

| ID | Under-determined by the request | Chosen | Class | Source |
|----|--------------------------------|--------|-------|--------|
| A-001 | Rename one method or the whole class API | Rename every safely transformable non-dunder method in each class in one paired task | semantic | default |
| A-002 | How renamed programs are evaluated | Rename calls in the condition-specific tests and execute those tests against the renamed generated class | semantic | default |
| A-003 | Whether Python magic methods are perturbable | Preserve every `__dunder__` method because its spelling carries Python runtime semantics | semantic | default |
| A-004 | Public condition names | Add six `recode_func_rename_*` conditions matching the six Robustness Extend configured recipes | interface | default |
| A-005 | Artifact schema for traceability | Add `method_rename_map`; retain `protected_identifiers` and `metadata.changed_segments`, and add `metadata.renamed_methods` | interface | default |
| A-006 | Invalid/colliding/unchanged generated identifiers | Random recipes retry deterministically; preserve the original method and warn when all attempts remain unsafe or unchanged. CamelCase-inapplicable single words are retained without warning | semantic | default |
| A-007 | Which textual occurrences constitute a method reference | Rename declarations, call-shaped attributes, and callback attributes owned by `self`, `cls`, or the target class; do not rename equal prose words, parameter names, string values, or unrelated-object attributes | semantic | sweep |
| A-008 | How test receivers are recognized | Rename method calls and callback attributes through direct target-class construction, the class object, or expressions assigned a target-class instance anywhere in that task's test file | semantic | sweep |
| A-009 | Identifier style preservation | Preserve leading underscores and existing capitalization inside identifier words; only the selected recipe's intended boundary/word change is applied | semantic | sweep |
| A-010 | Tasks where a recipe cannot rename any method | Keep the paired task as `applicable=true`, `valid=true`, `changed=false`; include it in all-task metrics and expose it through perturbation coverage | semantic | sweep |
| A-011 | Released skeletons that do not parse or expose a top-level target class | Use declaration/call-shaped textual edits and require skeleton/test interface consistency instead of silently leaving the skeleton unchanged | semantic | sweep |
| A-012 | Meaning of compatibility metadata | `protected_identifiers` lists class names, parameters, and preserved dunder methods; `changed_segments` and `renamed_methods` both count renamed methods, not textual replacement sites | interface | sweep |
| A-013 | Same-class calls through another instance in reference metadata | Use declared `method_dependencies` to rename those attributes regardless of receiver name; external attributes absent from dependencies remain unchanged | semantic | sweep |

## Notes

- **A-002** — The rejected alternative was testing renamed code with original method calls, which measures interface mismatch rather than implementation quality. Reversing this choice requires an inverse-name adapter before evaluation.
- **A-003** — Renaming `__iter__`, `__len__`, or similar methods changes language behavior, not naming style.
- **A-010** — This matches the existing benchmark's all-task reporting. Changed-only analysis can filter on `changed` without changing paired task cardinality.

