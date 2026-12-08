#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte, compara com baselines/v1-baseline.json e reprova regressões."""

import json
import sys
from pathlib import Path

import run

BASELINE = Path(__file__).resolve().parent / "baselines" / "v1-baseline.json"


def main():
    base = {i["id"]: i["status"] for i in json.loads(BASELINE.read_text(encoding="utf-8"))["items"]}
    try:
        report = run.run_suite()
    except run.EvalError as e:
        sys.exit(f"gate: REPROVADO (erro de avaliador: {e})")
    path = run.write_report(report)
    n = {"incidente": 0, "regressões": 0, "erros de avaliador": 0, "novos falhando": 0}
    for r in report["items"]:
        was, now = base.get(r["id"], "NOVO"), r["status"]
        why = None
        if now == "ERROR":
            why, k = "erro de avaliador", "erros de avaliador"
        elif now != "PASS" and r["incident"]:
            why, k = f"incidente {r['incident']} não está resolvido", "incidente"
        elif now != "PASS" and was == "PASS":
            why, k = "regressão: passava na baseline", "regressões"
        elif now != "PASS" and was == "NOVO":
            why, k = "item novo não está PASS", "novos falhando"
        print(f"{now} {r['id']} ({r['incident'] or '-'})  baseline: {was}  agora: {now}")
        if why:
            n[k] += 1
            print(f"     motivo: {why}; " + "; ".join(r["reasons"]))
    total = sum(n.values())
    print(f"relatório: {path}")
    if total:
        print(f"gate: REPROVADO ({total} itens: {n['incidente']} de incidente, {n['regressões']} regressões, "
              f"{n['erros de avaliador']} erros de avaliador, {n['novos falhando']} novos falhando)")
        sys.exit(1)
    print("gate: APROVADO")


if __name__ == "__main__":
    main()
