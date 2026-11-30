# Validation report

Reviewed November 27, 2026 on Linux, Python 3.12.14, using the V40.5 application baseline. The review package changes documentation only. Source, assets, rules, tests and support scripts remain identical to the supplied V40.5 baseline.

## Results

| Check | Result | Scope |
| --- | --- | --- |
| Existing pytest suite | 125 passed; two dependency deprecation warnings | Mocked integration and offline fixtures; no live ServiceNow requests |
| Statement coverage | 81.90% | `src/weekend_timeline` |
| Branch coverage | 67.20% | Combined statement/branch figure is 78.55%, rounded to 79% by coverage output |
| JavaScript syntax | Passed | `node --check static/app.js`; no browser end-to-end test |
| Source pattern scan | Passed | Selected unsafe-code/credential patterns; not a full security assessment |
| Package hygiene | Passed | Runtime secrets, state and generated outputs excluded from the prepared source |
| Bandit 1.9.4, source and scripts | 0 high, 4 medium, 17 low findings | Findings remain visible; review below |
| pip-audit 2.10.1 with `-r requirements.txt` | No known vulnerabilities reported | Freshly resolved runtime requirements and their dependencies; point-in-time advisory result |
| Dependency version comparison | All nine direct runtime pins match the tested environment | Does not establish a complete cross-platform dependency lock |
| Baseline comparison | No core files omitted or changed | `src`, `static`, `config`, `tests`, `scripts`; later desktop core differs only in version labels |

Coverage varies substantially. The API module has about 66% statement and 24% branch coverage. The secret-store module has about 37% statement and 9% branch coverage in this Linux run; native Windows DPAPI paths were not exercised. Aggregate coverage must not be read as uniform coverage of security-sensitive paths.

The two test warnings concern the Starlette/httpx test-client integration and a deprecated AnyIO portal alias. They did not fail this run and should be addressed when the development dependency set is updated.

## Static findings reviewed

- Three medium `B608` findings are in `Database.update_run`, `update_change_review` and `list_artifacts`. Inspection found allowlisted or internally assembled SQL fragments with parameterized data values. This records the review rationale; the scanner findings were not suppressed.
- One medium `B310` finding is the desktop launcher's health-check URL. It is built from the fixed loopback HTTP host and a selected integer port. Review again if URL construction changes.
- The 17 low findings concern subprocess usage, ignored startup exceptions, DPAPI provider/path strings mistaken for passwords, and assertions. There were no high findings in this scan. This is not a penetration-test result.

An audit of the broader review environment separately reported six advisory rows, representing three distinct advisory IDs, for an unrelated installed `cryptography` 48.0.1 package. It is absent from the 27-package installed runtime dependency closure. The separate requirements-based audit above passed. Audit a clean final build environment/image rather than treating this shared review environment as a deployment artifact.

## Evidence and acceptance limits

Offline October 10 tests check the 49-row structure, nine source changes, RTST/PROD representations, reference-only accounting, revision behavior and retained original artifact bytes. The fixture README records document provenance and unavailable fields. Source sys_ids in the reconstructed fixture are synthetic; missing official child-ticket references are not invented.

The generated database row still needs reconciliation against the official ticket/job references. Live ServiceNow permissions and source completeness, Windows execution, browser usability, other real releases, shared-user authorization/concurrency, AWS deployments, load behavior and disaster recovery were not validated by this run.

Two additional offline probes confirmed that unsupported `AUTH_MODE` strings can pass network-host configuration validation and a full final query page at the configured cap can return without a truncation error. These are open baseline findings, described with the remaining hosted work in [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md).
