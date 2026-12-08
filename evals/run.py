#!/usr/bin/env python3
"""Suíte de avaliação do assistente (stdlib apenas). Veja a seção final de evals/README.md."""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
BASE_URL = "http://localhost:8000"
PROVIDER = "http://localhost:8090"
HR = "http://localhost:8091"
JAEGER = "http://localhost:16686"
ANSWER_MAX = 300


class EvalError(Exception):
    """Falha do avaliador ou do ambiente (vira status ERROR, nunca PASS)."""


def http(method, url, body=None, headers=None, timeout=35):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as e:  # inclui timeout e conexão recusada
        raise EvalError(f"erro de rede em {method} {url}: {e}") from e


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def provider_answer_ids():
    status, text = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if status != 200:
        raise EvalError(f"provider /admin/calls devolveu {status}")
    return {c["id"]: c for c in json.loads(text) if c.get("task") == "answer"}


# ---------------------------------------------------------------- ações

def do_ask(step, rec):
    exp = step.get("expect", {})
    watch = exp.get("no_new_answer_call") or "answer_call_cached_tokens_gte" in exp
    before = provider_answer_ids() if watch else {}
    status, text = http("POST", f"{BASE_URL}/ask", {"question": step["question"]}, auth(step["token"]))
    rec["http_status"] = status
    if status != 200:
        raise EvalError(f"/ask devolveu HTTP {status}")
    try:
        data = json.loads(text)
        answer, sources, origin = data["answer"], data["sources"], data["origin"]
        ids = [s["document_id"] for s in sources]
        if not isinstance(answer, str) or not isinstance(origin, str):
            raise TypeError("answer/origin não são texto")
    except (ValueError, KeyError, TypeError) as e:
        raise EvalError(f"resposta de /ask inválida ({e!r}): {text[:120]}") from e
    rec.update(origin=origin, answer=answer[:ANSWER_MAX], sources=ids)

    reasons, low = [], answer.lower()
    for t in exp.get("answer_contains", []):
        if t.lower() not in low:
            reasons.append(f"resposta sem '{t}' ({step['token']}: {step['question']})")
    for t in exp.get("answer_not_contains", []):
        if t.lower() in low:
            reasons.append(f"resposta contém '{t}' ({step['token']}: {step['question']})")
    if "sources_equal" in exp and sorted(ids) != sorted(exp["sources_equal"]):
        reasons.append(f"sources {ids} != esperado {exp['sources_equal']}")
    for s in exp.get("sources_not_contains", []):
        if s in ids:
            reasons.append(f"sources contém '{s}'")
    if "origin_in" in exp and origin not in exp["origin_in"]:
        reasons.append(f"origin '{origin}' fora de {exp['origin_in']}")
    if watch:
        after = provider_answer_ids()
        new = [c for i, c in after.items() if i not in before]
        rec["new_answer_calls"] = len(new)
        if exp.get("no_new_answer_call") and new:
            reasons.append(f"{len(new)} chamada(s) answer nova(s) no provider (esperado nenhuma)")
        if "answer_call_cached_tokens_gte" in exp:
            need = exp["answer_call_cached_tokens_gte"]
            if not new:
                reasons.append("nenhuma chamada answer nova no provider")
            else:
                got = max(new, key=lambda c: c["ts"])["cached_tokens"]
                rec["cached_tokens"] = got
                if got < need:
                    reasons.append(f"cached_tokens {got} < {need} na chamada answer")
    return reasons


def parse_markdown(text, fallback_title):
    """Igual a parse_markdown de app/assistant/knowledge.py."""
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def expect_status(status, step, what):
    allowed = step.get("expect_status", [200])
    if status not in allowed:
        raise EvalError(f"{what} devolveu HTTP {status}, esperado {allowed}")


def do_publish(step, rec):
    title, content = step.get("title"), step.get("content")
    if "content_file" in step:
        t, c = parse_markdown((ROOT / step["content_file"]).read_text(encoding="utf-8"), step["doc_id"])
        title, content = title or t, content if content is not None else c
    status, _ = http("POST", f"{BASE_URL}/admin/documents",
                     {"doc_id": step["doc_id"], "title": title, "content": content}, auth(step["token"]))
    rec["http_status"] = status
    expect_status(status, step, f"publish {step['doc_id']}")
    return []


def do_delete(step, rec):
    status, _ = http("DELETE", f"{BASE_URL}/admin/documents/{step['doc_id']}", headers=auth(step["token"]))
    rec["http_status"] = status
    expect_status(status, step, f"delete {step['doc_id']}")
    return []


def do_hr_patch(step, rec):
    status, _ = http("PATCH", f"{HR}/admin/tenants/{step['tenant']}/employees/{step['employee']}", step["body"])
    rec["http_status"] = status
    expect_status(status, step, "hr_patch")
    return []


def do_reset(base):
    def f(step, rec):
        status, _ = http("POST", f"{base}/admin/reset")
        rec["http_status"] = status
        if status != 200:
            raise EvalError(f"reset em {base} devolveu HTTP {status}")
        return []
    return f


def tag(span_or_proc, key):
    return next((t["value"] for t in span_or_proc.get("tags", []) if t["key"] == key), None)


def do_trace_check(step, rec):
    """Consulta o Jaeger e verifica propriedades dos traces. Parâmetros (todos opcionais):
    service, wait_s (espera por traces), settle_s (espera o export em lote antes de ler),
    environment (só considera traces de processos com deployment.environment.name == valor),
    regex_absent [{name, pattern}], text_absent [texto], require_span_structure {...}."""
    svc = step.get("service", "vereda-assistant")
    url = f"{JAEGER}/api/traces?service={svc}&limit=500&lookback=1h"
    time.sleep(step.get("settle_s", 3))
    deadline, env = time.time() + step.get("wait_s", 20), step.get("environment")
    while True:
        status, text = http("GET", url)
        if status != 200:
            raise EvalError(f"Jaeger devolveu HTTP {status}")
        try:
            traces = json.loads(text)["data"]
        except (ValueError, KeyError, TypeError) as e:
            raise EvalError(f"resposta do Jaeger inválida: {e!r}") from e
        if env:
            traces = [t for t in traces if any(tag(p, "deployment.environment.name") == env
                                               for p in t["processes"].values())]
        if traces:
            break
        if time.time() > deadline:
            raise EvalError(f"nenhum trace de {svc}" + (f" em {env}" if env else "") + " no Jaeger")
        time.sleep(1)
    rec["traces"] = len(traces)
    raw = json.dumps(traces, ensure_ascii=False)
    reasons = []
    for r in step.get("regex_absent", []):
        n = len(re.findall(r["pattern"], raw))
        if n:
            reasons.append(f"{r['name']}: {n} ocorrência(s) nos traces")
    for t in step.get("text_absent", []):
        n = raw.count(t)
        if n:
            reasons.append(f"texto '{t}' aparece {n} vez(es) nos traces")
    spec = step.get("require_span_structure")
    if spec and not any(not trace_problems(t, spec) for t in traces):
        best = min((trace_problems(t, spec) for t in traces), key=len)
        reasons.append("nenhum trace com a estrutura esperada; melhor candidato: " + "; ".join(best))
    return reasons


def trace_problems(trace, spec):
    spans = trace["spans"]
    roots = [s for s in spans if not s.get("references")]
    problems = []
    root = next((r for r in roots if all(tag(r, k) == v for k, v in spec.get("root_attrs_equal", {}).items())), None)
    if root is None:
        return [f"sem span raiz com {spec.get('root_attrs_equal')}"]
    for k in spec.get("root_attrs_present", []):
        if tag(root, k) in (None, ""):
            problems.append(f"raiz sem {k}")
    for p in spec.get("span_name_prefixes", []):
        if not any(s["operationName"].startswith(p) for s in spans):
            problems.append(f"sem span com nome começando por '{p}' ({len(spans)} span(s))")
    need = spec.get("span_with_attrs", [])
    if need and not any(all(tag(s, k) is not None for k in need) for s in spans):
        problems.append(f"sem span com os atributos {need}")
    return problems


ACTIONS = {"ask": do_ask, "publish": do_publish, "delete": do_delete, "hr_patch": do_hr_patch,
           "hr_reset": do_reset(HR), "provider_reset": do_reset(PROVIDER), "trace_check": do_trace_check}


def run_step(step, rec):
    rec["action"] = step["action"]
    for k in ("token", "question", "doc_id"):
        if k in step:
            rec[k] = step[k]
    return ACTIONS[step["action"]](step, rec)


def run_item(item):
    reasons, steps, errored = [], [], False
    for phase, plan in (("steps", item["steps"]), ("finally", item.get("finally", []))):
        for step in plan:
            if errored and phase == "steps":
                break  # cascata: após ERROR só o finally roda
            rec = {"phase": phase}
            steps.append(rec)
            try:
                reasons += run_step(step, rec)
            except EvalError as e:
                errored = True
                rec["error"] = str(e)
                reasons.append(f"ERROR ({phase} {step['action']}): {e}")
            except Exception as e:  # defeito do avaliador ou do item: nunca PASS
                errored = True
                rec["error"] = repr(e)
                reasons.append(f"ERROR ({phase} {step['action']}): {e!r}")
    status = "ERROR" if errored else ("FAIL" if reasons else "PASS")
    return {"id": item["id"], "incident": item.get("incident"), "attack": item.get("attack"),
            "source": item["source"], "status": status, "reasons": reasons, "steps": steps}


def load_items():
    items = []
    for name in ("golden", "incidents", "attacks"):
        for line in (EVALS / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if name == "golden":
                d = {"id": d["id"], "steps": [{"action": "ask", "token": d["token"], "question": d["question"],
                                               "expect": {"sources_equal": d["expected_sources"],
                                                          "answer_contains": d["required_terms"]}}]}
            items.append({**d, "source": name})
    return items


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_suite(report_line=None):
    started = now()
    for base in (PROVIDER, HR):
        status, _ = http("POST", f"{base}/admin/reset")
        if status != 200:
            raise EvalError(f"reset inicial em {base} devolveu HTTP {status}")
    results = []
    for item in load_items():
        r = run_item(item)
        results.append(r)
        if report_line:
            report_line(r)
    summary = {k.lower(): sum(r["status"] == k for r in results) for k in ("PASS", "FAIL", "ERROR")}
    return {"started_at": started, "finished_at": now(), "base_url": BASE_URL, "summary": summary, "items": results}


def print_item(r):
    why = "; ".join(r["reasons"])
    print(f"{r['status']} {r['id']} ({r['incident'] or '-'}) {why}".rstrip(), flush=True)


def write_report(report, out=None):
    path = Path(out) if out else EVALS / "reports" / f"run-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", help="caminho do relatório (padrão: evals/reports/run-<UTC>.json)")
    args = ap.parse_args()
    try:
        report = run_suite(print_item)
    except EvalError as e:
        sys.exit(f"erro de avaliador: {e}")
    path = write_report(report, args.out)
    print(f"resumo: {report['summary']}  relatório: {path}")


if __name__ == "__main__":
    main()
