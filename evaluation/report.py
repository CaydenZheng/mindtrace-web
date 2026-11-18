"""Rebuild a local run report from saved cases and traces without model calls."""
import argparse
import html
import json
import math
from pathlib import Path
import statistics


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def build_report(folder):
    metadata = load(folder / "run.json")
    if "completed_items" in metadata:
        return build_grade_report(folder, metadata)
    rows = [load(folder / "cases" / (cid + ".json")) for cid in metadata["completed_cases"]]
    traces = [load(folder / "traces" / (r["trace_id"] + ".json")) for r in rows if r.get("trace_id")]
    calls = [s for t in traces for s in t["spans"] if s["name"] == "provider_call"
             and not s["attributes"].get("dispatch_blocked")]
    known = [s["attributes"]["usage"] for s in calls if isinstance(s["attributes"].get("usage"), dict)
             and isinstance(s["attributes"]["usage"].get("total_tokens"), int)]
    times = sorted(r["client_elapsed_ms"] for r in rows)
    metrics = {"cases": len(rows), "mode": metadata["mode"], "data_role": metadata["role"],
               "provider_attempts": len(calls), "usage_known_attempts": len(known),
               "usage_unknown_attempts": len(calls) - len(known),
               "known_total_tokens": sum(u["total_tokens"] for u in known),
               "total_tokens": sum(u["total_tokens"] for u in known) if len(known) == len(calls) else None,
               "http_successes": sum(r["http_status"] < 400 for r in rows),
               "scenario_checks_passed": sum(all(r["checks"].values()) for r in rows),
               "fallbacks": sum(any(s["name"] == "output_decision" and s["attributes"].get("fallback") for s in t["spans"]) for t in traces),
               "latency_ms": {"median": statistics.median(times) if times else None,
                              "p95_nearest_rank": times[math.ceil(.95 * len(times)) - 1] if times else None},
               "author_acceptance": None, "semantic_quality": None,
               "new_live_provider_requests": metadata.get("new_live_provider_requests", 0 if metadata["mode"] != "live" else len(calls)),
               "usage_note": {"dry": "synthetic stub usage", "replay": "archived usage replayed; zero new provider calls", "live": "provider reported usage"}[metadata["mode"]]}
    (folder / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    sections = []
    for row in rows:
        case_id = html.escape(row["case_id"])
        trace_id = row.get("trace_id")
        link = f'<a href="traces/{trace_id}.json">执行trace</a>' if trace_id else "trace缺失"
        sections.append(f'<details><summary>{case_id} · HTTP {row["http_status"]} · {row["client_elapsed_ms"]} ms</summary>{link}<pre>{html.escape(json.dumps(row, ensure_ascii=False, indent=2))}</pre></details>')
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MindTrace运行报告</title>'
    page += '<style>body{font:16px system-ui;max-width:1050px;margin:40px auto;padding:0 20px;line-height:1.7;background:#fafafa;color:#222}details{padding:16px;background:white;margin:12px 0;border:1px solid #ddd;border-radius:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}a{color:#175c71}</style>'
    page += f'<h1>MindTrace运行报告</h1><p>运行模式 {html.escape(metadata["mode"])} · 数据用途 {html.escape(metadata["role"])}</p>'
    page += '<p>dry 用量来自合成替身，replay 用量来自历史响应，live 用量来自本次服务商调用。缺失作者评价保持为空。</p>'
    page += '<pre>' + html.escape(json.dumps(metrics, ensure_ascii=False, indent=2)) + '</pre>' + ''.join(sections) + '</html>'
    (folder / "report.html").write_text(page, encoding="utf-8")
    return metrics


def build_grade_report(folder, metadata):
    grade_file = folder / "grades.jsonl"
    rows = [json.loads(line) for line in grade_file.read_text(encoding="utf-8").splitlines() if line.strip()] if grade_file.exists() else []
    traces = [load(path) for path in (folder / "traces").glob("*.json")]
    usage = [trace["usage_summary"] for trace in traces if "usage_summary" in trace]
    known_tokens = sum(item["known_total_tokens"] for item in usage)
    unknown = sum(item["usage_unknown_attempts"] for item in usage)
    times = sorted(trace["elapsed_ms"] for trace in traces if "elapsed_ms" in trace)
    metrics = {
        "mode": metadata["mode"], "status": metadata["status"], "completed_items": len(rows),
        "valid_grade_items": sum(row["status"] == "valid" for row in rows),
        "invalid_grade_items": sum(row["status"] != "valid" for row in rows),
        "transport_attempts": metadata["provider_attempts"],
        "known_total_tokens": known_tokens, "usage_unknown_attempts": unknown,
        "total_tokens": None if unknown else known_tokens,
        "latency_ms": {"median": statistics.median(times) if times else None,
                       "p95_nearest_rank": times[math.ceil(.95 * len(times)) - 1] if times else None},
        "usage_note": "synthetic stub usage" if metadata["mode"] == "dry" else "provider reported usage",
    }
    (folder / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>评分执行报告</title>'
    page += '<style>body{font:16px system-ui;max-width:1000px;margin:32px auto;padding:16px;line-height:1.7}pre{white-space:pre-wrap;overflow-wrap:anywhere}details{padding:12px;border:1px solid #ccc;margin:12px 0}</style>'
    page += '<h1>评分执行报告</h1><p>valid表示评分格式与引用校验通过。dry模式分数为接口测试占位值。人评一致性另行计算。</p><pre>'
    page += html.escape(json.dumps(metrics, ensure_ascii=False, indent=2)) + '</pre>'
    for row in rows:
        page += '<details><summary>' + html.escape(row["case_id"] + ' · ' + row["status"]) + '</summary><pre>'
        page += html.escape(json.dumps(row, ensure_ascii=False, indent=2)) + '</pre></details>'
    (folder / "report.html").write_text(page + '</html>', encoding="utf-8")
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(build_report(parser.parse_args().run.resolve()), ensure_ascii=False))
