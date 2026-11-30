# Automation-First Workflow

## Product rule

Every CHG associated with the selected confirmed On-Cycle RLSE enters the working draft unless a reviewer explicitly excludes it.

The application supervises and organizes ServiceNow release membership; it does not create a second approval system.

## Decision sequence

```text
1. Is the CHG attached to the selected RLSE?
   Yes → include it in the working scope.

2. Does a deterministic placement rule match?
   Yes → place or group it automatically.

3. Is the match uncertain?
   Yes → create a provisional row and add one placement exception.

4. Does ServiceNow show missing or unusual data?
   Yes → display an attention flag without removing the CHG.

5. Did Joann override a placement?
   Yes → preserve the override across refreshes.

6. Did the source meaning change after an override?
   Yes → preserve the row and flag that one decision for re-review.
```

## Refresh model

An open draft refreshes on demand and every five minutes by default.

The refresh engine compares `sys_mod_count`, `sys_updated_on`, planning fields, implementation text, environment, and assignment information. It reports:

```text
Added
Updated
Removed from release
Unchanged
```

The same run and draft history are retained. Final artifacts are never mutated; a post-finalization source change requires a corrected revision.

## Exception-only review

The default Step 2 filter is **Needs review**. If all changes were placed automatically, the exception table is empty and Joann reviews the generated timeline directly.

The placement dropdown appears only for an ambiguous or manually adjusted CHG.
