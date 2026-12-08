# 0006. Gate por comparação pareada com a baseline, local e no CI

- Status: aceita
- Data: 2026-12-08
- Nível: corporativa

## Contexto

Os seis incidentes responderam `200`: nenhum monitoramento tradicional os vê. A suíte (`evals/`) tem avaliadores determinísticos em código; falta a regra que decide quando uma versão não pode ser aceita. Uma média com limiar não diz o que piorou e deixa um item crítico quebrar enquanto a média sobe.

## Opções consideradas

1. Média de itens passando com limiar (0,80). Descartada: esconde qual item caiu; permite quebrar um item de incidente e passar.
2. Reprovar qualquer falha, sem baseline. Descartada: na aplicação recebida os itens de incidente já falham por definição, e o gate não distinguiria regressão de dívida conhecida.
3. Comparação pareada item a item com `evals/baselines/v1-baseline.json`, mais regras próprias para incidente, erro e item novo. Escolhida.

## Decisão

`evals/gate.py` roda a suíte (`run.run_suite()`), grava o relatório e reprova (exit 1) quando, por item:

- o status é `ERROR` (avaliador quebrado nunca conta como aprovado: HTTP diferente de 200 no `/ask`, JSON inválido, erro de rede ou serviço fora do ar viram `ERROR`);
- o item tem campo `incident` (inclui os ataques) e não está `PASS`;
- o item passava na baseline e agora falha (regressão);
- o item não existe na baseline (novo) e não está `PASS`.

Cada item reprovado conta uma vez, nessa prioridade. A saída lista `<status> <id> (<incidente>)  baseline: X  agora: Y` e, para cada reprovado, o motivo. A última linha é `gate: APROVADO` ou `gate: REPROVADO (N itens: ...)`.

A baseline nunca é regenerada na `main`; o gate nunca escreve nela. O workflow `.github/workflows/gate.yml` roda os testes unitários e o gate em todo `push` e `pull_request`, a partir de ambiente limpo.

## Consequências

- Melhor: cada reprovação aponta o item e o motivo; não dá para compensar um item quebrado com outros; infraestrutura fora do ar reprova em vez de passar.
- Pior: itens novos exigem `PASS` desde o primeiro dia; a suíte roda inteira a cada execução.
- Vigiar: o gate depende de ambiente limpo (`docker compose down -v`), porque a suíte assume bancos vazios; os avaliadores são regras sobre o que o código observa, e um defeito que nenhum item cobre passa. A baseline é um arquivo versionado: alterá-la na `main` enfraquece o gate (precisa ser pego em revisão).

## Evidência

Três rodadas medidas, todas a partir de ambiente limpo:

```
docker compose down -v && docker compose up -d --build --wait && python3 evals/gate.py
  gate: APROVADO                      (todos os itens PASS; 28 desde o item novo do INC-06)
git checkout --no-overlay v1-baseline -- app   (compose e otel da main)
  gate: REPROVADO (14 itens: 14 de incidente, 0 regressões, 0 erros de avaliador, 0 novos falhando)
docker compose stop app && python3 evals/gate.py
  gate: REPROVADO (28 itens: 0 de incidente, 0 regressões, 28 erros de avaliador, 0 novos falhando)
```

Na segunda rodada, `inc06-sem-cpf-e-salario-no-jaeger` passa porque a redação está no Collector (ADR-0005). Na terceira, nenhum item passa por não ter ouvido o `app`: o `ERROR` não vira `PASS`. A reprovação no CI vem do branch `demo/reverte-correcao-inc01`, que desfaz a chave por empresa do cache.
