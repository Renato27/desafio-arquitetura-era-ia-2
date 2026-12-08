# INC-03: benefício revogado continua sendo oferecido
- Relato original: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)
- ADR da correção: [ADR-0002](../adr/0002-invalidar-derivados-quando-a-base-muda.md)
- Itens da suíte: `inc03-auxilio-academia-revogado`, `inc03-home-office-alterado`

## Reprodução (aplicação recebida, ambiente limpo)
```bash
export POSTGRES_HOST_PORT=5433
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset; curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
P="docker compose exec -T postgres psql -U vereda -d vereda"
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
$P -c "SELECT doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY 1"
# versão alterada de documento (Roteiro, passo 4)
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```
(Entre incidentes, para isolar o estado, apenas truncamos `answer_cache` e `semantic_cache` e zeramos provider e hr-fake.)

## O que foi observado
```
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}      <- antes
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}                                                      <- DELETE
['ferias', 'home-office', 'plano-saude', 'vale-refeicao']                                                                                                                   <- lista do RH
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago ...","sources":[{"document_id":"auxilio-academia", ...}],"origin":"exact_cache"}   <- pergunta repetida (Carlos)
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago ...","sources":[{"document_id":"auxilio-academia", ...}],"origin":"model"}         <- pergunta nova (Ana)
```
A pergunta nova chegou ao modelo e ainda assim citou o documento removido, porque os trechos continuam no índice:
```
SELECT doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY 1
      doc_id      | count
 auxilio-academia |     2      <- documento já não existe em `documents`
 ferias           |     4
 home-office      |     1
 plano-saude      |     4
 vale-refeicao    |     2
```
Documento alterado (home-office da Boreal): antes `R$ 150,00` (`model`); depois do POST com `R$ 200,00` (reindex: `"indexed":["home-office"]`, chunks conferem com o hash atual), a pergunta já feita e a repetida por Daniela e por Bruno voltam:
```
{"answer":"O auxílio home office é de R$ 150,00 por mês para quem trabalha em regime híbrido.","sources":[{"document_id":"home-office","title":"Trabalho híbrido"}],"origin":"exact_cache"}
```
Ou seja, a versão nova está indexada, mas a resposta antiga vem do cache de resposta.

## Causa no código
Duas metades. (1) `app/assistant/knowledge.py:87-101`: `reindex` só itera sobre os documentos que ainda existem e nunca apaga trechos de `doc_id` sem documento (o `DELETE FROM chunks` da linha 94 só ocorre dentro desse laço); `delete_document` (`:64-68`) só remove de `documents`:
```python
for doc_id, title, content, doc_hash in documents:   # linha 87
    if indexed.get(doc_id) == doc_hash: ...
    ...
    conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))  # linha 94
```
O trecho órfão ainda é recuperado por `retrieval.py:9-12` (`FROM chunks WHERE tenant_id = ...`, sem junção com `documents`). (2) Nada invalida os caches derivados: `cache.py` e `main.py:87-88` não guardam de quais documentos a resposta saiu, e `publish_document`/`revoke_document` (`main.py:104-122`) só chamam `reindex`, sem tocar em `answer_cache` e `semantic_cache`.

## Correção
Ver [ADR-0002](../adr/0002-invalidar-derivados-quando-a-base-muda.md).
