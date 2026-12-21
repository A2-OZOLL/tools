-- Rejoin Check | Fictional Skyline unlock. Run offline with: lune run skyline.luau
-- Change the reader below to "progress" and rerun. Compare the two accepted saves.
-- Only copied tables survive a simulated reload. No live disconnect or receipt is tested.
local reader = "inProgress" -- The writer uses "progress".
local price = 37

local function fresh(tokens)
    return {tokens = tokens, inventory = {}, inProgress = {}}
end

local function pack(p)
    return {
        tokens = p.tokens,
        inventory = table.clone(p.inventory),
        progress = table.clone(p.inProgress),
    }
end

local function loadProfile(saved, key)
    return {
        tokens = saved.tokens,
        inventory = table.clone(saved.inventory),
        inProgress = table.clone(saved[key] or {}),
    }
end

local function order(p)
    if p.inventory.skyline then return "owned" end
    if p.inProgress.skyline then return "resume" end
    if p.tokens < price then return "insufficient" end
    p.tokens -= price
    p.inProgress.skyline = true
    return "selected"
end

local function collect(p)
    if not p.inProgress.skyline or p.inventory.skyline then return false end
    p.inProgress.skyline = nil
    p.inventory.skyline = "Skyline"
    return true
end

local function repeatOrder(p)
    local balance = p.tokens
    local state = order(p)
    assert(state == "owned" and not collect(p))
    assert(p.tokens == balance and p.inventory.skyline == "Skyline" and not p.inProgress.skyline)
    return state
end

local function replay(start, key, accept)
    local saved = pack(fresh(start))
    local p = loadProfile(saved, key)
    assert(order(p) == "selected")
    local candidate = pack(p) -- Interrupt after the debit, before collection.
    assert(candidate.tokens == start - price and candidate.progress.skyline)
    if accept then saved = candidate end -- Rejection keeps the entire previous save.

    p = loadProfile(saved, key)
    local loaded = p.tokens
    local pending = if p.inProgress.skyline then "skyline" else "none"
    local retry = order(p)
    local attempts = ((start - candidate.tokens) + (loaded - p.tokens)) / price
    local grants = if collect(p) then 1 else 0
    -- Retrying must leave the previous snapshot intact.
    assert(loaded == (if accept then start - price else start))
    assert((saved.progress.skyline == true) == accept and not saved.inventory.skyline)

    local finalSave = pack(p)
    local final = loadProfile(finalSave, key)
    local charges = (start - finalSave.tokens) / price
    local items = if final.inventory.skyline == "Skyline" then 1 else 0
    assert(charges == 1 or charges == 2)
    assert((finalSave.inventory.skyline == "Skyline") == (items == 1) and not finalSave.progress.skyline)
    assert(final.tokens == finalSave.tokens and items == grants and not final.inProgress.skyline)
    local again = if items == 1 then repeatOrder(final) else "skipped"

    local write = if accept then "accepted" else "rejected"
    local stored = if saved.progress.skyline then "skyline" else "none"
    local verdict = if items == 0 then "Locked out" elseif charges > 1 then "Charged twice" else "Charged once"
    print(`{start} tokens | first save {write} | read {key} | {verdict}`)
    print(`  Saved {saved.tokens} ({stored}) -> loaded {loaded} ({pending}) | retry {retry} | repeat {again}`)
    print(`  Debits attempted {attempts}, saved {charges} | tokens left {final.tokens} | grants {grants} | items {items}`)
end

print("Skyline costs 37 tokens. Parentheses show the pending order.")
for _, key in {reader, "progress"} do
    -- A normal purchase finishes before saving, so both readers pass.
    local p = fresh(50)
    assert(order(p) == "selected" and collect(p))
    local normal = loadProfile(pack(p), key)
    assert(normal.tokens == 13 and repeatOrder(normal) == "owned")
    print(`Normal purchase | read {key} | 13 tokens left | Skyline owned | repeat blocked`)
    for _, accept in {true, false} do
        for _, start in {37, 74} do
            replay(start, key, accept)
        end
    end
end
