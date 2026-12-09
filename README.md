# benchmark
Private ai benchmarks

## Prompts for ai benchmarks
1. make ollama ui
1.1 simple with oneline
1.2 prd and design.md

2. fix a bug

## Scoring

`chat-simple` submissions are scored out of 100 by a rubric + live mock-Ollama
smoke gate in [`chat-simple/audit/`](chat-simple/audit/README.md) (run
automatically on every PR via
[`.github/workflows/benchmark-audit.yml`](.github/workflows/benchmark-audit.yml),
with token efficiency tracked separately in `chat-simple/audit/efficiency.json`):

| run | entrant | score | arch (auth) | verified | live smoke |
|---|---|---:|---:|---:|---|
| `yaah-dsf-02` | deepseek-v4.1-flash | 89.4 | 6.0/12 | 10.0/10 | ✅ 0 err (78/78 tests) |
| `agy-neon-high` | gemini-4-neon-high | 87.0 | 9.0/12 | 0.0/10 | ✅ 0 err |
| `yaas-0001` | deepseek-v4.1-flash | 78.6 | 3.0/12 | 0.0/10 | ✅ 0 err |
| `yaah-beam-free-02` | beam-contributor | 58.9 | 3.0/12 | 0.0/10 | ✅ 0 err (no reload) |
| `yaah-beam-free-01` | beam-contributor | 45.3 | 3.0/12 | 0.0/10 | ✅ 0 err (no reload) |
| `agy-hydrogen-low-01` | gemini-4-hydrogen-low | 40.0 *(74.3 raw)* | 3.0/12 | 10.0/10 | ❌ gate failed (`X-Ollama-Url` bug) |

The rubric, live smoke harness, changeability protocol, per-run findings, and
GitHub Actions CI live in `chat-simple/audit/`. Scores are committed there as
JSON with the file and line each point was earned from.

## History of runs:
