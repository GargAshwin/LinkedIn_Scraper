"""Local front end for scraper.py. Run `python app.py`, then use the page that opens."""
import csv
import json
import os
import signal
import subprocess
import sys
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 8765
proc = None
log = ""
lock = threading.Lock()
current = ""
CATEGORIES = {  # button -> searches in scraper.py
    "internship": ["internship", "internship_us"],
    "new_grad": ["new_grad", "new_grad_us"],
    "entry_level": ["entry_level", "entry_level_us"],
    "tech": ["software", "IT", "data"],
    "all": [],
}


def running():
    return proc is not None and proc.poll() is None


def read_output(p):
    global log
    while chunk := os.read(p.stdout.fileno(), 4096):  # also shows prompts with no newline
        log = (log + chunk.decode("utf-8", "replace"))[-6000:]


def act(action):
    global proc, log, current
    with lock:
        if action.startswith("run/") and action[4:] in CATEGORIES and not running():
            log = ""
            current = action[4:]
            proc = subprocess.Popen(
                [sys.executable, "-u", "scraper.py", *CATEGORIES[current]], cwd=HERE, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            threading.Thread(target=read_output, args=(proc,), daemon=True).start()
        elif action == "continue" and running():
            proc.stdin.write(b"\n")
            proc.stdin.flush()
        elif action == "stop" and running():
            proc.send_signal(signal.SIGTERM if os.name == "nt" else signal.SIGINT)


def applied():
    path = HERE / "applied.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def toggle_applied(job_id):
    with lock:
        saved = applied()
        if job_id in saved:
            del saved[job_id]
        else:
            job = next((j for j in jobs() if j.get("job_id") == job_id), None)
            if not job:
                return
            saved[job_id] = {**job, "applied_on": str(date.today())}
        temp = HERE / "applied.json.tmp"
        temp.write_text(json.dumps(saved), encoding="utf-8")
        temp.replace(HERE / "applied.json")


def jobs():
    path = HERE / "last_run.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job run</title>
<link href="https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;--bg:#f2f6fc;--sheet:#fff;--ink:#0f1f3a;--dim:#55657f;--line:#d6e0f0;--accent:#0a58c2;--light:#8fd0ff}
@media(prefers-color-scheme:dark){:root{--bg:#0b1424;--sheet:#132038;--ink:#e6eefb;--dim:#9badca;--line:#273a5c;--accent:#5a9bf0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 "Public Sans",system-ui,sans-serif}
header{background:#0b3d85;color:#fff;border-bottom:5px solid var(--light);padding:28px max(20px,calc(50% - 480px));display:flex;gap:16px;align-items:center;flex-wrap:wrap}
h1{margin:0;font-size:34px;font-weight:800;letter-spacing:-.02em;flex:1}
button{font:600 15px "Public Sans",system-ui,sans-serif;border-radius:6px;border:1px solid var(--line);background:var(--sheet);color:var(--ink);padding:8px 16px;cursor:pointer}
button:disabled{opacity:.5;cursor:default}
.run{background:var(--light);border-color:var(--light);color:#0b2548;padding:11px 18px}
#runs{width:100%;margin:0}
main{max-width:1000px;margin:auto;padding:20px}
details{margin-bottom:18px;color:var(--dim)}
pre{white-space:pre-wrap;background:var(--sheet);border:1px solid var(--line);padding:12px;max-height:220px;overflow:auto;font-size:12px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
nav button[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
input{flex:1;min-width:180px;font:inherit;padding:8px 12px;border:1px solid var(--line);border-radius:6px;background:var(--sheet);color:var(--ink)}
ul{list-style:none;margin:0;padding:0;background:var(--sheet);border:1px solid var(--line)}
li{display:flex;gap:14px;align-items:center;padding:14px 16px;border-bottom:1px solid var(--line);border-left:5px solid transparent}
li.match{border-left-color:var(--accent)}li.review{border-left-color:var(--light)}
li div{flex:1;min-width:0;overflow-wrap:anywhere}
li strong{display:block;font-size:17px}
li small{display:block;color:var(--dim)}
a{color:var(--accent);font-weight:600;white-space:nowrap}
.empty{padding:32px;color:var(--dim);display:block}
.spin{display:inline-block;width:15px;height:15px;margin-right:9px;vertical-align:-2px;border:3px solid #0b2548;border-right-color:transparent;border-radius:50%;animation:spin .8s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.run:disabled{opacity:.6}.run.active:disabled{opacity:1}
#progress{margin-bottom:16px}
progress{width:100%;height:12px;accent-color:var(--accent)}
</style></head><body>
<header><h1>Entry-level tech jobs</h1>
<button id="continue" hidden>Continue</button><button id="stop" hidden>Stop</button><button id="export" hidden>Export CSV</button><nav id="runs"><button class="run" data-key="internship">Internships</button><button class="run" data-key="new_grad">New grad</button><button class="run" data-key="entry_level">Entry level</button><button class="run" data-key="tech">Tech roles</button><button class="run" data-key="all">Run all</button></nav></header>
<main>
<div id="progress" hidden><span id="pagetext"></span><progress id="bar" max="10"></progress></div>
<details id="activity"><summary id="state">Ready</summary><pre id="log"></pre></details>
<nav id="tabs"></nav>
<ul id="list"></ul>
</main>
<script>
const $ = id => document.getElementById(id);
const names = {match:"Matches", review:"Review", skipped:"Skipped", reposted:"Reposted", "couldn't load":"Couldn’t load", applied:"Applied"};
let applied = {}, jobs = [], tab = "match", last = "";

const search = document.createElement("input");
search.placeholder = "Search title, company or skill";
search.oninput = draw;

function el(tag, text, parent){
  const e = document.createElement(tag); e.textContent = text || ""; parent.append(e); return e;
}
function inTab(key){
  return key === "applied" ? Object.values(applied) : jobs.filter(j => j.status === key && !applied[j.job_id]);
}
function draw(){
  const tabs = $("tabs"); tabs.replaceChildren();
  for (const [key, label] of Object.entries(names)){
    const b = el("button", label + " " + inTab(key).length, tabs);
    b.setAttribute("aria-pressed", key === tab);
    b.onclick = () => { tab = key; draw(); };
  }
  const typing = document.activeElement === search;
  tabs.append(search); if (typing) search.focus();
  const list = $("list"); list.replaceChildren();
  const q = search.value.toLowerCase();
  const shown = inTab(tab).filter(j =>
    [j.title, j.company, j.tech_terms].join(" ").toLowerCase().includes(q));
  if (!shown.length) el("li", jobs.length || tab === "applied" ? "No jobs here. Try another tab or search." : "No jobs yet. Pick a category above to collect some.", list).className = "empty";
  for (const j of shown){
    const li = el("li", "", list); li.className = j.status;
    const info = el("div", "", li);
    const clean = v => (v || "").replace(/^'(?=[=+\-@])/, "");
    el("strong", clean(j.title) || "Job " + j.job_id, info);
    el("small", clean(j.company) + (j.category ? ", " + j.category : "") + (j.date_found ? ", found " + j.date_found : ""), info);
    if (j.skip_reason) el("small", "Skipped: " + j.skip_reason, info).title = j.evidence || "";
    else if (j.tech_terms) el("small", clean(j.tech_terms), info);
    if (!j.skip_reason && j.evidence) el("small", "Check: " + clean(j.evidence), info);
    if (j.applied_on) el("small", "Applied " + j.applied_on, info);
    const url = j.apply_link || j.job_link || "";
    if (url.startsWith("https://") || url.startsWith("http://")){
      const a = el("a", j.apply_type === "Easy Apply" ? "Easy Apply" : "Open job", li);
      a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    }
    el("button", applied[j.job_id] ? "Undo" : "Applied", li).onclick = async () => {
      await fetch("/applied/" + encodeURIComponent(j.job_id), {method:"POST", headers:{"X-App":"1"}});
      const d = await (await fetch("/data")).json();
      applied = d.applied; draw();
    };
  }
}
async function refresh(){
  try {
    const d = await (await fetch("/data")).json();
    for (const btn of runs){
      btn.disabled = d.running;
      const active = d.running && d.current === btn.dataset.key;
      if (btn.classList.contains("active") === active) continue;  // keeps the spinner smooth
      btn.classList.toggle("active", active);
      btn.replaceChildren();
      if (active) el("span", "", btn).className = "spin";
      btn.append(btn.dataset.label);
    }
    $("stop").hidden = !d.running;
    $("continue").hidden = !(d.running && d.log.trimEnd().endsWith("press Enter here..."));
    if (!$("continue").hidden) $("activity").open = true;
    $("state").textContent = d.log.trim().split("\n").pop() || "Ready";
    $("log").textContent = d.log;
    const page = [...d.log.matchAll(/(\w+): page (\d+) of up to (\d+)/g)].pop();
    $("progress").hidden = !d.running && !page;
    $("pagetext").textContent = page
      ? page[1] + " search: " + (d.running ? "on page " : "stopped after page ") + page[2] + " of up to " + page[3]
      : "Opening LinkedIn";
    const rest = d.log.match(/Break until [^\n]*(?![\s\S]*(?:: page \d|Break over))/);
    if (rest && d.running) $("pagetext").textContent = rest[0];
    $("bar").max = page ? Number(page[3]) : 10;
    $("bar").value = page ? Number(page[2]) - 1 + (d.running ? 0 : 1) : 0;
    $("stop").hidden = !d.running;
    $("continue").hidden = !(d.running && d.log.trimEnd().endsWith("press Enter here..."));
    if (!$("continue").hidden) $("activity").open = true;
    $("state").textContent = d.log.trim().split("\n").pop() || "Ready";
    $("log").textContent = d.log;
    $("export").hidden = d.running || !d.jobs.length;
    const next = JSON.stringify([d.jobs, d.applied]);
    if (next !== last){ last = next; jobs = d.jobs; applied = d.applied; draw(); }
  } catch { $("state").textContent = "Can’t reach app.py. Start it again, then reload."; }
  setTimeout(refresh, 1500);
}
$("export").onclick = () => { location.href = "/export"; };
const runs = [...document.querySelectorAll(".run")];
for (const b of runs){
  b.dataset.label = b.textContent;
  b.onclick = () => fetch("/run/" + b.dataset.key, {method:"POST", headers:{"X-App":"1"}});
}
for (const id of ["stop", "continue"])
  $(id).onclick = () => fetch("/" + id, {method:"POST", headers:{"X-App":"1"}});
draw(); refresh();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind="application/json", code=200):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local(self):  # reject requests aimed at this server through another host name
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.local():
            self.reply("{}", code=403)
        elif self.path == "/":
            self.reply(PAGE, "text/html")
        elif self.path == "/export" and (HERE / "last_run.csv").exists():
            data = (HERE / "last_run.csv").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="jobs_{date.today()}.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/data":
            self.reply(json.dumps({"running": running(), "current": current, "log": log, "jobs": jobs(), "applied": applied()}))
        else:
            self.reply("{}", code=404)

    def do_POST(self):  # the custom header stops other websites from pressing Run
        if not self.local() or self.headers.get("X-App") != "1":
            return self.reply("{}", code=403)
        if self.path.startswith("/applied/"):
            toggle_applied(self.path.rsplit("/", 1)[-1])
        else:
            act(self.path.strip("/"))
        self.reply("{}")

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    (HERE / "last_run.csv").unlink(missing_ok=True)  # wiped only on start, after the port check
    url = f"http://127.0.0.1:{PORT}"
    print(f"Open {url} (Ctrl+C to quit)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        act("stop")