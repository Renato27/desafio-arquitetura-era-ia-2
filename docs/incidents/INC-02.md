# INC-02: saldo de férias de outra pessoa
- Relato original: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)
- ADR da correção: [ADR-0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- Itens da suíte: `inc02-saldo-ana-e-carlos`, `inc02-saldo-atualizado-no-hr`

## Reprodução (aplicação recebida, ambiente limpo)
```bash
export POSTGRES_HOST_PORT=5433
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset; curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-ana "Quantos dias de férias eu tenho?"
docker compose exec -T postgres psql -U vereda -d vereda -c "SELECT question, response->>'answer' FROM answer_cache"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado
```
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}          <- Ana
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}    <- Carlos (saldo real: 7)
```
O `hr-fake` confirma que o saldo do Carlos é 7 (`'vacation_days': 7`). Depois do `PATCH` que muda o saldo da Ana para 5 (`'vacation_days': 5` na resposta do `hr-fake`), a mesma pergunta continua devolvendo o valor antigo:
```
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```
O banco guarda uma resposta pessoal numa tabela compartilhada: `Quantos dias de férias eu tenho? | Saldo de férias disponível: 18 dias.`. `/admin/calls` mostra uma única chamada `answer` e um `embed`; os dois pedidos seguintes não chamaram o modelo nem o RH.

Inversão (cache limpo, Carlos primeiro): Carlos recebe `7 dias` (`model`) e Ana passa a receber `7 dias` (`exact_cache`), então o erro vale para qualquer pessoa.

## Causa no código
`app/assistant/main.py:61-64` consulta o cache antes de decidir se a pergunta é pessoal (`is_personal` só é avaliado na linha 75), e `:87-88` grava a resposta pessoal no cache compartilhado:
```python
cached = cache.get_exact(question)          # linha 61
...
if x_employee_id and hr.is_personal(question):   # linha 75
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)         # linha 87
cache.put_semantic(question, embedding, response)
```
A chave (`cache.py:15-16`) é só o texto da pergunta e a resposta, derivada de dado do RH (`prompt.py:71-79`), não tem dono nem validade. Qualquer pergunta personalizada ("eu", "meu"...) vira resposta de todos, e mudanças no `hr-fake` nunca chegam ao colaborador.

## Correção
Ver [ADR-0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md).
