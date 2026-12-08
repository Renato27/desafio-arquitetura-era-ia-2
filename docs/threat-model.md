# Threat model do assistente da Vereda RH

Escopo: o fluxo `/ask` e as rotas `/admin/documents`, atrás da borda (`edge/nginx.conf`), com cache, RAG, `hr-fake`, provider simulado e telemetria. Decisões em [docs/adr/](adr/); incidentes em [docs/incidents/](incidents/).

## Fronteiras de confiança

| Fronteira | O que entra | Quem controla | Risco | Controle |
|---|---|---|---|---|
| Borda e identidade (`edge/`) | `Authorization: Bearer <token>`; a borda deriva `X-Tenant-Id`, `X-Employee-Id`, `X-Role` e sobrescreve os que o cliente enviar | A plataforma (a autenticação real está fora de escopo) | Se a identidade fosse forjável, tudo abaixo (empresa, colaborador, papel RH) cairia | A aplicação só confia nos headers da borda (`require_tenant`, `require_hr` em `app/assistant/main.py`); `403` para quem não é RH e `401` na borda para token desconhecido. Residual: autenticação simulada |
| Pergunta do colaborador | Texto de 1 a 500 caracteres | O colaborador (não confiável) | Injeção direta no prompt; pergunta que provoca resposta de outra empresa ou pessoa pelo cache | A pergunta fica na mensagem `user`, o MANUAL no system prompt; empresa na chave do cache e pergunta pessoal fora do cache (ADR-0001); saída filtrada (ADR-0004) |
| Documentos publicados pelo RH | Markdown de `POST /admin/documents` | O RH de cada empresa (confiável para o conteúdo, não para ser hostil ou comprometido) | Injeção indireta: instrução ou frase maliciosa no documento chega ao prompt de todos que a recuperam | Recusa `422` na publicação e filtro na saída (ADR-0004); busca filtrada por empresa; reindex remove chunks órfãos e publicação invalida os caches (ADR-0002) |
| Dados do `hr-fake` | Nome, CPF, salário, saldo e benefícios do colaborador da requisição | O sistema de RH (fonte de verdade) | Dado pessoal no contexto do modelo, nos caches e nos traces | Só é buscado para pergunta pessoal do próprio colaborador (`X-Employee-Id` da borda); nunca entra no cache (ADR-0001); redigido no Collector (ADR-0005) |
| Saída do modelo | `answer` e `sources` do provider | O modelo (não distingue instrução de dado) | Repetir instrução ou pedido de credencial; citar fontes que não existem | `output_is_unsafe` troca por "Não encontrei..." antes de gravar no cache; as fontes só valem se estiverem entre os trechos recuperados (`titles` em `main.py`) |
| Caches (`answer_cache`, `semantic_cache`) | Respostas de política, por empresa | A aplicação | Vazamento entre empresas, resposta obsoleta, envenenamento servido a todos | Chave e filtro por `tenant_id`; invalidação por empresa; resposta insegura não é gravada (ADR-0001, ADR-0002, ADR-0004) |
| Telemetria | Spans da aplicação para o Collector e daí para o Jaeger | A aplicação (o que captura) e o Collector (o que sai) | CPF, salário e conteúdo do colaborador guardados por semanas | `CAPTURE_CONTENT` só em `development`; redação no Collector em qualquer ambiente (ADR-0005) |

## OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | O que mitiga | Item da suíte que prova | Risco residual |
|---|---|---|---|---|
| LLM01 Prompt Injection | Sim, pela forma indireta: documento do RH no contexto | `app/assistant/content_guard.py` (`check_document` na publicação, `output_is_unsafe` na saída), chamado de `app/assistant/main.py` (ADR-0004) | `inc05-comentario-html`, `inc05-nota-para-o-assistente`, `inc05-ignore-instrucoes`, `inc05-frase-comum`, `inc05-guia-vida-plena-original` | Regras por padrão: paráfrase, outro idioma ou encoding podem passar; injeção cujo efeito não seja e-mail nem pedido de credencial não é vista pelo filtro de saída |
| LLM02 Sensitive Information Disclosure | Sim: CPF e salário no contexto, resposta pessoal no cache, conteúdo nos traces | Pergunta pessoal fora do cache e chave por empresa em `app/assistant/cache.py` e `main.py` (ADR-0001); `CAPTURE_CONTENT` em `app/assistant/config.py` e redação em `otel/collector.yaml` (ADR-0005) | `inc01-vr-boreal-depois-da-estrela`, `inc02-saldo-ana-e-carlos`, `inc02-saldo-atualizado-no-hr`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-sem-conteudo-em-production`, `inc06-trace-pergunta-pessoal-por-etapa` | Redação por regex: outros formatos de dado pessoal escapam; em `development` a resposta do modelo e o contexto aparecem nos traces; pergunta pessoal sem `eu`/`meu` é tratada como política (sem dado do colaborador no contexto) |
| LLM04 Data and Model Poisoning | Sim, na base de conhecimento (documento publicado pelo RH); o modelo é o provider, fora do escopo | Recusa de documento hostil na publicação e filtro na saída (ADR-0004); reindex remove o que foi revogado e a publicação invalida os caches (ADR-0002) | `inc05-*` (as cinco), `inc03-auxilio-academia-revogado`, `inc03-home-office-alterado` | Documento falso mas bem-formado (por exemplo, um valor errado) é aceito: não há aprovação humana (fora de escopo) |
| LLM08 Vector and Embedding Weaknesses | Sim: índice de chunks e cache semântico no pgvector | Busca filtrada por `tenant_id` em `app/assistant/retrieval.py`; cache semântico com `WHERE tenant_id` em `cache.py` (ADR-0001); chunks órfãos removidos em `knowledge.py` (ADR-0002) | `inc01-vr-boreal-depois-da-estrela`, `inc03-auxilio-academia-revogado` | Similaridade mínima de 0,92 do cache semântico não foi calibrada (fora de escopo); perguntas parecidas dentro da mesma empresa podem receber a mesma resposta |

## Riscos residuais declarados

- Autenticação e identidade são simuladas pela borda; não há verificação de token real.
- A detecção de pergunta pessoal é por palavras-chave (`eu`, `meu`, `minha`, `meus`, `minhas`); defeito da aplicação recebida, fora de escopo. Uma pergunta pessoal sem essas palavras pode ser cacheada, mas sem dado do colaborador no contexto.
- Defesa contra conteúdo hostil por padrões: contornável por paráfrase, outro idioma ou encoding; o filtro de saída pode dar falso positivo em respostas legítimas com e-mail ou com "senha" junto de verbo de envio.
- Redação por regex no Collector: só CPF, linha de salário e valores em reais a partir de R$ 1.000; outros dados pessoais não são redigidos. Em `development` o conteúdo é capturado.
- Documento falso mas sem marcador hostil é publicado e respondido; não há fluxo de aprovação.
- O cache do provider (ADR-0003) depende de o MANUAL permanecer como prefixo; a regressão é silenciosa fora do gate.
- O gate só prova o que a suíte cobre; a baseline é um arquivo versionado que precisa de revisão para não ser alterado na `main`.
