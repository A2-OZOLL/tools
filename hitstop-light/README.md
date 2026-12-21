# Hitstop Light

Open your local Rojo project in a coding assistant. Send the [Hitstop.txt](Hitstop.txt) link or attach the complete file and say

> Add Hitstop Light on confirmed hits only, verify the one new LocalScript and give me the undo command.

A confirmed hit draws a burst at the contact point. At full strength the diamond holds for **150 ms** before it spins away. The pause affects only the marker. Movement, attack animations, physics and damage keep running.

![Same seven damage before and after. The new client adds a burst and a short marker hold.](before-after.png)

## Try it on a practice target

The file includes [this four-file example](example/range.project.json). With Python 3.9+ and Rojo available, put the file in an empty directory. Run the first two commands in PowerShell or a POSIX shell, then use the install and verify commands it prints. Use `python3` in place of `python` if needed.

```sh
python -ISB Hitstop.txt example
python -ISB Hitstop.txt plan PulseWindow
```

Confirm the sender in [Score](example/systems/rules/Score.server.luau) is sending the clicker's result to [Readout](example/front/health%20flashes/Readout.client.luau). After installation, build and open the resulting local file in Studio. Press Play and face the square plate near spawn.

```sh
rojo build PulseWindow/range.project.json -o PulseWindow.rbxlx
```

| Try this | Expected result |
|---|---|
| Tap near the middle of the blue interval | MISS, 0 damage, no new burst |
| Tap when the plate turns yellow | HIT, 7 damage on a fresh target, speed lines and a held diamond |
| Click **Force reduced motion** to turn it on, then hit yellow again | Four short marks fade in 220 ms. No diamond or hold. |

The server decides color timing. Check the HUD if you tap at a transition. Wait half a second between checks so an earlier burst has cleared. The system's reduced-motion preference always wins. The final hit can deal less than seven. The next click starts a fresh target.

## In your own project

The agent looks for a single JSON Rojo place, a declared RemoteEvent under ReplicatedStorage and a direct server confirmation to the hitter. It supports dedicated hit events, literal hit tags, and DamageDealt or DamageConfirmed with a point and actual damage. The point must be a world Vector3 or normalized Vector2. Multiple mapped StarterPlayerScripts folders require a unique matching client listener. Dynamic networking, custom sync rules and ambiguous bindings can stop installation. The agent must check the sender and recipient in source.

The plan prints the first argument to `FireClient`. In a simple `MouseClick` callback it stops if that argument differs from the clicker parameter, even for an alias. A matching name cannot prove who dealt damage. Trace the recipient in source before installing.

The installer needs only Python. Keep the reviewed file outside your project. A plan reads source without editing it. An explicit install adds one `A2HitstopLight.client.luau`. Keep the original entry file and the printed undo command private. Undo checks the file's path, identity, modification time and contents. If any changed, stop and review the file. Running verify again can issue a fresh command for an exact match. Rebuild or sync locally for source changes to take effect. Generated place files are separate from source.

For tuning, set the local player's `HitstopPower` attribute from 0 to 1. Zero disables the effect. Set `HitstopReducedMotion` to true for four marks. The client samples these on each contact.

## Why a miss can still flash

**Zero is truthy in Luau.** Try this in any Luau scratch file.

```lua
local packet = {amount = 0, hit = false, position = {4, 3, -10}}
if packet.amount and packet.position then print("burst") end
```

It prints `burst`. Both practice packets have the same target position, so this check accepted both clicks in the offline test. For this packet shape, check the flag and require finite positive damage before projecting the point.

```lua
local amount = packet.amount
if packet.hit ~= true or type(amount) ~= "number"
    or not (amount > 0 and amount < math.huge) then
    return
end
```

The diagram uses measured client geometry from an offline Luau simulation. Source verification does not simulate gameplay or launch Studio.
