# 0005. Telemetria pelo Collector, com captura por ambiente e redação na última barreira

- Status: aceita
- Data: 2026-12-08
- Nível: corporativa

## Contexto

INC-06: em `production`, o único span `ask` carregava `app.question`, `app.prompt` e `app.answer`; o prompt tinha o CPF e o salário do colaborador em claro (vindos do `hr-fake`), guardados no Jaeger por semanas. A aplicação exportava direto ao Jaeger, sem ponto onde redigir, e `APP_ENV` não decidia nada. Havia um span por pergunta, sem etapas.

Duas necessidades ao mesmo tempo: o suporte precisa ver o que o assistente recebeu; o DPO precisa que CPF e salário não fiquem espalhados.

## Opções consideradas

1. Nunca capturar conteúdo. Protege, mas o suporte perde o que precisava ver em desenvolvimento. Descartada.
2. Redigir só na aplicação. Protege do que a aplicação lembra de redigir, não do que alguém capturar por engano amanhã. Descartada como única barreira.
3. Capturar sempre e confiar só na redação do Collector. Põe pergunta e resposta do colaborador em `production`. Descartada.
4. Captura decidida por ambiente num ponto só, e Collector como único caminho para o backend, com redação. Escolhida.

## Decisão

- `app/assistant/config.py`: `CAPTURE_CONTENT = APP_ENV == "development"`, a única decisão. Em `production`, nenhum atributo de conteúdo; em `development`, `app.question`, `app.answer`, `gen_ai.input.messages` e `gen_ai.output.messages`.
- `compose.yaml`: a aplicação exporta para `http://otel-collector:4318`; só o `otel-collector` exporta ao Jaeger. `APP_ENV` vem de `${APP_ENV:-production}`.
- `otel/collector.yaml`: o processador `transform/redact` (antes do `batch`) reescreve todo atributo de span e de evento de span: CPF vira `***.***.***-**`, a linha `Salário: ...` vira `Salário: [REDACTED]` e valores em reais a partir de R$ 1.000 (com separador de milhar) viram `R$ [REDACTED]`.
- Spans por etapa e GenAI semconv: `ask` (raiz), `cache.exact`, `embedding`, `cache.semantic`, `hr.employee`, `retrieval.search`, `chat gpt-fake-large` (`app/assistant/main.py`, `app/assistant/llm.py`).

## Consequências

- Melhor: o suporte vê as mensagens enviadas ao modelo em `development`; nada de conteúdo em `production`; CPF e salário não chegam ao Jaeger em nenhum ambiente, nem se o código capturar por engano. Prova medida: rodada com o `app/` da `v1-baseline` e o compose/otel da `main` reprovou 14 itens, mas `inc06-sem-cpf-e-salario-no-jaeger` passou, porque a redação está no Collector.
- Pior: mais um serviço no caminho dos traces; a aplicação depende de o Collector estar de pé na subida (`depends_on`), e sem ele não há traces.
- Vigiar, riscos residuais: a redação é por regex, então outros formatos de dado pessoal (RG, telefone, e-mail, salário fora dos padrões) escapam; em `development` a resposta do modelo e o contexto aparecem nos traces, por isso a captura só vale lá. A regra de "valores a partir de R$ 1.000" também redige valores de política (por exemplo, um benefício acima desse valor) nos atributos capturados.

## Evidência

```
python3 evals/run.py | grep -E '^(PASS|FAIL|ERROR) inc06'
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}' | wc -l   # 0
```

- `inc06-sem-cpf-e-salario-no-jaeger`: nenhum CPF nem salário no JSON dos traces.
- `inc06-sem-conteudo-em-production`: o texto da pergunta não aparece nos traces de `production`.
- `inc06-trace-por-etapa`: um trace com raiz (`app.tenant_id`, `app.origin`), spans `cache*` e `retrieval*` e o span da chamada com os quatro atributos `gen_ai.*`.
- `inc06-trace-pergunta-pessoal-por-etapa`: o mesmo para uma pergunta pessoal respondida pelo modelo (raiz com `app.personal` verdadeiro); os spans `cache.exact` e `cache.semantic` existem sempre, com `app.cache.result` = `hit`, `miss` ou `bypass` (`app.cache.bypass_reason=personal`, sem consultar o cache).
- Em `development` (`APP_ENV=development docker compose up -d --wait app`), o span `chat gpt-fake-large` traz `gen_ai.input.messages` com "Data e hora atual: ..." e `CPF: ***.***.***-**`, `Salário: [REDACTED]`.
