"""Write docs/EVALS.md and the figures on the home page from saved runs. No number is typed by hand.

Run from backend/: uv run python -m evals.report evals/results/FIRST.json [evals/results/LATER.json ...]
The files are full runs in the order they were made. The first and the last are shown in detail, all of them in one table.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent
PAGE = HERE.parents[1] / "docs" / "EVALS.md"
SITE = HERE.parents[1] / "client" / "src" / "lib" / "measured.json"
KINDS = {"table": "Tables", "document": "Documents", "combined": "Tables and documents together", "follow-up": "Follow-up questions",
         "definition": "Company definitions", "unclear": "Unclear, must ask back", "missing": "Not in the files, must say so"}
DATA = {"invoices": "Supplier invoices (the public demo)", "bikes": "Bike rental (not seen before the first run)"}


def score(results, field="wrong"):
    """(right replies, replies, questions right in every round, questions)"""
    questions = defaultdict(list)
    for r in results:
        questions[r["id"]].append(not r[field])
    replies = [ok for oks in questions.values() for ok in oks]
    return sum(replies), len(replies), sum(map(all, questions.values())), len(questions)


def cell(results, field="wrong"):
    if not results:
        return "–"
    right, total, _, _ = score(results, field)
    return f"{right} of {total} ({100 * right / total:.0f}%)"


def ways(run):
    return {way: [r for r in run["results"] if r["way"] == way] for way in ("app", "alone")}


def facts(run):
    app = ways(run)["app"]
    answered = [r for r in app if r["status"] == "answered"]
    wrong = [r for r in answered if r["wrong"]]
    return {
        "warned": sum(bool(r["warning"]) for r in answered), "answered": len(answered),
        "wrong": len(wrong), "wrong_warned": sum(bool(r["warning"]) for r in wrong),
        "median": median(r["seconds"] for r in app), "slowest": max(r["seconds"] for r in app),
        "again": sum(r["attempts"] - 1 for r in app), "silent": sum(r["status"].startswith("unavailable") for r in app),
    }


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(str, row)) + " |" for row in rows), ""]


def failures(run):
    missed = defaultdict(list)
    for r in ways(run)["app"]:
        if r["wrong"]:
            missed[r["id"]].append(r)
    if not missed:
        return ["None.", ""]
    return table(["Question", "Wrong rounds", "Why"], (
        [rs[0]["question"], f"{len(rs)} of {run['rounds']}", "; ".join(sorted({w for r in rs for w in r["wrong"]}))] for rs in missed.values()))


def describe(run):
    result, known = ways(run), facts(run)
    app, alone = result["app"], result["alone"]
    _, _, steady, questions = score(app)
    head = ["", "xl.ai, with sources", "xl.ai, answer only"] + (["Model alone, answer only"] if alone else [])

    def row(name, keep):
        picked = [r for r in app if keep(r)]
        return [name, cell(picked), cell(picked, "wrong_content")] + ([cell([r for r in alone if keep(r)], "wrong_content")] if alone else [])
    return [
        f"{run['at'][:10]}, commit `{run['commit']}`, model `{run['model']}`, {questions} questions, {run['rounds']} rounds.", "",
        *table(head, [row("**All questions**", lambda r: True), *(row(name, lambda r, k=key: r["data"] == k) for key, name in DATA.items()),
                      *(row(name, lambda r, k=key: r["kind"] == k) for key, name in KINDS.items())]),
        f"- **Steady:** {steady} of {questions} questions were right in every round.",
        f"- **Warnings:** the app showed a warning on {known['warned']} of {known['answered']} answers. "
        f"{known['wrong']} answers were wrong, and {known['wrong_warned']} of those carried a warning.",
        f"- **Time:** median {known['median']:.1f} seconds, slowest {known['slowest']:.0f} seconds.",
        f"- **Provider failures:** {known['again']} questions had to be asked again because the provider did not respond. "
        f"{known['silent']} stayed without a reply and count as wrong.", "",
    ]


def compared(runs):
    def row(run):
        app, known = ways(run)["app"], facts(run)
        return [run["at"][:10], f"`{run['commit']}`", run["model"].split("/")[-1], cell(app, "wrong_content"), cell(app), known["wrong"], known["wrong_warned"], f"{known['median']:.1f} s"]
    return ["## All runs", "", "The same questions and the same rules each time. The app changed between the runs, and so did the model where the table says so.", "",
            *table(["Run", "App version", "Model", "Right answer", "And right pages", "Wrong", "Of those with a warning", "Median time"], map(row, runs))]


def page(*runs):
    first, now = runs[0], runs[-1]
    lines = [
        "# Measured results", "",
        "Written by `backend/evals/report.py` from the saved replies in `backend/evals/results`. Do not edit by hand.", "",
        "## Latest run", "", *describe(now), "### What went wrong", "", *failures(now),
    ]
    if len(runs) > 1:
        lines += [*compared(runs)]
        for run in runs[1:-1]:
            lines += [f"### What went wrong in the run of {run['at'][:10]}, version `{run['commit']}`", "", *failures(run)]
        lines += ["## First run", "", "Before any change that these questions led to.", "", *describe(first), "### What went wrong", "", *failures(first)]
    return "\n".join(lines + [(HERE / "METHOD.md").read_text("utf-8")])


def site(*runs):
    """For the home page. Both sides are compared without sources, because the model alone cannot cite pages."""
    first, now = runs[0], runs[-1]
    app, alone = ways(now)["app"], ways(now)["alone"] or ways(first)["alone"]

    def pair(keep):
        return {name: score([r for r in results if keep(r)], "wrong_content")[:2] for name, results in (("app", app), ("alone", alone))}
    known = facts(now)
    return {"at": now["at"][:10], "questions": score(app)[3], "rounds": now["rounds"], "all": pair(lambda r: True), "sources": score(app)[:2],
            "kinds": [{"name": name, **pair(lambda r, k=key: r["kind"] == k)} for key, name in KINDS.items()],
            "wrong": known["wrong"], "warned": known["wrong_warned"]}


if __name__ == "__main__":
    runs = [json.loads(Path(name).read_text("utf-8")) for name in sys.argv[1:]]
    if not runs:
        sys.exit(__doc__)
    if not all(run.get("complete", True) for run in runs):
        sys.exit("One of these runs is not complete. Continue it first: python -m evals.run --resume FILE")
    PAGE.write_text(page(*runs), "utf-8")
    SITE.write_text(json.dumps(site(*runs), indent=1) + "\n", "utf-8")
    print("wrote", PAGE, "and", SITE)
