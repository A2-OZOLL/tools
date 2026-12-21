"""Exercise the public one-file entry in disposable projects. No Studio or sync."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


KIT = Path(__file__).resolve().parents[1] / "hitstop-light"
ENTRY = KIT / "Hitstop.txt"
FILE = "A2HitstopLight.client.luau"
GOOD = Path("front/health flashes")
OTHER = Path("system/controls")
SENDER = Path("systems/rules/Score.server.luau")


def snapshot(folder):
    return {p.relative_to(folder): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in folder.rglob("*") if p.is_file() and not p.is_symlink()}


class Hitstop(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="hit test ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.place = self.work / "test project"
        shutil.copytree(KIT / "example", self.place)
        self.project = self.place / "range.project.json"
        self.client = self.place / GOOD / FILE
        self.sender = self.place / SENDER
        self.listener = self.place / GOOD / "Readout.client.luau"

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-ISB", str(ENTRY), *map(str, args)],
                                cwd=self.work, capture_output=True, timeout=12)
        text = (result.stdout + result.stderr).decode(errors="replace")
        self.assertNotIn("Traceback", text)
        self.assertEqual(result.returncode, 0 if ok else 1, text)
        return text

    def token(self, text, action):
        # Treat output as data. Never evaluate a printed command.
        command, = [line for line in text.splitlines()
                    if line.startswith("python -ISB ") and f" {action} " in line]
        return re.search(r"([0-9a-f]{64})'?$", command)[1]

    def plan(self):
        before = snapshot(self.place)
        text = self.cli("plan", self.place)
        self.assertEqual(snapshot(self.place), before)
        return self.token(text, "install")

    def change_map(self, modify):
        doc = json.loads(self.project.read_bytes())
        modify(doc["tree"]["StarterPlayer"]["StarterPlayerScripts"])
        self.project.write_bytes(json.dumps(doc).encode())

    def refuse(self, *args):
        before = snapshot(self.place)
        result = self.cli(*args, ok=False)
        self.assertEqual(snapshot(self.place), before)
        self.assertNotIn("Installed and", result)

    def test_reference_install_retry_verify_and_undo(self):
        self.cli("example")
        demo = self.work / "PulseWindow"
        self.assertEqual({k:v[1] for k,v in snapshot(demo).items()},
                         {k:v[1] for k,v in snapshot(self.place).items()})
        original = snapshot(self.place)
        self.refuse("install", self.project)
        self.refuse("verify", self.project)
        self.assertIn("Recipient player ", self.cli("plan", self.place))
        plan = self.plan()
        text = self.cli("install", self.project, plan)
        receipt = self.token(text, "undo")
        installed = snapshot(self.place)
        self.assertEqual(installed, {**original, GOOD / FILE: installed[GOOD / FILE]})
        data = self.client.read_bytes()
        self.assertIn(b'packet.hit ~= true', data)
        self.assertIn(b'amount > 0 and amount < math.huge', data)
        self.assertIn(b'"Feedback", "DamageDealt"', data)
        self.assertNotIn(b"@@", data)
        for cmd in (("install", self.project, plan), ("plan", self.place), ("verify", self.project)):
            self.assertEqual(self.token(self.cli(*cmd), "undo"), receipt)
            self.assertEqual(snapshot(self.place), installed)
        self.refuse("undo", self.client, "0" * 64)
        self.cli("undo", self.client, receipt)
        self.assertEqual(snapshot(self.place), original)
        self.assertIn("Already absent", self.cli("undo", self.client, receipt))
        self.assertEqual(snapshot(self.place), original)

    def test_click_recipient_on_damage_dedicated_and_tagged_hits(self):
        project = self.project.read_bytes()
        listener = self.listener.read_bytes()
        for event, payload in (("DamageConfirmed", "point, actualDamage"),
                               ("HitConfirmed", "point"), ("FeedbackEvent", '"Hit", point')):
            with self.subTest(event=event):
                self.project.write_bytes(project.replace(b"DamageDealt", event.encode()))
                self.listener.write_bytes(listener.replace(b"DamageDealt", event.encode()))
                source = f'''local storage = game:GetService("ReplicatedStorage")
local channel = storage.Feedback.{event}
local pad = workspace.Target
local owner
pad.Tap.MouseClick:Connect(function(attacker)
    if not owner then owner = attacker return end
    local victim = owner
    if victim == attacker then return end
    local point = pad.Position
    local actualDamage = 5
    channel:FireClient(attacker, {payload})
end)
'''
                self.sender.write_bytes(source.encode())
                plan = self.cli("plan", self.place)
                self.assertIn("Recipient attacker ", plan)
                self.assertIn("confirm in source", plan)
                old = self.token(plan, "install")
                self.sender.write_bytes(source.replace("FireClient(attacker,", "FireClient(victim,").encode())
                before = snapshot(self.place)
                for command in (("plan", self.place), ("install", self.project, old)):
                    text = self.cli(*command, ok=False)
                    self.assertIn("recipient victim", text)
                    self.assertIn("MouseClick player attacker", text)
                    self.assertNotIn("python -ISB", text)
                    self.assertEqual(snapshot(self.place), before)

    def test_pre_mitigation_report_never_offers_or_writes_a_client(self):
        original = self.sender.read_text()
        token = self.plan()
        for deduction, payload in (
            ("hp -= math.floor(amount * (1 - shield))", "amount = amount,"),
            ("local used = math.floor(amount * (1 - shield))\n    hp -= used", "amount = amount,"),
            ("hp = hp - amount * (1 - shield)", "amount = amount,"),
            ("local health = hp\n    health -= math.floor(amount * (1 - shield))", "amount = amount,"),
            ("local target = {Health = hp}\n    target.Health = target.Health - amount * (1 - shield)", "amount = amount,"),
            ("hp -= math.floor(amount * (1 - shield))\n    local stamina = 40\n    stamina -= amount", "amount = amount,"),
            ("hp -= math.floor(amount * (1 - shield))", "actualDamage = amount,"),
            ("hp -= math.floor(amount * (1 - shield))", "pad.Position, amount"),
        ):
            with self.subTest(deduction=deduction, payload=payload):
                body = original.replace("hp -= amount", "local shield = (hp < 80) and 1 or 0.5\n    " + deduction)
                if payload.startswith("pad."):
                    body = re.sub(r"FireClient\(player, \{.*?\}\)", "FireClient(player, " + payload + ")", body, flags=re.S)
                else:
                    body = body.replace("amount = amount,", payload)
                self.sender.write_bytes(body.encode())
                before = snapshot(self.place)
                for command in (("plan", self.place), ("install", self.project),
                                ("install", self.project, token), ("verify", self.project)):
                    text = self.cli(*command, ok=False)
                    self.assertIn("pre-mitigation", text)
                    self.assertIn("Score.server.luau:", text)
                    self.assertIn("applied", text)
                    self.assertNotIn("python -ISB", text)
                    self.assertFalse(self.client.exists())
                    self.assertEqual(snapshot(self.place), before)

    def test_applied_damage_and_unrelated_calculations_remain_installable(self):
        original = self.sender.read_text()
        for calculation, reported in (
            ("local shield = (hp < 80) and 1 or 0.5\n    hp -= amount\n    local stamina = 40\n    stamina -= math.floor(amount * (1 - shield))", "amount"),
            ("local guard = 0.5\n    local bar = {MaxHealth = 100}\n    hp -= amount\n    bar.MaxHealth -= amount * (1 - guard)", "amount"),
            ("local shield = 0.5\n    local target = {Health = hp}\n    local applied = math.floor(amount * (1 - shield))\n    target.Health -= applied", "applied"),
            ("local shield = 1\n    local used = math.floor(amount * (1 - shield))\n    hp -= used", "used"),
            ("local shield = 0.5\n    amount = math.floor(amount * (1 - shield))\n    hp -= amount", "amount"),
            ("local shield = 0.5\n    local before = hp\n    hp -= math.floor(amount * (1 - shield))\n    local lost = before - hp", "lost"),
            ('hp -= amount\n    -- hp -= math.floor(amount * (1 - shield))\n    print("hp -= amount * (1 - shield)")', "amount"),
            ("hp -= amount\n    local bonus, amountExtra, ratio = 100, 5, 0.2\n    bonus -= math.floor(amountExtra * (1 - ratio))", "amount"),
        ):
            with self.subTest(calculation=calculation):
                body = original.replace("hp -= amount", calculation).replace("amount = amount,", "amount = "+reported+",")
                self.sender.write_bytes(body.encode())
                before = snapshot(self.place)
                result = self.cli("install", self.project, self.plan())
                self.assertIn("Verified, unchanged", self.cli("verify", self.project))
                self.cli("undo", self.client, self.token(result, "undo"))
                self.assertEqual(snapshot(self.place), before)

    def test_reported_value_matters_even_when_names_change(self):
        source = self.sender.read_text().replace("local amount =", "local rolled =")
        source = source.replace("hp -= amount", """local guard = if hp > 50 then 0.5 else 1
    local applied = math.floor(rolled * (1 - guard))
    hp -= applied""")
        self.sender.write_bytes(source.replace("amount = amount,", "amount = applied,").encode())
        safe_plan = self.plan()
        self.sender.write_bytes(source.replace("amount = amount,", "amount = rolled,").encode())
        before = snapshot(self.place)
        for args in (("plan", self.place), ("install", self.project, safe_plan)):
            text = self.cli(*args, ok=False)
            self.assertIn("pre-mitigation rolled", text)
            self.assertNotIn("python -ISB", text)
            self.assertEqual(snapshot(self.place), before)

    def test_previous_click_callback_does_not_choose_a_later_recipient(self):
        self.sender.write_bytes(b'''local storage = game:GetService("ReplicatedStorage")
local channel = storage.Feedback.DamageDealt
workspace.Target.Tap.MouseClick:Connect(function(other)
    print(")")
end)
-- workspace.Target.Tap.MouseClick:Connect(function(decoy)
local function report(player, point, amount)
    channel:FireClient(player, point, amount)
end
''')
        self.assertIn("Recipient player ", self.cli("plan", self.place))

    def test_stale_plan_and_edited_client(self):
        plan = self.plan()
        self.sender.write_bytes(self.sender.read_bytes() + b"\n-- changed\n")
        self.refuse("install", self.project, plan)
        plan = self.plan()
        self.listener.write_bytes(self.listener.read_bytes() + b"\n-- changed\n")
        self.refuse("install", self.project, plan)
        plan = self.plan()
        receipt = self.token(self.cli("install", self.project, plan), "undo")
        self.client.write_bytes(self.client.read_bytes() + b"-- my work\n")
        self.refuse("verify", self.project)
        self.refuse("install", self.project, plan)
        self.refuse("undo", self.client, receipt)

    def test_renamed_sender_invalidates_review(self):
        plan = self.plan()
        self.sender.rename(self.sender.with_name("Moved.server.luau"))
        self.refuse("install", self.project, plan)

    def test_review_is_bound_to_the_place_even_without_a_listener(self):
        self.change_map(lambda node: node.pop("Startup"))
        self.listener.unlink()
        plan = self.plan()
        other = self.work / "similar project"
        shutil.copytree(self.place, other)
        before = snapshot(other)
        self.cli("install", other / self.project.name, plan, ok=False)
        self.assertEqual(snapshot(other), before)

    def test_shared_source_file_is_not_a_local_binding(self):
        external = self.work / "separate source"
        external.hardlink_to(self.sender)
        self.refuse("plan", self.place)

    def test_nested_client_project_is_not_the_place(self):
        (self.listener.parent / "nested.project.json").write_bytes(self.project.read_bytes())
        self.refuse("plan", self.place)

    def test_replaced_client_is_not_removed_by_old_receipt(self):
        receipt = self.token(self.cli("install", self.project, self.plan()), "undo")
        copy = self.place / "copy.txt"
        shutil.copy2(self.client, copy)
        os.replace(copy, self.client)
        self.refuse("undo", self.client, receipt)

    def test_existing_client_and_mixed_senders(self):
        self.client.write_bytes(b"-- keep this file\n")
        self.refuse("plan", self.project)
        self.client.unlink()
        self.sender.write_bytes(self.sender.read_bytes().replace(b":FireClient", b":FireAllClients"))
        self.refuse("plan", self.project)
        shutil.copyfile(KIT / "example" / SENDER, self.sender)
        shutil.copyfile(self.sender, self.sender.with_name("Other.server.luau"))
        self.refuse("plan", self.project)

    def test_ambiguous_client_or_project(self):
        another = self.place / "second.project.json"
        shutil.copyfile(self.project, another)
        self.refuse("plan", self.place)
        another.unlink()
        extra = self.place / OTHER / "Other.client.luau"
        shutil.copyfile(self.listener, extra)
        self.refuse("plan", self.place)
        extra.unlink()
        self.listener.unlink()
        self.refuse("plan", self.place)

    def test_file_mapped_listener_never_selects_unrelated_directory(self):
        self.change_map(lambda node: node["Damage Numbers"].update(
            {"$path": self.listener.relative_to(self.place).as_posix()}))
        self.refuse("plan", self.place)

    def test_external_and_overlapping_paths(self):
        for path in ("../elsewhere", str(self.work), OTHER.as_posix()):
            self.change_map(lambda node: node["Damage Numbers"].update({"$path": path}))
            self.refuse("plan", self.place)

    def test_repository_metadata_must_not_be_a_client_folder(self):
        folder = self.place / ".git" / "hooks"
        folder.parent.mkdir()
        shutil.copytree(self.listener.parent, folder)
        self.change_map(lambda node: node["Damage Numbers"].update({"$path": ".git/hooks"}))
        self.refuse("plan", self.place)

    def test_nested_checkout_is_not_an_install_destination(self):
        plan = self.plan()
        (self.client.parent.parent / ".git").write_bytes(b"gitdir: ../separate\n")
        self.refuse("install", self.project, plan)

    def test_linked_client_parent(self):
        plan = self.plan()
        parent = self.client.parent.parent
        outside = self.work / "outside"
        parent.rename(outside)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(parent))
        else:
            parent.symlink_to(outside, target_is_directory=True)
        try:
            before = snapshot(outside)
            self.cli("install", self.project, plan, ok=False)
            self.assertEqual(snapshot(outside), before)
        finally:
            if os.name == "nt":
                parent.rmdir()
            else:
                parent.unlink()


if __name__ == "__main__":
    unittest.main()
