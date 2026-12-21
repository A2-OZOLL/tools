-- Existing damage calculation. A click outside the window still returns a position.
local storage = game:GetService("ReplicatedStorage")
local bus = storage:WaitForChild("Feedback")
local dealt = bus.DamageDealt
local pad = workspace.Target
local hp = 100
game:GetService("RunService").Heartbeat:Connect(function()
    pad.Color = Color3.fromHex(if time()%2 < .8 then "FFDF32" else "243B73")
end)
pad.Tap.MouseClick:Connect(function(player)
    if hp == 0 then hp = 100 end
    local hit = time()%2 < .8
    local amount = if hit then math.min(hp, 7) else 0
    hp -= amount
    player:SetAttribute("Remaining",hp)
    dealt:FireClient(player, {
        amount = amount,
        hit = hit,
        position = pad.Position,
    })
end)
