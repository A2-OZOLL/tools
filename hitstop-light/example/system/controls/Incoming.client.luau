-- Incoming damage has a different audience. Leave this listener alone.
local storage = game:GetService("ReplicatedStorage")
local other = storage:WaitForChild("Feedback"):WaitForChild("DamageTaken")
other.OnClientEvent:Connect(function(amount)
    game:GetService("Players").LocalPlayer:SetAttribute("Taken",amount)
end)
