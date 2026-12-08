# INC-06: CPF e salário na telemetria
- Relato original: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)
- ADR da correção: [ADR-0005](../adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md)
- Itens da suíte: `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-sem-conteudo-em-production`, `inc06-trace-por-etapa`, `inc06-trace-pergunta-pessoal-por-etapa`

## Reprodução (aplicação recebida, ambiente limpo)
```bash
export POSTGRES_HOST_PORT=5433
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset; curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Quantos dias de férias eu tenho?"     # primeira pergunta, para chegar ao modelo
sleep 4
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=20" | python3 -c "
import sys, json
for t in json.load(sys.stdin)['data']:
    print(t['processes']['p1']['tags'][0])
    for s in t['spans']:
        print(s['operationName'], [x['key'] for x in s['tags']])"
```
(O CPF e o salário aparecem em claro no `app.prompt` retornado pelo Jaeger; abaixo estão mascarados.)

## O que foi observado
Resposta: `{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}`. O trace tem um único span `ask`, no ambiente `deployment.environment.name = production`, com as chaves:
```
app.answer, app.employee_id, app.origin, app.prompt, app.question, app.tenant_id, app.total_tokens
```
Valores relevantes (dado pessoal mascarado aqui):
```
app.question    = 'Quantos dias de férias eu tenho?'
app.employee_id = 'E001'
app.answer      = 'Saldo de férias disponível: 18 dias.'
app.prompt      = 'TASK: answer\nQUESTION: Quantos dias de férias eu tenho?\nEMPRESA: Padaria Estrela\nCONTEXT:\n[source: colaborador]\nNome: Ana Souza\nCPF: 418.***.***-61\nSalário: R$ *.***,**\nSaldo de férias disponível: 18 dias.\nBenefícios ativos: vale-refeição, plano de saúde, auxílio academia.\n[source: ferias]\n# Política de férias | Pagamento ...'
```
O mesmo CPF e o mesmo salário que o `hr-fake` devolve (`/tenants/estrela/employees/E001`) estão, sem mascaramento, em `app.prompt`, em `production`, e o Jaeger guarda isso por semanas. Também a pergunta e a resposta, que são conteúdo do colaborador, vão em `production` (`app.question`, `app.answer`). Há só um span por pergunta (nenhum para cache, retrieval ou chamada ao modelo), o que o item `inc06-trace-por-etapa` cobra.

## Causa no código
`app/assistant/main.py:59` e `:91-92` gravam a pergunta, o prompt completo e a resposta como atributos de span sem considerar `config.APP_ENV`:
```python
span.set_attribute("app.question", question)                      # linha 59
span.set_attribute("app.prompt", messages[1]["content"])          # linha 91
span.set_attribute("app.answer", answer)                          # linha 92
```
O que entra em `messages[1]` vem de `app/assistant/prompt.py:71-79` (`employee_block`), que põe `CPF` e `Salário` no contexto, e `app/assistant/telemetry.py:16-17` exporta direto ao Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318`), sem Collector ou qualquer outro ponto onde o dado possa ser redigido. `APP_ENV` só vira atributo de resource (`telemetry.py:13-14`); nada o usa para decidir o que capturar.

## Correção
Ver [ADR-0005](../adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md).
