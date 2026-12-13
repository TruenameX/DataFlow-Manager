# v0.5.3 Independent Code Review

Date: 2026-12-11. Verdict: **APPROVE for the reviewed code changes**. This is not a declaration that all 40 acceptance criteria pass or that the owner performed UI acceptance. Teradata native database support remains **NOT VERIFIED**.

The reviewer worked independently of the adapter authors, read the current AGENTS instructions and engineering code-review skill, and did not edit production code. Scope: shared Connector SDK/configuration/registry, Dataset/type and metadata normalization, pipeline bindings/definition/compiler, physical planning and execution, publication effects/controller, StarRocks adapter/type mapping, and Teradata candidate/transport. The final incremental pass also checked the StarRocks CSV and publication changes and the compatibility documentation.

## Findings and closure

One P2 was identified and reproduced: StarRocks accepted a version prefix in its constructor and its reader did not enforce the actual server version through contextual capabilities. An unverified similar version could reach the user-record read query. The author changed the constructor to the exact verified identity and added the reader capability gate. The independent regression now passes. No open P1/P2 findings remain within the reviewed scope.

A contract hardening observation was also resolved: `nullability_known` now receives strict boolean validation in pipeline bindings. Historical bindings do not acquire new configuration defaults, and existing immutable saved versions are not rewritten.

## Security and effect boundaries

- HTTPS transport pins the policy-approved address while preserving certificate identity; redirects, ambient proxies, automatic retries and alternate endpoints are not enabled. Teradata's private CONNECT broker permits only the approved authority. Its negative native-driver wire tests are explicitly distinguished from real database tests.
- StarRocks writes preserve a durable load label before transmitting data: SUBMITTED/UNKNOWN checkpoint, controller acknowledgement, then HTTP submission. A denied checkpoint does not send user data. Final progress replaces the same label rather than multiplying history entries.
- Publication visibility after Publish Timeout does not manufacture accepted-row counts. The record may report PUBLISHED with unknown counters while the overall effect remains unknown/IN_DOUBT; no data submission is automatically retried.
- RFC4180 doubled quotes without an escape header preserve quotes, embedded backslashes, Unicode and empty strings in the verified CSV profile. A literal whole-string NULL marker and control characters are explicitly rejected before HTTP. Native LENGTH supplies the byte guard; unsupported values do not receive a string fallback.
- Durable load history contains closed identifiers, counters and states rather than native response messages, ErrorURL values or user records. Independent test fixtures contain synthetic values only.

## Verification

The reviewer ran the final targeted command:

```text
.venv/bin/python -m pytest tests/v053/test_independent_review.py tests/v053/test_starrocks_contracts.py -q
28 passed
```

The independent file contains 16 tests, including exact-version denial, unavailable-profile capability denial, strict nullability flags, durable checkpoint ordering/denial, CSV preservation/NULL-marker rejection, and visible-timeout counter uncertainty. These deterministic contracts supplement rather than replace native integration tests.

The reviewer previously ran the complete backend suite excluding legacy integration: 1234 passed. The later author-provided final `backend.xml` was inspected and records **1362 tests, zero failures/errors/skips** before the final two incremental independent tests were added. Thus the final targeted result is separate from that full-suite count. Existing SDK/StarRocks/Teradata contracts also passed an independent 52-test run, including the owned loopback broker test.

The reviewer inspected the sanitized native StarRocks, cross-platform, browser and Teradata availability evidence and corresponding compatibility profiles. They consistently distinguish synthetic real-server results from contract tests and from unverified Teradata operations. The active cross-platform aggregate was still INCOMPLETE during this review; it must not be reported as all 16 required flows passing. Screenshots were not independently viewed by this reviewer, and no screenshot-review claim is made here.

## Remaining release boundary

`docs/v0.5.3/TERADATA.md` explicitly states that genuine Teradata Connection Check, metadata, read/write, Upsert/bulk and dependent cross-platform flows have no native PASS. A lawfully obtained isolated server distribution is still required. The review does not authorize weakening that status, creating a final v0.5.3 tag, publishing, or modifying protected resources. Final acceptance must use the completed acceptance matrix and actual evidence; user UI evaluation remains a separate release gate.
