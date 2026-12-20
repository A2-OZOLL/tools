"""Read a local Roblox source tree, never load or run it. Python 3.10+."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import sys

SKIP = {"packages", "serverpackages", "node_modules", "vendor", "build", "dist",
        "tests", "test", "tools", "backups", "archive", "art", "assets"}
ACTION = r"answer|submit|select|choose|pick|vote|attack|punch|shoot|fireweapon|kick|cast|throw|race|drive|mine|collect|build|place|buyunit|capture|harvest|startgame|play"
START = r"MatchStart|RoundStart|StartRound|StartMatch|GameStart|RoundStarting|Countdown"
OPEN = r"Question|Prompt|Go|RoundOpen|EnableInput|StartVoting|VotingOpen|RoundActive|ShowQuestion|CanPlay|StartPlaying|StartRace|Unlock|OpenRound|BeginRound"
WAIT = re.compile(r"(?:\btask\.wait|(?<![\w.:])wait|\bself:wait)\s*\(([^()]*)\)")
FUNC = re.compile(r"(?:local\s+)?function\s+([\w.:]+)\s*\(")
NUM = r"(?:\d+(?:\.\d*)?|\.\d+)"
LEX = re.compile(r'--\[(=*)\[.*?\]\1\]|--[^\n]*|\[(=*)\[.*?\]\2\]|"(?:\\.|[^"\\])*"|'
                 r"'(?:\\.|[^'\\])*'|\x60[^\x60]*\x60", re.S)


@dataclass
class Line:
    path: str
    side: str
    n: int
    indent: int
    code: str

    def ref(self):
        return f"{self.path}:{self.n}"


def clean(text):
    def keep(m):
        token = m[0]
        if token[0] in "\"'" and re.fullmatch(r"[\w ./:-]{1,80}", token[1:-1]):
            return '"' + token[1:-1] + '"'
        return " " + "\n" * token.count("\n")
    return LEX.sub(keep, text)


def link(p):
    return p.is_symlink() or bool(getattr(p.lstat(), "st_file_attributes", 0) & 1024)


def scan(root):
    roles, files, omitted, size = {}, {}, 0, 0
    def visit(node, role="shared"):
        if not isinstance(node, dict):
            return
        if isinstance(node.get("$path"), str):
            roles[node["$path"].replace("\\", "/").removeprefix("./").rstrip("/")] = role
        for k, child in node.items():
            if not k.startswith("$"):
                visit(child, {"ServerScriptService":"server", "StarterPlayer":"client",
                    "StarterGui":"client", "ReplicatedFirst":"client"}.get(k, role))
    project = root / "default.project.json"
    if project.is_file() and not link(project) and project.stat().st_size < 200000:
        try:
            visit(json.loads(project.read_text("utf-8-sig")).get("tree"))
        except (ValueError, OSError, AttributeError, RecursionError):
            omitted += 1
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                         d.lower() not in SKIP and not link(Path(base, d)))
        for name in sorted(names):
            if not name.lower().endswith((".lua",".luau")) or re.search(r"(?i)(\.spec\.|\.test\.|\.story\.)",name):
                continue
            p = Path(base, name)
            path = p.relative_to(root).as_posix()
            try:
                info = p.lstat()
                if (link(p) or not stat.S_ISREG(info.st_mode) or not path.isprintable() or
                    info.st_size > 350000 or size + info.st_size > 16000000):
                    omitted += 1
                    continue
                text = p.read_text(encoding="utf-8-sig")
                size += info.st_size
            except (UnicodeError, OSError):
                omitted += 1
                continue
            side = next((roles[k] for k in sorted(roles,key=len,reverse=True)
                         if path == k or path.startswith(k+"/")), "shared")
            if re.search(r"(?i)\.client\.|(?:^|/)(?:client|starterplayer\w*|startergui|replicatedfirst)/",path):
                side = "client"
            elif re.search(r"(?i)\.server\.|(?:^|/)(?:server|serverscriptservice)/",path):
                side = "server"
            files[path] = [Line(path,side,i,len(s)-len(s.lstrip()),s.strip())
                           for i,s in enumerate(clean(text).expandtabs(4).splitlines(),1) if s.strip()]
    return files, omitted


def find(rows, pattern):
    return next((x for x in rows if re.search(pattern,x.code,re.I)),None)


def body(files, line):
    if not line:
        return []
    out = []
    for x in files[line.path]:
        if x.n <= line.n:
            continue
        if x.indent <= line.indent and re.match(r"end\b",x.code):
            break
        out.append(x)
    return out


def event(x, names):
    m = re.search(r'(?:\b(?:ask|send|emit|dispatch|tell|fire)|:(?:FireServer|FireClient|FireAllClients))\s*\([^"]*?"('+names+r')"',x.code,re.I)
    if not m:
        m = re.search(r'\b('+names+r'):(?:FireClient|FireAllClients)\(',x.code,re.I)
    return m[1] if m else ""


def analyze(root):
    files, omitted = scan(root)
    rows = [x for f in files.values() for x in f]
    servers = [x for x in rows if x.side=="server"]
    clients = [x for x in rows if x.side=="client" and
               not re.search(r"(?i)(^|/)(autopilot|uidemo|mock|test)(?:\.|/)", x.path)]
    out = [f"First Five Auto | {len(files)} scripts | {omitted} source files or maps skipped",
           "Source inference only. Times below are configured scenarios, not measured join times."]
    evidence = []
    def note(label,*at):
        refs = list(dict.fromkeys(x.ref() for x in at if x))
        if refs:
            evidence.append(label+"  ["+", ".join(refs)+"]")
    aliases, values = {},defaultdict(list)
    inactive = set()
    for x in rows:
        m = re.match(r'local\s+(\w+)\s*=\s*require\(([\w.]+)\)',x.code)
        if m:
            aliases[x.path,m[1]] = m[2].split(".")[-1]
        m = re.fullmatch(r'(?:local\s+)?([\w.]+)\s*=\s*('+NUM+r')[,;]?',x.code)
        if m:
            values[m[1]].append((float(m[2]),x))
        m = re.search(r'=\s*if (\w+) then (\w+)\.new else (\w+)\.new',x.code)
        if m:
            flag = find(files[x.path],r"^local "+m[1]+r"\s*=\s*(true|false)$")
            if flag:
                active, off = (m[2],m[3]) if flag.code.endswith("true") else (m[3],m[2])
                inactive.add(off)
                note(f"Default constructor {active}, excluding {off} as an opener",flag,x)
    servers = [x for x in servers if Path(x.path).stem not in inactive]

    def resolve(expr, x):
        expr = expr.strip()
        if re.fullmatch(NUM,expr):
            return float(expr),None
        branch = re.fullmatch(r"if (?:again|rematch|isRematch) then [\w.]+ else ([\w.]+)",expr)
        if branch:
            return resolve(branch[1],x)
        owner,sep,key = expr.partition(".")
        k = aliases.get((x.path,owner),owner)+sep+key
        found = values.get(k,[])
        local = [a for a in found if a[1].path == x.path and a[1].n < x.n]
        found = local or (found if sep else [])
        return found[0] if len(found)==1 else (None,None)

    def waits(section,label):
        total = 0
        detached = None
        loop = None
        for x in section:
            if detached is not None:
                if x.indent <= detached and x.code.startswith("end"):
                    detached = None
                continue
            if re.search(r"task\.(?:spawn|defer|delay)\(",x.code):
                if "function" in x.code and "end)" not in x.code:
                    detached = x.indent
                continue
            if loop is not None and x.indent <= loop:
                loop = None
            if re.match(r"^(?:while|for|repeat)\b",x.code):
                loop = x.indent
            if re.search(r":Wait\(|\bWaitForChild\(",x.code):
                note(label+" has a readiness gate, duration unknown",x)
                total = None
            m = WAIT.search(x.code)
            if m or re.search(r"(?:task\.wait|self:wait)\(",x.code):
                v,c = resolve(m[1],x) if m else (None,None)
                if x.code.count("wait(")>1 or loop is not None:
                    v = None
                note(label+(" wait %g s"%v if v is not None else " wait unresolved"),x,c)
                total = total+v if total is not None and v is not None else None
        return total

    def receiver(name):
        return find(clients,r"function\s+(?:on|handlers|events)\."+name+r"\(|\b"+name+r"\.OnClientEvent:Connect|(?:kind|event|action|message)\s*==\s*"+'"'+name+'"')
    def handler(name):
        return find(servers,r'(?:handlers\.|function\s+\w+[.:])'+name+r'\s*\(|(?:kind|event|action|message)\s*==\s*"'+name+r'"|\b'+name+r'\.OnServerEvent:Connect')
    def action(x):
        a = event(x,r"\w+")
        if not a:
            m = re.search(r"(\w+):FireServer\(",x.code)
            a = m[1] if m else ""
        return a if re.fullmatch(r"(?:submit|send|request|try)?(?:"+ACTION+r")\w*",a,re.I) else ""

    actions = {}
    for x in clients:
        a = action(x)
        if a and a not in actions:
            actions[a] = (x,handler(a))
    if actions:
        def score(a):
            return 10*bool(actions[a][1]) + (5 if re.search("answer|vote|shoot|attack|choose|pick|kick",a,re.I)
                                           else 0 if a.lower().startswith("play") else 2)
        a = max(actions,key=score)
        out.append("Likely first gameplay input: "+a+(" (client and server)" if actions[a][1] else " (client candidate only)"))
        note("Client request and server handler",*actions[a])
        note("Transport",find(files[actions[a][0].path],r":FireServer\("),
             find(servers,r"OnServerEvent:Connect"))
        if "Play" in actions and a!="Play":
            note("Lobby entry via Play",*actions["Play"])
    else:
        x = find(clients,r"\.Activated:Connect|\.InputBegan:Connect|\.MouseButton1Click:Connect|:BindAction\(")
        out.append("First gameplay action unresolved"+(" — inspect input binding" if x else ""))
        note("Input candidate",x)

    # Optional evidence for ordered choices, including tentative vs final taps.
    slot = find(rows,r"\.SLOTS\s*=\s*\{")
    if slot:
        first = find([x for x in files[slot.path] if slot.n<x.n<slot.n+5],r'\bround\s*=\s*"\w+"')
        if first:
            kind = re.search(r'round\s*=\s*"(\w+)"',first.code)[1]
            switch = re.search(r'switch\s*=\s*"(\w+)"',first.code)
            flag = find(rows,r"^"+switch[1]+r"\s*=\s*true") if switch else None
            note("First configured slot "+kind+" (check overrides)",first,flag)
    tap = find(clients,r"onAnswer\(.*\bpick\b.*tentative\s*=\s*true")
    save = find(servers,r"\.tentative\s*=\s*payload\.pick")
    if tap and save:
        note("First pick is stored provisionally",find(files[tap.path],r"\.Activated:Connect\(tap\)"),tap,save)
        final = find(files[tap.path],r"answer\(\{.*pick.*rung")
        note("Second input can finalize the choice",final)
        if final and find(files[tap.path],r"chosen\s*=\s*animal\.id"):
            out.append("Two-step choice candidate: tap a winner, then select the margin. The first tap already reaches the server.")
    for x in clients:
        if re.search(r'while not .*GetAttribute\("(\w+)"\).*<\s*\d+',x.code):
            attr = re.search(r'GetAttribute\("(\w+)"\)',x.code)[1]
            limit = re.search(r'<\s*(\d+)',x.code)[1]
            note(f"Client waits on {attr} with a {limit} s fallback, not a fixed delay",x,
                 find(clients,r'SetAttribute\("'+attr+'", true'))
    load = find(clients,r"game\.Loaded:Wait")
    loadfile = files[load.path] if load else clients
    note("Client load or character readiness, timing unknown",load,find(loadfile,r"CharacterAdded:Wait"))
    readiness = find(loadfile,r"while not .*GetAttribute.*<\s*\w+")
    if load and readiness:
        note("Loading barrier and minimum duration",readiness,
             find(loadfile,r"task.wait\(math.max"),find(loadfile,r"SetAttribute\(.*true"))

    lobby = None
    for x in servers:
        m = re.search(r"\b(schedule\w+)\([^,]+,\s*([\w.]+)\)",x.code)
        if not m or "function " in x.code or not re.search("bot|solo|fill",m[1],re.I):
            continue
        block = body(files,find(files[x.path],r"function "+m[1]+r"\("))
        timer = find(block,r"task\.delay\(")
        launch = find(block,r"start(?:Match|Round|Game)\(")
        if timer and launch and timer.n < launch.n:
            lobby,c = resolve(m[2],x)
            note("Conditional solo lobby fallback"+(" %g s"%lobby if lobby is not None else ""),x,c,timer,launch)
            break
    shortcut = handler("PlayBot")
    if shortcut:
        note("Manual bot shortcut",actions.get("PlayBot",(None,))[0],shortcut,find(body(files,shortcut),r"startMatch\("))
        button = find(clients,r'\.playBot\s*=.*button\(')
        if button:
            menu = files[button.path]
            reveal = find(menu,r'for .* in \{\s*"playBot"')
            if reveal:
                delay = find([x for x in menu if 0 < reveal.n-x.n < 10],r"run.wait\([\d.]+\)")
                if delay:
                    v = re.search(r"run.wait\(([\d.]+)\)",delay.code)[1]
                    note(f"Bot button reveal starts after {v} s in the menu, before reaction time",button,delay,reveal)
    seats = find(servers,r'\{\s*"waiting",\s*"open"\s*\}')
    if seats and find(files[seats.path],r"\.state == wanted"):
        queue = find(files[seats.path],r"table\.insert\(line,")
        note("Admission prefers waiting then open",seats,find(files[seats.path],r"\.state == wanted"),queue)
        other = find(files[seats.path],r"if .*otherKey\(.*\).*\.player then")
        if other:
            immediate = find(body(files,other),r"^startMatch\(")
            if immediate:
                note("Second player can bypass the timer",other,immediate)
        out.append("Join in progress: this seat search omits playing tables."+(" Full lobby queue time unknown." if queue else ""))
    else:
        late = find(servers,r"\b(?:spectat\w*|waitForNextRound|joinInProgress|nextRoundOnly)\b")
        note("Late-join policy candidate",late)
        out.append("Join in progress: "+("possible spectator or next-round gate." if late else "admission unknown.")+
                   " Do not charge a full fresh countdown without evidence.")
    pairs = []
    for f in sorted({x.path for x in servers}):
        start = None
        for x in files[f]:
            if FUNC.match(x.code) and x.indent==0:
                start = None
            if event(x,START):
                start = x
            if start and event(x,OPEN):
                pairs.append((start,x))
                start = None
    pairs.sort(key=lambda pair: (not bool(receiver(event(pair[1],OPEN))),pair[0].path))
    if not pairs:
        out.append("No linked start and input cue found. No total inferred.")
        for s,group in [("Server",servers),("Client",clients)]:
            for x in [x for x in group if WAIT.search(x.code) or "task.delay(" in x.code][:4]:
                note(s+" timer candidate only",x)
    for start,opened in pairs[:3]:
        s,o = event(start,START),event(opened,OPEN)
        sr,cr = receiver(s),receiver(o)
        section = files[start.path]
        note("Server "+s+" to "+o,start,opened)
        note("Client receives start and input cue",sr,cr)
        if cr:
            note("Input cue rendering",find(body(files,cr),r"\.(?:question|show|enable|render|activate)\("))
        before = [x for x in section if x.n<start.n]
        boundary = max((x.n for x in before if FUNC.match(x.code)),default=0)
        lead = waits([x for x in before if x.n>boundary],"Server before "+s)
        mid = [x for x in section if start.n<x.n<opened.n]
        server = waits(mid,"Server intro")
        client_block = body(files,sr)
        for call in list(client_block):
            m = re.match(r"(\w+(?:Start|Intro|Setup))\(",call.code)
            if m:
                fn = find(files[call.path],r"function "+m[1]+r"\(")
                if fn:
                    note("Client setup call",call,fn)
                    client_block = body(files,fn)
                    break
        client = waits(client_block,"Client initial setup")
        if find(client_block,r"\.queue\.push\(") and find(body(files,cr),r"\.queue\.push\("):
            note("Client setup and display share a queue",find(client_block,r"\.queue\.push\("),
                 find(body(files,cr),r"\.queue\.push\("),find(files[cr.path],r"table.remove\(items, 1\)"))
        post = waits(body(files,cr),"Client after "+o)
        gate = find([x for x in section if opened.n < x.n <= opened.n+8],r"\.(?:open|active|enabled)\s*=\s*true")
        note("Server opens input",gate,find(section,r"not self\.open"))
        if gate:
            note("Cue sent before the open flag. Verify the first accepted response",opened,gate)
        clock = find(mid,r"\.startAt\s*=.*\+")
        if clock:
            v,c = resolve(clock.code.split("+",1)[1],clock)
            note("Clock offset"+(" %g s"%v if v is not None else "")+" is not itself a wait",clock,c,
                 find(section,r"clamp\(now - self\.startAt"))
        lower = find(section,r"(?:now|now\(\)|clock\(\))\s*<\s*self\.startAt")
        if lower:
            note("Possible lower bound on accepted input. Verify before timing",lower)
        if lower or None in (server,client,lead,post) or not cr or not sr or not actions:
            out.append(f"{s} to {o}: missing receiver or dynamic gate. Elapsed time unresolved.")
            continue
        # Two clocks start at the same signal. Treat post-cue processing as queued.
        parallel = max(server,client)
        elapsed = parallel+post
        out.append(f"{s} to {o} input scenario: max({server:g} s server, {client:g} s client) + {post:g} s queued UI = {elapsed:g} s.")
        if lobby is not None:
            out.append(f"Solo fallback from timer start: {lobby:g} + {lead+elapsed:g} = {lobby+lead+elapsed:g} s. Direct start skips the fallback.")
        elif lead:
            out.append(f"Fresh lobby scenario: {lead:g} s before {s} + {elapsed:g} s = {lead+elapsed:g} s.")
    out.append("Assumes normal branch, concurrent startup, queued prompt and no other locks. Loading, walking, queue, scheduler, network and reaction time are unmeasured. Verify bindings and guards before claiming an actionable time.")
    return "\n".join(out+["","Evidence"]+["- "+e for e in evidence])


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("game",nargs="?",type=Path,default=Path.cwd())
    args = p.parse_args()
    if not args.game.is_dir() or link(args.game):
        p.error("Expected a local source directory")
    sys.stdout.reconfigure(encoding="utf-8",newline="\n")
    print(analyze(args.game))
