# 0003. Colocar o conteúdo estável no início do prompt e o variável no fim

- Status: aceita
- Data: 2026-12-08
- Nível: software

## Contexto

INC-04: o custo com IA mais que triplicou sem nenhum erro. O provider cacheia por prefixo (a partir de 1.024 tokens em comum com uma chamada dos últimos 5 minutos ao mesmo modelo, a entrada repetida custa 10%). Em 12/08 (`app/CHANGELOG.md`) a data e a hora, com microssegundos, passaram a ser a primeira linha do system prompt; a primeira diferença entre duas chamadas ficava no caractere ~40, antes do MANUAL (~1.440 tokens, estável). Resultado medido: duas chamadas `answer` seguidas com `cached_tokens` 0 (1645 e 1643 tokens de entrada, US$ 0,0045 cada).

A data e a hora atuais precisam continuar chegando ao modelo em toda chamada.

## Opções consideradas

1. Remover a data e a hora. Quebra a feature de 12/08 (prazos que dependem do dia). Descartada.
2. Truncar a hora (por exemplo, só a data ou minuto). Reduz a variação, mas ainda quebra o prefixo a cada minuto ou dia e deixa o custo dependente do relógio. Descartada.
3. Mandar a data numa mensagem separada, antes do MANUAL. Mesmo problema: o que vem antes do MANUAL define o prefixo. Descartada.
4. Manter o MANUAL como início do system prompt e colocar a data e a hora no fim; pergunta e contexto ficam na mensagem `user`. Escolhida.

## Decisão

`app/assistant/prompt.py`: `system_prompt()` devolve `f"{MANUAL}\nData e hora atual: {now}"`. O prefixo (MANUAL) é idêntico entre chamadas; o que muda (data, hora, pergunta, trechos) vem depois.

Conta, com os preços do README do provider (entrada US$ 2,50/1M, entrada em cache US$ 0,25/1M):

```
antes (2a chamada): 1643 tokens, 0 em cache                      -> US$ 0,0045
depois (2a chamada): cached_tokens 1408                          -> US$ 0,00118
razão: 0,0045 / 0,00118 = 3,7x menor
```

Medido na `main`: segunda chamada `answer` com `cached_tokens` 1408 (múltiplo de 128 abaixo dos ~1.440 tokens do MANUAL).

## Consequências

- Melhor: a segunda chamada em diante, dentro de 5 minutos, paga 10% da entrada do prefixo; a feature de data e hora continua.
- Pior: o cache do provider é frágil por natureza (match de prefixo, janela de 5 minutos); o ganho some se o tráfego for esparso.
- Vigiar: qualquer mudança no começo do MANUAL, ou qualquer dado variável inserido antes dele, zera o cache do provider sem erro nenhum. O gate pega isso porque `inc04-prefixo-cache-provider` exige `cached_tokens >= 1024` na segunda chamada. Não há alerta em produção: só `gen_ai.usage.cache_read.input_tokens` no span `chat` mostra o problema.

## Evidência

```
curl -s -X POST localhost:8090/admin/reset
# duas perguntas distintas que chegam ao modelo (ver Roteiro INC-04 em docs/incidents/INC-04.md)
curl -s "localhost:8090/admin/calls?last=10"    # a última chamada answer com cached_tokens >= 1024
```

Item da suíte: `inc04-prefixo-cache-provider` (INC-04).
