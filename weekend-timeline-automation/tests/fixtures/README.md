# October 10 offline regression evidence

`oct10_official_rows.json` transcribes the supplied five-page **Weekend Timeline
10-10-2026(2).pdf**. It is a comparison fixture, never a runtime profile input.
Line wrapping and repeated whitespace have been normalized. Source spelling,
explicit predecessor labels, times and task durations are preserved.

`oct10_observed_workbook_source.json` extracts the nine source records and their
available details from the supplied **v0.40.3 R02 review workbook** for
RLSE0012710. It records what that generated workbook displayed; it is **not a
raw ServiceNow API response**, authoritative child-task lookup, complete change
payload, or claim that the old classifications were correct. Raw planned date
and time labels are deliberately preserved, including their inconsistencies.

The regression reconstructs `ChangeRecord` objects from those observed fields.
Unknown approval, readiness, state, dependency and source-version fields stay
blank. Test-only IDs identify the synthetic fixture objects. Existing automation
classifications are not fed back into the mapping rules.

The official DB task names SCTASK0296194 / Ensono-CS005256208 and contacts that
the supplied workbook did not expose. The test checks the source-supported copy
operation, its 20-minute slot and both source references, and explicitly rejects
inventing those missing child references. Potential consolidation of CHG0045941
and CHG0046012 must remain an actionable relationship-review exception until
confirmed. It is not proven merely because both mention the same table copy.

Two non-critical maintenance records remain accounted for in the source audit,
without adding critical-path execution rows. Application records can support
both RTST and PROD rows. These are coverage checks, not a claim that all nine
source records should produce nine visible tasks.
