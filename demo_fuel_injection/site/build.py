"""Fill template.html with the demo data and sources, and write the web pages.

Run after extract_data.py. Writes:
- website/ in the repository: the standalone page with Robot's log and report;
- $RESULTS/demo_fuel_injection/site/: the page without a document skeleton,
  for hosts that supply their own, with the same log and report.
$RESULTS defaults to results/ in the repository, as in run_demo.sh.
"""
import json
import os
from datetime import date
from pathlib import Path

site = Path(__file__).resolve().parent
repo = site.parents[1]
results = Path(os.environ.get("RESULTS", repo / "results")) / "demo_fuel_injection"
data = (results / "data.json").read_text()
py = (repo / "demo_fuel_injection/fuel_injection.py").read_text()
robot = (repo / "demo_fuel_injection/fuel_injection.robot").read_text()


def js_string(text):
    # JSON is valid JS; also keep "</script>" from closing the tag.
    return json.dumps(text).replace("</", "<\\/")


html = (site / "template.html").read_text()
html = (html.replace("__DATA__", data.replace("</", "<\\/"))
            .replace("__PY__", js_string(py))
            .replace("__ROBOT__", js_string(robot))
            .replace("__RUN_DATE__", date.today().strftime("%-d %B %Y")))

# Standalone copy for the local filesystem: the published page gets its
# document skeleton from the host, a local file needs its own.
head, _, body = html.partition("</style>")
standalone = ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
              "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n"
              + head + "</style>\n</head>\n<body>\n" + body + "\n</body>\n</html>\n")

hosted, website = results / "site", repo / "website"
for folder, page in ((hosted, html), (website, standalone)):
    (folder / "robot").mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(page)
    # The page links to robot/log.html and robot/report.html. Robot embeds absolute
    # source paths in them; make those relative to the repository.
    for name in ("log.html", "report.html"):
        text = (results / name).read_text().replace(str(repo) + os.sep, "")
        (folder / "robot" / name).write_text(text)
print("website/ written; hosted page in", hosted)
