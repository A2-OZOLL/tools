-- A small practice HUD. This script also works before installing the effect.
local ui = game:GetService("Players").LocalPlayer
local receipt = game:GetService("ReplicatedStorage"):WaitForChild("Feedback"):WaitForChild("DamageDealt")
local hud = Instance.new("ScreenGui")
hud.Name = "Practice"
hud.ResetOnSpawn = false
hud.DisplayOrder = 10
hud.Parent = ui:WaitForChild("PlayerGui")

local function row(className, name, y, text)
    local item = Instance.new(className)
    item.Name = name
    item.AnchorPoint = Vector2.new(.5,0)
    item.Position = UDim2.new(.5,0,0,y)
    item.Size = UDim2.new(.94,0,0,32)
    item.BackgroundColor3 = Color3.fromHex("0C1935")
    item.TextColor3 = Color3.fromHex("FFF9E6")
    item.Text = text
    item.Font = Enum.Font.GothamBold
    item.TextSize = 14
    local limit = Instance.new("UISizeConstraint")
    limit.MaxSize = Vector2.new(350,32)
    limit.Parent = item
    item.Parent = hud
    return item
end

local readout = row("TextLabel","Result",6,"Tap the plate. Blue misses. Yellow hits.")
local toggle = row("TextButton","Reduce",40,"")
local function sync()
    toggle.Text = if ui:GetAttribute("HitstopReducedMotion") then "Force reduced motion   /   ON" else "Force reduced motion   /   OFF"
    toggle.TextColor3 = Color3.fromHex("88CCFF")
end
toggle.Activated:Connect(function()
    ui:SetAttribute("HitstopReducedMotion",not ui:GetAttribute("HitstopReducedMotion"))
    sync()
end)
sync()
receipt.OnClientEvent:Connect(function(packet)
    ui:SetAttribute("LastDamage",packet.amount)
    ui:SetAttribute("Reports",(ui:GetAttribute("Reports") or 0) + 1)
    local landed = packet.hit == true and type(packet.amount) == "number" and packet.amount > 0 and packet.amount < math.huge
    readout.Text = if landed then "HIT   /   "..packet.amount.." damage" else "MISS   /   0 damage"
    readout.TextColor3 = Color3.fromHex(if landed then "FFDF32" else "88CCFF")
end)
