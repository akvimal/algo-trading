# Priority rubric

Claude proposes; the product owner decides. Labels: `priority/must|should|could|wont`.

## MoSCoW

| Label | Rule |
|---|---|
| `priority/must` | Compliance, security, PHI/PII or financial data integrity; core flow broken with no workaround; contractual or client commitment |
| `priority/should` | Clear business or user value, but a workaround exists or it can wait one cycle |
| `priority/could` | Nice to have: polish, convenience, small UX improvement |
| `priority/wont` | Low value for the effort, or not aligned now → park or close as not planned |

## Bugs: severity × reach

| Severity | Meaning | Priority |
|---|---|---|
| `severity/s1` | Data loss, security issue, outage | Must |
| `severity/s2` | Core flow broken | Must if most users hit it, else Should |
| `severity/s3` | Degraded, workaround exists | Should or Could |
| `severity/s4` | Cosmetic | Could |

## Value vs effort

| | Low effort (S) | High effort (M/L) |
|---|---|---|
| **High value** | Quick win - do next | Plan it, split if L |
| **Low value** | Batch with similar work | Won't - park or close |

## Size

S under half a day · M 1-2 days · L more than 2 days (must be split before build).

## Track

| Track | When |
|---|---|
| `track/fast` | Chore, S3/S4 bug, wording/config, size S, no sensitive data |
| `track/standard` | Size M feature, S2 bug, small visible UI change |
| `track/full` | Size L, new screen or flow, PHI/PII or financial data, external integration, high NFR risk |

Escalation: PHI/PII or financial data always gets the full NFR section in the spec.

## Re-check during grooming

- A Must untouched for 60 days is probably not a Must - re-ask.
- Could/Won't items untouched for 90 days → propose closing as not planned.
