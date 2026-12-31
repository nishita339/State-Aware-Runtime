"""Rebuild the offline roadmap with the bundled study results."""
import csv
import html
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
data = root/"recovery_results"
with (data/"summary.csv").open(encoding="utf8") as f:
    totals = list(csv.DictReader(f))
examples = json.loads((data/"examples.json").read_text(encoding="utf8"))
export = dict(cases={k:v["metrics"] for k,v in examples.items()}, totals=totals)
commands = (root/"linux_check.sh").read_text().split("\n",1)[1].strip()
out = (root/"recovery_lab"/"roadmap.template.html").read_text(encoding="utf8")
out = out.replace("__COMMANDS__",html.escape(commands)).replace(
    "__DATA__",json.dumps(export, separators=(",", ":")).replace("</","<\\/"))
(root/"VeriSense-Roadmap.html").write_text(out,encoding="utf8", newline="\n")
