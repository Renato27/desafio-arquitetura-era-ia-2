# INC-01: colaborador da Boreal recebeu o benefício de outra empresa
- Relato original: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)
- ADR da correção: [ADR-0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- Itens da suíte: `inc01-vr-boreal-depois-da-estrela` (incidente); não regressão: `cache-mesma-empresa-outro-colaborador`

## Reprodução (aplicação recebida, ambiente limpo)
```bash
export POSTGRES_HOST_PORT=5433
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset; curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
docker compose exec -T postgres psql -U vereda -d vereda -c "\d answer_cache" -c "\d semantic_cache" -c "SELECT id, question, response FROM semantic_cache"
```

## O que foi observado
Ana (Estrela) pergunta primeiro; Bruno (Boreal), com outra grafia, recebe a mesma resposta, com o documento da Estrela, sem passar pelo modelo:
```
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```
`/admin/calls`: só uma chamada `answer` (1646 tokens de entrada) e duas de `embed`; a pergunta do Bruno gerou apenas o embedding (`embed`, 8 tokens) e nenhuma chamada `answer`.

As tabelas de cache não têm coluna de empresa (`\d answer_cache`: `cache_key, question, response, created_at`; `\d semantic_cache`: `id, question, embedding, response, created_at`), e a linha gravada é uma só, global:
```
 id |            question            | response
  2 | Qual o valor do vale-refeição? | {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 ...", "sources": [{"title": "Vale-refeição", "document_id": "vale-refeicao"}]}
```
O retrieval está correto (os documentos da Boreal não incluem `vale-refeicao`); o vazamento ocorre antes dele.

## Causa no código
`app/assistant/cache.py:15-23` (chave só pela pergunta) e `:35-44` (busca semântica sem filtro); esquema em `app/assistant/db.py:31-44`:
```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
...
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1"
```
Nem a chave exata nem a consulta semântica (similaridade mínima 0,92) conhecem a empresa; em `app/assistant/main.py:61-72` o cache é consultado antes de qualquer lógica de tenant. A resposta gerada para a Estrela é reaproveitada por qualquer empresa cuja pergunta seja igual ou parecida.

## Correção
Ver [ADR-0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md).
