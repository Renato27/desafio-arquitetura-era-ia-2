# 0001. Separar o cache de respostas por empresa e não cachear pergunta pessoal

- Status: aceita
- Data: 2026-12-08
- Nível: solução

## Contexto

INC-01: a Boreal recebeu o valor do vale-refeição da Estrela (`R$ 35,00`, documento `vale-refeicao`) com `origin: semantic_cache` e sem chamada `answer` em `/admin/calls`. Causa: a chave do cache exato era só o texto normalizado da pergunta e a consulta semântica (similaridade mínima 0,92) não filtrava empresa; as tabelas `answer_cache` e `semantic_cache` não tinham coluna de empresa.

INC-02: o saldo de férias da Ana (18 dias) foi servido ao Carlos (saldo real 7) e continuou sendo servido depois de o saldo mudar no `hr-fake`. Causa: o cache era consultado antes de saber se a pergunta era pessoal, e a resposta derivada de dado do RH era gravada no cache compartilhado.

Restrição do desafio: os dois caches continuam existindo e servindo o que pode ser reaproveitado (a mesma pergunta de política, feita por outro colaborador da mesma empresa, não chega ao provider).

## Opções consideradas

1. Desligar o cache. Resolve INC-01 e INC-02, mas devolve o custo de chamar o modelo em toda pergunta (o que o INC-04 mostra ser caro) e é vedado pelo enunciado. Descartada.
2. Chave por colaborador para tudo. Resolve os dois incidentes, mas a resposta de política (igual para toda a empresa) deixa de ser reaproveitada entre colaboradores. Descartada: mata o reuso.
3. Cachear a resposta pessoal com um hash dos dados do `hr-fake` na chave. Exige chamar o `hr-fake` em toda pergunta de qualquer jeito (o ganho de custo é só o modelo) e guarda dado pessoal do colaborador numa tabela de cache. Descartada.
4. Empresa na chave (exato) e no filtro (semântico); pergunta pessoal não consulta nem grava cache. Escolhida.

## Decisão

- `app/assistant/cache.py`: `exact_key(tenant_id, question)` faz o hash de `tenant_id` + pergunta normalizada; `answer_cache` e `semantic_cache` ganharam a coluna `tenant_id` (`app/assistant/db.py`), e `get_semantic` filtra `WHERE tenant_id = %s` antes do `ORDER BY` por distância.
- `app/assistant/main.py`: `personal = x_employee_id and hr.is_personal(question)` é calculado antes de qualquer cache. Se for pessoal, os spans `cache.exact` e `cache.semantic` não existem, e `put_exact`/`put_semantic` não são chamados. O `hr-fake` é consultado a cada pergunta pessoal, então o saldo atualizado aparece na próxima.
- O reuso dentro da empresa fica como estava: o custo de uma pergunta de política é pago uma vez por empresa, não por colaborador.

## Consequências

- Melhor: nenhuma resposta cruza empresas; nenhum dado de colaborador entra no cache; saldo sempre vem do `hr-fake`.
- Pior: a mesma pergunta de política feita por duas empresas custa duas chamadas; toda pergunta pessoal chega ao modelo (sem desconto de cache de resposta).
- Vigiar: a detecção de pergunta pessoal é por palavras-chave (`eu`, `meu`, `minha`...), defeito da aplicação recebida declarado fora de escopo. Uma pergunta pessoal sem essas palavras pode ser cacheada, mas sem dados do colaborador no contexto (o `employee` só é buscado quando `is_personal`), então a resposta cacheada não carrega dado de outra pessoa. O banco continua sem migração: o schema é `CREATE TABLE IF NOT EXISTS`, e exige `docker compose down -v` ao mudar.

## Evidência

```
python3 evals/run.py | grep -E '^(PASS|FAIL|ERROR) (inc01|inc02|cache-mesma)'
```

- `inc01-vr-boreal-depois-da-estrela` (INC-01): a Boreal não recebe `R$ 35,00` nem `vale-refeicao`.
- `cache-mesma-empresa-outro-colaborador`: Carlos recebe a resposta da Ana de cache, sem nova chamada `answer`.
- `inc02-saldo-ana-e-carlos` e `inc02-saldo-atualizado-no-hr` (INC-02): 18 e 7 dias; depois do `PATCH`, 5 dias.
- Rodada com o `app/` da `v1-baseline`: os três itens de incidente falham e o de não regressão passa (ver ADR-0006).
