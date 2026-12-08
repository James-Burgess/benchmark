# benchmark
Private ai benchmarks

## Prompts for ai benchmarks
1. make ollama ui
1.1 simple with oneline
1.2 prd and design.md

2. fix a bug

## Scoring

`chat-simple` submissions are scored out of 100 by a rubric in
[`chat-simple/audit/`](chat-simple/audit/README.md):

| run | entrant | score |
|---|---|---|
| `yaah-dsf-02` | deepseek-v4.1-flash | 94.7 |
| `agy-neon-high` | agy | 92.0 |
| `yaas-0001` | yaah | 88.2 |
| `yaah-beam-free-01` | beam | 56.7 |

The rubric, the per-run findings and the automation that applies both to open
PRs live in `chat-simple/audit/`. Scores are committed there as JSON with the
file and line each point was earned from.

## History of runs:
