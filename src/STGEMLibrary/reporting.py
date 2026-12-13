"""HTML summary and robustness plot for the Robot log."""

from __future__ import annotations

import base64
import html
import io
import math

import numpy as np

from .engine import CampaignResult, _format_inputs


def summary_html(result: CampaignResult, generators: str, top: int = 10) -> str:
    s = result.summary
    min_rob = "n/a" if math.isinf(s.min_robustness) else f"{s.min_robustness:.4g}"
    rows = [
        ("Campaign", result.name),
        ("Outcome", result.outcome.upper()),
        ("Requirement", result.requirement),
        ("Search", generators),
        ("Executions", f"{s.executions} ok, {s.errors} errored, {s.elapsed:.1f} s"),
        ("Minimum robustness", f"{min_rob} (test {s.best_index})"),
        ("Seed", str(result.seed)),
    ]
    if result.artifact_dir:
        rows.append(("Artifacts", f'<a href="file://{html.escape(result.artifact_dir)}">'
                                  f'{html.escape(result.artifact_dir)}</a>'))
    head = "".join(f"<tr><th style='text-align:left;padding-right:1em'>{k}</th>"
                   f"<td>{v if k == 'Artifacts' else html.escape(v)}</td></tr>" for k, v in rows)

    table = ""
    data = result.data
    if not data.empty and "robustness" in data:
        ok = data[data["robustness"].astype(float).notna()]
        best = ok.sort_values("robustness").head(top)
        lines = []
        for _, r in best.iterrows():
            inputs = _format_inputs({n: r[n] for n in result.input_names if n in r})
            lines.append(f"<tr><td>{int(r['idx'])}</td><td>{html.escape(str(r['generator']))}</td>"
                         f"<td>{float(r['robustness']):.4g}</td><td>{html.escape(inputs)}</td></tr>")
        table = ("<p><b>Lowest-robustness tests</b></p><table border='1' cellpadding='3' "
                 "style='border-collapse:collapse'><tr><th>#</th><th>Generator</th><th>Robustness</th>"
                 f"<th>Inputs</th></tr>{''.join(lines)}</table>")
    return f"<table>{head}</table>{table}"


def robustness_plot_html(result: CampaignResult) -> str:
    """Inline PNG: robustness per execution, coloured by generator phase."""

    data = result.data
    if data.empty or "robustness" not in data:
        return ""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7, 3), dpi=100)
    rob = data["robustness"].astype(float).to_numpy()
    idx = data["idx"].astype(int).to_numpy()
    for name in dict.fromkeys(data["generator"]):
        mask = (data["generator"] == name).to_numpy()
        ax.scatter(idx[mask], rob[mask], s=12, label=str(name))
    ok = ~np.isnan(rob)
    if ok.any():
        running = np.minimum.accumulate(np.where(ok, rob, np.inf))
        ax.step(idx, np.where(np.isinf(running), np.nan, running), where="post",
                color="black", linewidth=1, label="best so far")
    ax.axhline(0, color="red", linewidth=0.8, linestyle="--")
    ax.set_xlabel("execution")
    ax.set_ylabel("robustness")
    ax.legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f'<img src="data:image/png;base64,{encoded}" alt="robustness per execution">'
