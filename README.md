# Encurtador de URLs com FastAPI

Prova de conceito para medir a latência de redirecionamento com **FastAPI e Uvicorn**, PostgreSQL e Valkey. O painel Angular cria, lista, copia e desativa links. O Nginx serve o painel e reutiliza conexões com a API.

## Rodar localmente

Na primeira execução, copie [`.env.example`](.env.example) para `.env` e preencha `ADMIN_TOKEN` com o resultado de `openssl rand -hex 32`. Depois suba a stack na raiz:

```sh
docker compose up --build -d --wait
```

Abra o painel em **http://localhost:4200** e entre com o token. A API escuta na porta `8080` e o Swagger UI está em **http://localhost:8080/docs**. O Compose aplica a migração antes de iniciar a API. `docker compose down` encerra a stack e preserva o volume do PostgreSQL.

## Arquitetura

O [lifespan do FastAPI](backend/app/main.py) mantém um pool `asyncpg` e um cliente Valkey assíncrono por processo. A gestão em `/api/v1/links` usa bearer token, e o redirect público fica em `GET /r/{code}`. O PostgreSQL garante a unicidade dos códigos. O Valkey mantém destinos por até 15 s e ausências confirmadas por 2 s.

O [resolver](backend/app/links.py) compartilha uma tarefa por código durante um cache miss e limita o fallback ao PostgreSQL. Com `asyncio.shield`, cancelar um chamador preserva a tarefa para os demais. `CACHE_TIMEOUT_MS` define o prazo de cada operação no Valkey. O padrão é 20 ms. O endpoint autenticado `GET /metrics`, na porta da API, expõe contadores de cache, fallback e atraso do event loop por processo.

## Benchmark local

O teste usou **um worker Uvicorn**, 16 clientes e 1.200 req/s programadas por dois minutos. O gerador rodou na mesma máquina, consultou um único código com cache predominantemente quente e não seguiu o destino.

| Caminho | Redirects/s | p95 | p99 | Erros |
| --- | ---: | ---: | ---: | ---: |
| FastAPI direto | 1.200 | 1,19 ms | 1,43 ms | 0 |
| Via Nginx | 1.200 | 1,26 ms | 1,53 ms | 0 |

Cada rodada completou 144 mil redirects. Pelo Nginx, o backend fez oito consultas ao PostgreSQL. Uma rodada posterior de um minuto, com o prazo de cache ajustado para 20 ms, entregou 1.200 redirects/s com p99 de 1,57 ms. O throughput máximo ainda está por medir.

Para repetir uma carga semelhante, crie um link com alias `benchmark` pelo painel e use [`hey`](https://github.com/rakyll/hey):

```sh
hey -z 2m -c 16 -q 75 -disable-redirects http://localhost:4200/r/benchmark
```

## Testes e desenvolvimento

O container usa Python 3.13. Rode o teste do resolver em `backend/`:

```sh
python3 -m unittest discover -s tests -v
```

Para desenvolver o painel, rode `npm ci` e `npm start` em `frontend/` com Node.js 24.15+ e a API ativa na porta `8080`.
