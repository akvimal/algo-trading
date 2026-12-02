# NFR trigger matrix

Only the NFRs a change actually touches apply. `/sdlc:assess` and `/sdlc:spec` use this table.

| If the change... | These NFRs apply |
|---|---|
| Adds or changes an **API endpoint** | Authorization, input validation, rate limits, p95 latency, versioning/compatibility, error format, logging |
| Touches **PHI/PII or financial data** | Encryption, audit trail, log masking, role-based access, retention, minimum data returned |
| Changes the **DB schema** | Reversible migration, indexes for new queries, behaviour at production volume, backfill plan, locking on large tables |
| Adds or changes **UI** | Accessibility, performance budget, responsive layout, empty/loading/error states, wording |
| Calls an **external system** | Timeout, retry with backoff, circuit breaker or fallback, secrets handling, contract tests |
| Adds a **background job or webhook** | Idempotency, retries, dead-letter handling, monitoring and alerts |
| Adds a **dependency** | Licence, known vulnerabilities, maintenance status, bundle size (frontend) |
| Changes **auth, roles or permissions** | Least privilege, session handling, audit of permission changes, regression tests for every role |
| Handles **files or uploads** | Size and type limits, malware scanning if user-supplied, storage access control |

NFR risk: **high** if PHI/PII, financial data, auth or an external integration is touched; **medium** for API, schema or job changes; **low** otherwise.
