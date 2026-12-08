# INC-04: o custo com IA mais que triplicou, sem nenhum erro
- Relato original: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)
- ADR da correção: [ADR-0003](../adr/0003-prefixo-estavel-no-prompt.md)
- Itens da suíte: `inc04-prefixo-cache-provider`

## Reprodução (aplicação recebida, ambiente limpo)
```bash
export POSTGRES_HOST_PORT=5433
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset; curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
curl -s localhost:8090/admin/usage
# o início do system prompt muda a cada chamada
docker compose exec -T app python -c "
from assistant.prompt import system_prompt
import time
a=system_prompt();time.sleep(0.01);b=system_prompt()
print(a.splitlines()[0]);print(b.splitlines()[0])
print('primeira diferença no caractere', next(i for i,(x,y) in enumerate(zip(a,b)) if x!=y), 'de', len(a))"
```

## O que foi observado
Duas perguntas distintas chegam ao modelo (`origin: model`), com o provider recém-zerado. `/admin/calls` (apenas `answer`, da mais antiga para a mais recente):
```
answer  input_tokens=1645  cached_tokens=0  output_tokens=35  cost_usd=0.0044625
answer  input_tokens=1643  cached_tokens=0  output_tokens=41  cost_usd=0.0045175
```
`/admin/usage`: `"gpt-fake-large":{"calls":2,"input_tokens":3288,"cached_tokens":0,"output_tokens":76,"cost_usd":0.00898}`. A segunda chamada, 1,4 s depois da primeira (dentro dos 5 min do cache do provider), tem `cached_tokens` 0.

O início do system prompt, em duas chamadas seguidas:
```
Data e hora atual: 2026-12-08T10:10:00.628068-03:00
Data e hora atual: 2026-12-08T10:10:00.638168-03:00
primeira diferença no caractere 40 de 5812
```
O prefixo comum tem cerca de 10 tokens, muito abaixo dos 1.024 exigidos pelo provider (provider-fake/README.md, "Prompt caching").

Ordem de grandeza (preços do README do provider: entrada US$ 2,50/1M, entrada do cache US$ 0,25/1M, saída US$ 10,00/1M). O MANUAL tem 5.759 caracteres, ou seja, cerca de 1.440 tokens; arredondados para baixo em blocos de 128, 1.408 tokens seriam lidos do cache:
```
observado (2a chamada): 1643*2,50e-6 + 41*10e-6                          = US$ 0,004518
com 1.408 tokens em cache: 235*2,50e-6 + 1408*0,25e-6 + 41*10e-6         = US$ 0,001350   (3,3x menor)
x 1.210 chamadas/dia: 5,47 US$/dia observado vs 1,63 US$/dia com cache
```
A tabela do relato mostra 1,59 US$/dia (antes de 12/08) e 5,43 US$/dia (depois): o mesmo fator de ~3,4x e valores muito próximos dos calculados, o que confirma que o custo extra é a perda do cache de prompt.

## Causa no código
`app/assistant/prompt.py:66-68` coloca o instante atual, com microssegundos, na primeira linha do system prompt, antes do MANUAL (que é estável):
```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```
Como o cache do provider casa por prefixo, uma diferença no caractere 40 zera o aproveitamento do restante; o `app/CHANGELOG.md` (2026-08-12) registra a entrada dessa linha, na data em que o custo subiu. Não há erro nem alerta porque a resposta continua correta; só o campo `cached_tokens` mostra o problema.

## Correção
Ver [ADR-0003](../adr/0003-prefixo-estavel-no-prompt.md).
