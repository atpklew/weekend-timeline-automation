# Historical Week Recovery/Test Source

Historical Week is a controlled fallback, not the Production source of truth.

It pulls candidate records from the Sunday-through-Friday intake window for a chosen Saturday and applies explainable mapping rules. It is useful for historical validation, backtesting, and environments where no readable RLSE relationship exists.

Historical Week does not claim FSR membership and does not apply authoritative release-count reconciliation. Use Production On-Cycle release mode for final release planning.
