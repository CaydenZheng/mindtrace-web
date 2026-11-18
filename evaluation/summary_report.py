"""Small local HTML/Markdown summaries used by the evaluation commands."""
import html
from pathlib import Path


def display(value):
    if value is None:
        return "暂无数据"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def percent(numerator, denominator):
    return f"{numerator}/{denominator} · {numerator / denominator:.1%}" if denominator else "0/0 · 暂无样本"


def write_summary(folder, title, introduction, sections):
    markdown = [f"# {title}", "", introduction, ""]
    body = [f"<h1>{html.escape(title)}</h1><p>{html.escape(introduction)}</p>"]
    for heading, headers, rows, note in sections:
        markdown += [f"## {heading}", "", "| " + " | ".join(headers) + " |", "| " + " | ".join(['---'] * len(headers)) + " |"]
        body.append(f"<section><h2>{html.escape(heading)}</h2><div class='table-scroll'><table><thead><tr>" + ''.join(f"<th>{html.escape(label)}</th>" for label in headers) + "</tr></thead><tbody>")
        for row in rows:
            cells = [display(value) for value in row]
            markdown.append('| ' + ' | '.join(value.replace('|', '\\|').replace('\n', ' ') for value in cells) + ' |')
            body.append('<tr>' + ''.join(f'<td>{html.escape(value)}</td>' for value in cells) + '</tr>')
        body.append('</tbody></table></div>')
        if note:
            body.append(f'<p class="note">{html.escape(note)}</p>')
            markdown += ['', note]
        markdown.append('')
        body.append('</section>')
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    page += '<title>' + html.escape(title) + '</title><style>body{font:16px system-ui,sans-serif;max-width:1060px;margin:40px auto;padding:0 20px;line-height:1.7;background:#f7f8fa;color:#20252b}h1{font-size:28px}h2{font-size:20px}section{background:#fff;border:1px solid #dfe3e8;border-radius:12px;padding:20px;margin:20px 0}.table-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;border-bottom:1px solid #e1e5e9;padding:10px;vertical-align:top}th{background:#f2f4f6}.note{color:#52606d;font-size:14px}a{color:#185f8d}@media(max-width:600px){body{padding:0 12px;margin:20px auto}section{padding:12px}td,th{padding:8px}}@media(prefers-color-scheme:dark){body{background:#15181d;color:#e5e9ef}section{background:#1e232b;border-color:#414956}th{background:#272e38}th,td{border-color:#414956}.note{color:#b8c2ce}a{color:#85bfff}}</style><body>'
    links = '<a href="metrics.json">指标 JSON</a> · <a href="report.md">报告 Markdown</a> · <a href="sources.json">来源与口径</a>'
    if Path(folder, 'review.html').exists():
        links += ' · <a href="review.html">新旧输出复核</a>'
        markdown += ['[新旧输出复核](review.html)', '']
    page += ''.join(body) + '<p>' + links + '</p></body></html>'
    Path(folder, 'report.html').write_text(page, encoding='utf-8')
    Path(folder, 'report.md').write_text('\n'.join(markdown), encoding='utf-8')
