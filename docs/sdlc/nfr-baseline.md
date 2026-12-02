# NFR baseline

Defaults every issue inherits. A spec may override a target only with a reason. Adjust these numbers to the project once, then change by PR.

| Category | Baseline target | Verified by |
|---|---|---|
| **Security** | Authorization on every endpoint, deny by default; input validated at the boundary; no secrets in code; no high/critical dependency vulnerabilities | Integration tests for 401/403; Semgrep; gitleaks; dependency audit in CI |
| **Privacy / compliance** | PHI/PII never in logs, URLs or error messages; audit trail (user, time, record, action) for read and write of sensitive data; encrypted in transit and at rest; retention rule defined | Semgrep `.semgrep/phi-logging.yml`; log-output unit tests; audit tests |
| **Performance** | API p95 < 300 ms at expected load; page LCP < 2.5 s; lists paginated; no N+1 queries | k6 smoke; Lighthouse CI; query count in tests |
| **Reliability** | Timeout + retry with backoff on every external call; idempotent jobs and webhooks; graceful degradation when a dependency is down | Unit tests with failing stubs |
| **Observability** | Structured logs with correlation id; errors carry context; key business events logged; health endpoint | Review; health check in CI |
| **Accessibility** | WCAG 2.1 AA: labels, contrast, keyboard navigation, focus order | axe in Playwright tests |
| **Maintainability** | Coverage never drops below main; no new lint warnings; public APIs documented | CI coverage ratchet; lint |
| **Compatibility** | API changes backward-compatible or versioned; DB migrations reversible; supported browsers listed | OpenAPI diff; migration up/down in CI |
| **Scalability** | Expected users, record volume and peak periods stated in the spec; limits on uploads and batch sizes | Spec review; tests at stated volume |

## Waivers

A triggered NFR that cannot be met now: record reason, risk and a follow-up issue on the original issue, and add `nfr/waiver`. `/sdlc:groom` lists open waivers every pass.
