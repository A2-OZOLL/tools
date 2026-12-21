-- Fictional 25-coin unlock. Only the JSON profile survives. No disconnect event.
local serde = require("@lune/serde")
local id = "blue"

local function check(coins, persist, mode)
    local p = {coins = coins, used = {}, pending = {}}
    local memory, charges, grants = {}, 0, 0
    local function reload()
        p = serde.decode("json", serde.encode("json", p))
        memory = {}
    end
    local function buy()
        if p.used[id] then return "owned" end
        if p.pending[id] or memory[id] then return "resume" end
        if p.coins < 25 then return "locked" end
        p.coins -= 25
        charges += 1
        if persist then p.pending[id] = true else memory[id] = true end
        return "paid"
    end
    local function finish(key)
        if p.used[key] or not (p.pending[key] or memory[key]) then return false end
        p.pending[key], memory[key] = nil, nil
        p.used[key] = true
        grants += 1
        return true
    end

    if mode == "owned" then
        p.used[id] = true
    else
        assert(buy() == "paid")
        assert(not finish("other"))
        if mode == "normal" then
            assert(finish(id))
        else
            -- Reload after payment and again after the first retry. Finish the second retry.
            for attempt = 1, 2 do
                reload()
                assert(not finish("other"))
                local retry = buy()
                local expected = if persist then "resume" elseif coins == 50 and attempt == 1 then "paid" else "locked"
                assert(retry == expected)
            end
            assert(finish(id) == persist)
        end
    end
    reload()
    assert(not finish(id))
    if mode == "retry" and not persist then
        assert(not p.used[id] and charges == coins / 25 and grants == 0 and p.coins == 0)
    else
        local n = if mode == "owned" then 0 else 1
        assert(buy() == "owned" and not finish(id) and not p.pending[id])
        assert(charges == n and grants == n and p.coins == coins - 25 * n)
    end
    if mode == "retry" then
        print(`start={coins} pending_saved={persist} charges={charges} grants={grants} balance={p.coins} owned={p.used[id] == true}`)
    end
end

for _, coins in {25, 50} do
    for _, persist in {false, true} do
        check(coins, persist, "normal")
        check(coins, persist, "retry")
        if coins == 50 then check(coins, persist, "owned") end
    end
end
print("Controls passed. Disconnect save UNVERIFIED.")
