# Deploying

The project can run entirely in containers. That was tried on a development machine; it has
not been deployed to a server.

## Running everything in containers

```bash
docker compose --profile app up -d --build
docker compose exec ollama ollama pull qwen2.5-coder:3b
docker compose exec api codesearch index https://github.com/encode/httpx --name httpx --ref 0.28.1
```

The demo page is then at http://localhost:8000 (`API_PORT` changes the port). Index from
inside the containers, as above: the file viewer, updates and the history of a symbol read
the clone from disk, at the path it was indexed from.

One image serves the API, the worker and the migrations. It is 2.3 GB, mostly PyTorch, and
runs as an unprivileged user. The `ollama` service asks for an NVIDIA card; delete its
`deploy` block to run it on the CPU.

For traces, add `--profile tracing` and set `APP_OTLP_ENDPOINT=http://jaeger:4318`.

## Without a GPU

The image runs the embedding model and the reranker on the CPU. Measured with 16 logical
cores and little free memory, so somewhat pessimistic:

| | Time |
|---|---:|
| Search without the reranker (`rerank=false`) | 0.4 s |
| Reranking 30 candidates | 12 to 28 s |
| Embedding 32 chunks, as indexing does | 8 minutes |

That is enough for search without the reranker and for nothing else. Index on a machine
that has a GPU, or use one on the server: [docker-compose.gpu.yml](../docker-compose.gpu.yml)
describes an image with the CUDA build of PyTorch, which has not been built or tested yet.

## What a server needs

- **A GPU.** The embedding model, the reranker and the 3B language model fit in 6 GB together.
- **A language model.** Either the `ollama` service or a hosted one that speaks the OpenAI
  chat-completions protocol; for that, change `CODESEARCH_LLM_BASE_URL` in
  `docker-compose.yml` and pass `CODESEARCH_LLM_API_KEY` to the containers.
- **HTTPS**, through a reverse proxy. `CODESEARCH_API_KEY` puts one shared key in front of the
  API; there are no user accounts and no rate limiting.
- **Other passwords.** The Postgres ones in `docker-compose.yml` are for development.
- **About 17 GB of disk**, plus about 1 GB for a repository the size of Django.
- **Backups of Postgres.** The vectors in Qdrant can be computed again from the files with
  `codesearch reconcile --fix`.

## Not built

- Scheduled backups, metrics and log shipping.
- Running several API processes: each would load its own models and dependency graphs.
