# Retrieval benchmark: https://github.com/encode/httpx @ 0.28.1

- Commit: `26d48e0634e6ee9cdc0533996db289ce4b430177`
- Questions: 15
- Embedding model: Qwen/Qwen3-Embedding-0.6B
- Reranker: Alibaba-NLP/gte-reranker-modernbert-base
- Date: 2026-10-04

A question counts as answered at K when one of its expected sources (a specific
function, class or documentation section) is among the first K results.
**File Recall@10** is the lenient version: a result from the right file is enough.
MRR is the mean of 1/rank of the first expected source, 0 when it is missing.
Time is the median for one query, end to end.

## Overall

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR | File Recall@10 | Time |
|---|---:|---:|---:|---:|---:|---:|
| history | 46.7% | 86.7% | 100.0% | 0.646 | 100.0% | 93 ms |
| history + rerank | 53.3% | 100.0% | 100.0% | 0.706 | 100.0% | 620 ms |

## Recall@1 by category

| Category | Questions | history | history + rerank |
|---|---:|---:|---:|
| history | 15 | 46.7% | 53.3% |

## Recall@10 by category

| Category | Questions | history | history + rerank |
|---|---:|---:|---:|
| history | 15 | 100.0% | 100.0% |

## Misses: history (0 of 15)

Every question has an expected source in the top 10.

## Misses: history + rerank (0 of 15)

Every question has an expected source in the top 10.
