"""Disposable source tests. Optional Lune executes only the synthetic examples below."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SCANNER = Path(__file__).resolve().with_name("first_five.py")
SERVER = """local task = require("@lune/task")
local LOBBY = 0.09
local INTRO = SERVER_TIME
local game = {}
local handlers = {}
function handlers.Shoot()
    game.hit = true
end
function game.run(remote, waitForNextRound)
    if game.spectating then
        waitForNextRound()
    end
    task.wait(LOBBY)
    remote:FireAllClients("RoundStart")
    task.wait(INTRO)
    remote:FireAllClients("Go")
    game.open = true
end
function game.receive(action)
    if game.open then
        handlers[action]()
    end
end
return game
"""
CLIENT = """local task = require("@lune/task")
local on = {}
-- remote:FireServer("Attack")
function on.RoundStart()
    task.wait(CLIENT_TIME)
    on.ready = true
end
function on.Go(remote)
    task.wait(0.035)
    remote:FireServer("Shoot")
end
return on
"""
RUN = """local task = require("@lune/task")
local game = require("./game/server/Game")
local client = require("./game/client/Controls")
local remote = {}
local start = os.clock()
local done = nil
function remote:FireAllClients(event)
    task.spawn(function()
        if event == "Go" then
            while not client.ready do task.wait(0.001) end
        end
        client[event](self)
    end)
end
function remote:FireServer(action)
    game.receive(action)
    if game.hit then done = os.clock() - start end
end
game.spectating = LATE
game.run(remote, function() task.wait(0.12) end)
while not done and os.clock() - start < 2 do task.wait(0.002) end
assert(done, "no accepted action")
print(string.format("accepted %.6f", done))
"""


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf8")


def run(root):
    before = {p:p.read_bytes() for p in root.rglob("*") if p.is_file()}
    s = subprocess.check_output([sys.executable,"-I","-B",str(SCANNER)],cwd=root,timeout=12).decode()
    assert before == {p:p.read_bytes() for p in root.rglob("*") if p.is_file()}
    for path, number in re.findall(r"([\w./]+\.luau?):(\d+)",s):
        assert (root/path).read_text(encoding="utf8").splitlines()[int(number)-1].strip()
    return s


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--lune", type=Path, help="Optional local Lune executable")
    lune=parser.parse_args().lune
    with tempfile.TemporaryDirectory(dir=SCANNER.parent,prefix="demo ") as d:
        folder=Path(d)
        root=folder/"game"
        server,client=root/"server/Game.luau",root/"client/Controls.luau"
        put(root/"tests/Unused.server.luau",'error("fixture must stay inert")')
        for server_time,client_time in [(0.18,0.06),(0.055,0.17)]:
            put(server,SERVER.replace("SERVER_TIME",str(server_time)))
            put(client,CLIENT.replace("CLIENT_TIME",str(client_time)))
            s=run(root)
            expected=0.09+max(server_time,client_time)+0.035
            assert f"= {expected:g} s." in s and "gameplay input: Shoot (client and server)" in s,s
            assert "spectator or next-round gate" in s and "Attack" not in s
            assert all(v in s for v in ("server/Game.luau:13","client/Controls.luau:5","client/Controls.luau:9")),s
            print(f"PASS server {server_time:g}, client {client_time:g}, fresh {expected:g} s")
            if lune:
                for late in (False,True):
                    put(folder/"run.luau",RUN.replace("LATE",str(late).lower()))
                    result=subprocess.check_output([str(lune.resolve()),"run","run.luau"],cwd=folder,timeout=6).decode()
                    actual=float(re.search(r"accepted ([\d.]+)",result)[1])
                    scenario=expected+(0.12 if late else 0)
                    print(f"  {'late' if late else 'fresh'} | expected {scenario:.3f} | measured {actual:.4f} | delta {actual-scenario:+.4f} s")
                    assert -0.006 <= actual-scenario < 0.09
        # Unresolved duration, polling loop and background wait.
        put(server,SERVER.replace("SERVER_TIME","profile.delay"))
        assert "Elapsed time unresolved" in run(root)
        put(server,SERVER.replace("SERVER_TIME","0.18").replace("    task.wait(INTRO)",
            "    while not flag do\n        task.wait(0.01)\n    end"))
        assert "Elapsed time unresolved" in run(root)
        put(server,SERVER.replace("SERVER_TIME","0.18").replace("    task.wait(INTRO)",
            "    task.spawn(function()\n        task.wait(29)\n    end)\n    task.wait(INTRO)"))
        assert "max(0.18 s server, 0.17 s client)" in run(root)
        print("PASS unresolved duration, polling, detached wait")
        # Simple aliases and constants with an unrelated duplicate.
        put(root/"shared/Rules.luau","local Rules = {}\nRules.INTRO = 0.24\nreturn Rules")
        put(root/"shared/Legacy.luau","Legacy.INTRO = 99")
        put(server,"local R = require(shared.Rules)\n"+SERVER.replace("task.wait(INTRO)","task.wait(R.INTRO)"))
        s=run(root)
        assert "Server intro wait 0.24 s" in s and "shared/Rules.luau:2" in s,s
        put(client, "--[[\n"+CLIENT+"\n]]\nlocal text = 'remote:FireServer(\"Vote\")'")
        s=run(root)
        assert "action unresolved" in s and "Fresh lobby scenario" not in s
        put(server,'local v = 3')
        assert "No total inferred" in run(root)
        print("PASS module alias, comment and string decoys, missing route")
        if not lune:
            print("No runtime requested. Static fixture tests only.")


if __name__=="__main__":
    main()
