"""Local label tool for casegate. Run from the repo root: uv run python scripts/labeler/server.py  Then open http://localhost:8766
Shows each reply and its rule, never the AI judge's verdict. Writes evals/labels.csv after each answer.
Reads every judge score in the joined calibration run, or in the baseline when there is no joined run.
A row in labels.csv that this run does not hold is kept as it is, never deleted."""
import csv, json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import yaml
REPO = Path(os.environ.get("CASEGATE_REPO", Path(__file__).resolve().parents[2]))
OUT = Path(os.environ.get("LABELS_OUT", REPO / "evals/labels.csv"))
COLS = ["case_id", "repeat", "scorer", "human_pass", "note"]
CIT = "Each cited passage [P#] supports the sentence that cites it."

JUDGES = ("llm_judge", "citation_support")

def load():
    joined = REPO / "evals/calibration/combined-run.json"
    run = json.loads((joined if joined.exists() else REPO / "evals/baseline.json").read_text())
    files = [p for d in ("evals/cases", "evals/calibration/cases") for p in sorted((REPO / d).glob("*.yaml"))]
    cases = {c["id"]: c for p in files for c in yaml.safe_load_all(p.read_text()) if c}
    items = []
    for c in run["cases"]:
        for r in c["repeats"]:
            for s in r["scores"]:
                if s["type"] not in JUDGES: continue
                case, out = cases[c["id"]], r["output"]
                # Only the scorer's name and rule are used: the judge's verdict never leaves this function.
                rubric = CIT if s["type"] == "citation_support" else next(
                    x["rubric"] for x in case["scorers"] if x["type"] == "llm_judge" and x.get("name", "llm_judge") == s["scorer"])
                items.append({"case_id": c["id"], "repeat": str(r["repeat"]), "scorer": s["scorer"], "rubric": rubric,
                              "asked": [m["content"] for m in case["input"]["messages"] if m["role"] == "user"],
                              "reply": out["text"], "citations": out.get("citations") or [],
                              "actions": [{"name": t["name"], "args": t["args"], "result": t.get("result")} for t in out["tool_calls"]]})
    return items
ITEMS = load()
LOCK = threading.Lock()
key = lambda d: f'{d["case_id"]}|{d["repeat"]}|{d["scorer"]}'
KEYS = {key(i) for i in ITEMS}

def saved():
    if not OUT.exists(): return {}
    with OUT.open(encoding="utf-8-sig", newline="") as f:
        return {key(r): {"v": r["human_pass"], "note": r["note"]} for r in csv.DictReader(f)}

def save(labels):
    raw = OUT.read_bytes() if OUT.exists() else b""
    with OUT.open(encoding="utf-8-sig", newline="") if raw else open(os.devnull) as f:
        rows = list(csv.DictReader(f))  # every row stays, in its place, also one that is not in ITEMS
    have = {key(r) for r in rows}
    rows += [{**{c: i[c] for c in COLS[:3]}, "human_pass": "", "note": ""} for i in ITEMS if key(i) not in have]
    tmp = OUT.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        # Keep the file's line ends, so one answer changes one line in git.
        w = csv.writer(f, lineterminator="\r\n" if b"\r\n" in raw else "\n"); w.writerow(COLS)
        for r in rows:
            l = labels.get(key(r), {"v": r["human_pass"], "note": r["note"]})
            w.writerow([r["case_id"], r["repeat"], r["scorer"], l["v"], l["note"]])
    tmp.replace(OUT)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, kind="application/json"):
        b = body.encode(); self.send_response(code); self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/data": return self.send(200, json.dumps({"items": ITEMS, "labels": saved()}))
        if self.path == "/": return self.send(200, (Path(__file__).parent / "index.html").read_text(), "text/html")
        self.send(404, "{}")
    def do_POST(self):
        if self.headers.get("Origin") not in (f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"): return self.send(403, "{}")
        try: d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        except (ValueError, TypeError): return self.send(400, "{}")
        if self.path != "/label" or d.get("key") not in KEYS or d.get("v") not in ("1", "0", ""): return self.send(400, "{}")
        with LOCK:
            labels = saved(); labels[d["key"]] = {"v": d["v"], "note": str(d.get("note", ""))}; save(labels)
        self.send(200, json.dumps({"done": sum(1 for l in labels.values() if l["v"])}))
PORT = int(os.environ.get("PORT", 8766))
if __name__ == "__main__":
    print(f"{len(ITEMS)} replies. Open http://localhost:{PORT}  Labels go to {OUT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
