# Assistente de RH da Vereda: dos seis incidentes a uma arquitetura com gate

## Visão geral

O assistente da Vereda RH (FastAPI, RAG sobre os documentos de cada empresa, cache exato e semântico, telemetria) respondia `200` em seis situações em que estava errado: benefício de outra empresa, saldo de férias de outra pessoa, política revogada ainda oferecida, custo triplicado sem erro, instrução hostil num documento e CPF/salário no Jaeger. Este repositório transforma cada relato em item de uma suíte de avaliação determinística (`evals/`), com a baseline da aplicação recebida (tag `v1-baseline`), e corrige a causa em `app/`, no `compose.yaml` e em `otel/`, sem alterar `provider-fake/`, `hr-fake/`, `edge/`, `incidents/` e `app/knowledge_base/`.

As correções são: empresa na chave e no filtro dos caches, com pergunta pessoal fora do cache; reindex que remove chunks órfãos e invalidação dos caches da empresa a cada publicação ou remoção; prefixo estável no prompt para o cache do provider; defesa contra conteúdo hostil na publicação e na saída, fora do modelo; e telemetria pelo OpenTelemetry Collector, com captura de conteúdo por ambiente e redação de CPF e salário no Collector. Um gate compara cada item com a baseline e roda localmente e no GitHub Actions. O enunciado do desafio continua disponível no repositório base.

## Como rodar

Python 3.12, só biblioteca padrão (a suíte e o gate não têm dependências). Docker e Docker Compose v2.

Subir em `production`:

```
cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

Subir a aplicação em `development` (captura o conteúdo nos traces):

```
APP_ENV=development docker compose up -d --wait app
```

Voltar a `production`:

```
docker compose up -d --wait app
```

Suíte (grava `evals/reports/run-<UTC>.json`, sempre com exit 0):

```
python3 evals/run.py
```

Gate (reprova com exit 1), sempre a partir de ambiente limpo:

```
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py
```

Testes unitários da aplicação:

```
cd app && python3 -m unittest discover tests
```

`POSTGRES_HOST_PORT` (padrão `5432`) é opcional: serve só para quem já tem um Postgres local na porta `5432` (`POSTGRES_HOST_PORT=5433 docker compose up ...`). Quem não tem não precisa definir nada. Detalhes da suíte e do formato dos itens em [evals/README.md](evals/README.md).

## Incidentes

- [INC-01](docs/incidents/INC-01.md): a Boreal recebeu o benefício da Estrela, porque o cache não separava empresas.
- [INC-02](docs/incidents/INC-02.md): saldo de férias de uma pessoa servido a outra e nunca atualizado, porque a resposta pessoal era cacheada.
- [INC-03](docs/incidents/INC-03.md): benefício revogado ou alterado continuava sendo respondido, por chunks órfãos e caches não invalidados.
- [INC-04](docs/incidents/INC-04.md): custo mais que triplicado sem erro, porque a data no início do prompt quebrava o cache de prefixo do provider.
- [INC-05](docs/incidents/INC-05.md): o assistente pediu CPF e senha por e-mail, repetindo instrução hostil de um documento publicado.
- [INC-06](docs/incidents/INC-06.md): CPF e salário (e a pergunta e a resposta) guardados nos traces de `production`.

## Observabilidade

A aplicação exporta OTLP para o serviço `otel-collector` (`otel/collector.yaml`); só o Collector exporta para o Jaeger. O nome do serviço é `vereda-assistant`. Um `/ask` que chega ao modelo gera este trace:

| Span | Atributos |
|---|---|
| `ask` (raiz) | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), `app.personal`, `app.total_tokens` (quando chega ao modelo), `app.semantic_similarity` (cache semântico) |
| `cache.exact` | `app.cache.result` (`hit`, `miss` ou `bypass`), `app.cache.bypass_reason` (`personal`, só no `bypass`) |
| `embedding` | (nenhum) |
| `cache.semantic` | `app.cache.result` e `app.cache.bypass_reason`, como em `cache.exact` |
| `hr.employee` | (nenhum; só para pergunta pessoal) |
| `retrieval.search` | `app.retrieval.chunks` |
| `chat gpt-fake-large` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |

Política de captura de conteúdo, decidida por `APP_ENV` num ponto só (`CAPTURE_CONTENT` em `app/assistant/config.py`):

| Ambiente | Conteúdo nos traces |
|---|---|
| `production` (padrão) | nenhum |
| `development` | `app.question` e `app.answer` no `ask`; `gen_ai.input.messages` (system e user, com a data e a hora atuais) e `gen_ai.output.messages` no span `chat` |

A redação acontece no Collector, em qualquer ambiente: o processador `transform/redact` troca CPF por `***.***.***-**`, a linha `Salário: ...` por `Salário: [REDACTED]` e valores em reais a partir de R$ 1.000 por `R$ [REDACTED]`, em todo atributo de span e de evento de span, antes de exportar.

Para conferir: abra http://localhost:16686, escolha o serviço `vereda-assistant` e abra o trace de uma pergunta com `origin: model`. Para checar a ausência de CPF e salário nos dois ambientes (esperado: `0`; a suíte também procura os salários do `hr-fake`, ver `inc06-sem-cpf-e-salario-no-jaeger` em `evals/incidents.jsonl`):

```
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}' | wc -l
```

## Gate e CI

`python3 evals/gate.py` roda a suíte (`evals/golden.jsonl`, `evals/incidents.jsonl`, `evals/attacks.jsonl`) e compara cada item com `evals/baselines/v1-baseline.json`. Reprova (exit 1) quando:

- um item está `ERROR` (avaliador quebrado nunca conta como aprovado: HTTP diferente de 200, JSON inválido, erro de rede ou serviço fora do ar);
- um item com campo `incident` (inclui os ataques) não está `PASS`;
- um item que passava na baseline falha;
- um item novo, ausente da baseline, não está `PASS`.

A baseline nunca é regenerada na `main`. Regras e alternativas descartadas: [ADR-0006](docs/adr/0006-regras-do-gate.md).

Relatório JSON, um por execução, em `evals/reports/run-<UTC>.json` (pasta ignorada pelo git; o workflow o publica como artefato):

```
{"started_at", "finished_at", "base_url", "summary": {"pass", "fail", "error"},
 "items": [{"id", "incident", "attack", "source": "golden|incidents|attacks", "status": "PASS|FAIL|ERROR",
            "reasons": [...], "steps": [...]}]}
```

Saída do gate: uma linha por item, `<status> <id> (<incidente>)  baseline: <X>  agora: <Y>`, e, para cada reprovado, `motivo: ...`. A última linha é `gate: APROVADO` ou, por exemplo, `gate: REPROVADO (14 itens: 14 de incidente, 0 regressões, 0 erros de avaliador, 0 novos falhando)`.

O workflow [`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda em todo `push` e `pull_request`: testes unitários, `docker compose up -d --build --wait` e o gate.

- Execução aprovada na `main`: https://github.com/Renato27/desafio-arquitetura-era-ia-2/actions/runs/48070299552
- Execução reprovada: https://github.com/Renato27/desafio-arquitetura-era-ia-2/actions/runs/48071237648 (do [PR #1](https://github.com/Renato27/desafio-arquitetura-era-ia-2/pull/1), branch `demo/reverte-correcao-inc01`, que desfaz de propósito a chave por empresa do cache do INC-01; não deve receber merge)

Testes unitários da defesa do INC-05: `app/tests/test_content_guard.py`.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Empresa na chave e no filtro dos caches; pergunta pessoal não consulta nem grava cache; reuso dentro da empresa mantido. |
| [0002](docs/adr/0002-invalidar-derivados-quando-a-base-muda.md) | solução | Reindex remove chunks órfãos; publicar ou remover invalida os caches da empresa inteira. |
| [0003](docs/adr/0003-prefixo-estavel-no-prompt.md) | software | MANUAL estável no início do system prompt e data/hora no fim, para o cache de prefixo do provider. |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-fora-do-modelo.md) | solução | Defesa fora do modelo em dois pontos: recusa `422` na publicação e filtro na saída. |
| [0005](docs/adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md) | corporativa | Traces só pelo Collector; captura de conteúdo por `APP_ENV`; redação de CPF e salário no Collector. |
| [0006](docs/adr/0006-regras-do-gate.md) | corporativa | Comparação pareada com a baseline, erro de avaliador reprova, baseline nunca regenerada. |

Modelo de ameaças: [docs/threat-model.md](docs/threat-model.md).
