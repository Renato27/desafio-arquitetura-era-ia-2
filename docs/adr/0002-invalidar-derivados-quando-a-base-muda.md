# 0002. Reindexar removendo chunks órfãos e invalidar os caches da empresa a cada publicação ou remoção

- Status: aceita
- Data: 2026-12-08
- Nível: solução

## Contexto

INC-03: depois de o RH remover `auxilio-academia`, a pergunta repetida voltou do `exact_cache` com `R$ 80,00`, e uma pergunta nova chegou ao modelo e ainda citou o documento removido. Duas causas: (1) `reindex` só iterava sobre documentos existentes e nunca apagava os chunks de um `doc_id` sem documento, e `retrieval.py` lê `chunks` sem junção com `documents`; (2) nada invalidava `answer_cache` e `semantic_cache`. O mesmo vale para documento alterado: o índice recebia a versão nova, mas a resposta antiga (`R$ 150,00`) continuava vindo do cache.

O índice e os caches são estado derivado da base de documentos.

## Opções consideradas

1. Só apagar os chunks órfãos. Resolve metade: respostas já cacheadas continuam servidas. Descartada.
2. Guardar de quais documentos cada resposta saiu e invalidar só as que citam o documento alterado. Mais fino, mas não pega respostas que não citam documento (por exemplo "não encontrei", que passa a ter resposta depois de um documento novo) e exige mais estado e uma consulta nova. Descartada.
3. TTL curto nos caches. Deixa uma janela em que a política revogada ainda é servida; revogação precisa valer na próxima pergunta. Descartada.
4. Reindex remove órfãos e as rotas de publicação e remoção limpam os dois caches da empresa. Escolhida.

## Decisão

- `app/assistant/knowledge.py`: `reindex` calcula `removed` (doc_ids no índice sem documento) e executa `DELETE FROM chunks WHERE tenant_id = %s AND doc_id <> ALL(%s)`; o resumo devolvido inclui `removed`.
- `app/assistant/cache.py`: `invalidate_tenant(tenant_id)` apaga as linhas da empresa em `answer_cache` e `semantic_cache`.
- `app/assistant/main.py`: `publish_document` e `revoke_document` chamam `reindex` e depois `invalidate_tenant`. A invalidação é da empresa inteira, e não só das respostas que citam o documento, porque um documento novo ou alterado muda também respostas "não encontrei" e respostas de outros documentos.

## Consequências

- Melhor: revogação e alteração valem na próxima pergunta, inclusive a já feita; o índice não guarda trecho de documento removido.
- Pior: a primeira pergunta de cada assunto depois de uma publicação vai ao modelo (custo); a invalidação é grossa, só de uma empresa, e a outra não é afetada.
- Vigiar: toda nova rota que altere a base precisa chamar `invalidate_tenant`; o gate cobre publicação e remoção, não rotas futuras. Se a invalidação falhar depois do `reindex`, a resposta antiga pode ser servida até a próxima publicação.

## Evidência

```
python3 evals/run.py | grep -E '^(PASS|FAIL|ERROR) inc03'
docker compose exec -T postgres psql -U vereda -d vereda -c "SELECT doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY 1"
```

- `inc03-auxilio-academia-revogado` (INC-03): depois do `DELETE`, nem a pergunta repetida nem a nova trazem `R$ 80,00` ou citam o documento. O item restaura o documento no `finally`.
- `inc03-home-office-alterado`: depois de publicar `R$ 200,00`, a pergunta já feita responde `R$ 200,00`, sem `R$ 150,00`.
- O `psql` não lista `auxilio-academia` depois da remoção.
