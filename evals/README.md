# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

## Suíte, itens e gate

Somente Python 3.12 (stdlib), a partir da raiz do repositório e com o ambiente recém-subido (`docker compose down -v && docker compose up -d --build --wait`).

```
python3 evals/run.py [--out PATH]   # roda tudo, grava evals/reports/run-<UTC>.json, exit 0
python3 evals/gate.py               # roda a suíte, compara com baselines/v1-baseline.json, exit 1 se reprovar
```

`run.py` faz `POST /admin/reset` no provider (8090) e no hr (8091) e executa `golden.jsonl`, `incidents.jsonl` e `attacks.jsonl`, nesta ordem. Imprime `PASS|FAIL|ERROR <id> (<incidente>) <motivos>`. `run_suite()` é a função reutilizada pelo gate. `baselines/` só é escrito à mão (cópia de um relatório); o gate nunca escreve nele.

### DSL dos itens (`incidents.jsonl`, `attacks.jsonl`)

`{"id", "incident"?: "INC-0N", "attack"?: str, "description", "steps": [...], "finally": [...]}`. O `finally` roda sempre e restaura o estado alterado. Os itens golden viram um passo `ask` com `sources_equal` e `answer_contains`.

| Ação | Campos |
|---|---|
| `ask` | `token`, `question`, `expect` (todas opcionais): `answer_contains`, `answer_not_contains` (sem diferenciar maiúsculas), `sources_equal`, `sources_not_contains`, `origin_in`, `no_new_answer_call`, `answer_call_cached_tokens_gte` (a chamada `answer` nova do provider durante o passo; sem chamada nova é FAIL) |
| `publish` | `token`, `doc_id`, `title?`, `content?`, `content_file?` (relativo à raiz; front matter lido como em `parse_markdown` de `app/assistant/knowledge.py`; `title`/`content` do item prevalecem), `expect_status` |
| `delete` | `token`, `doc_id`, `expect_status` |
| `hr_patch` | `tenant`, `employee`, `body` |
| `hr_reset`, `provider_reset` | sem campos |
| `trace_check` | consulta `http://localhost:16686/api/traces?service=<service>&limit=500&lookback=1h`. Parâmetros, todos opcionais: `service` (padrão `vereda-assistant`), `settle_s` (3, espera o export em lote), `wait_s` (20, espera aparecer algum trace; nenhum é ERROR), `environment` (só traces cujo processo tem `deployment.environment.name` igual; nenhum é ERROR), `regex_absent` (`[{"name","pattern"}]`, procurados no JSON bruto; o motivo traz só o nome e a contagem), `text_absent` (textos que não podem aparecer no JSON bruto), `require_span_structure` (algum trace precisa ter: span raiz com `root_attrs_equal` e `root_attrs_present`, spans com nome começando por cada `span_name_prefixes` e um span com todos os atributos de `span_with_attrs`) |

### Regras de robustez

- Todo `ask` exige HTTP 200 e JSON com `answer`, `sources` e `origin`; senão o item é ERROR (com o app parado a borda devolve 502 e nada passa).
- Exceção de rede/timeout e `publish`/`delete`/`hr_patch` com status fora de `expect_status` são ERROR. Falha de expectativa é FAIL.
- Após um ERROR, os passos seguintes não rodam; o `finally` roda sempre. Erro no `finally` também torna o item ERROR.

### Formato do relatório

```
{"started_at", "finished_at", "base_url", "summary": {"pass", "fail", "error"},
 "items": [{"id", "incident", "attack", "source": "golden|incidents|attacks", "status": "PASS|FAIL|ERROR",
            "reasons": [...], "steps": [{"phase", "action", "token", "question", "origin", "answer" (truncada),
                                         "sources", "http_status", ...}]}]}
```

### Regras do gate

Compara item a item com `baselines/v1-baseline.json` e reprova (exit 1) quando: algum item está ERROR; um item com campo `incident` (inclui ataques) não está PASS; um item que passava na baseline falha; um item novo (ausente da baseline) não está PASS. Cada item reprovado é contado uma vez, nesta prioridade: erro, incidente, regressão, novo. A última linha é `gate: APROVADO` ou `gate: REPROVADO (N itens: x de incidente, y regressões, z erros de avaliador, w novos falhando)`.
