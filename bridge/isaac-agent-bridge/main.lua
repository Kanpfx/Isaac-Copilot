local mod = RegisterMod("Isaac Agent Bridge", 1)
local json = require("json")
local version = "0.1.0"
local snapshotSchema = 3
local pollInterval = 100
local maxRequestBytes = 2048
local maxResponseBytes = 262144
local activeSlots = {
    { ActiveSlot.SLOT_PRIMARY, "primary" },
    { ActiveSlot.SLOT_SECONDARY, "secondary" },
    { ActiveSlot.SLOT_POCKET, "pocket" },
    { ActiveSlot.SLOT_POCKET2, "pocket2" },
}
local chargeTypes = { [0] = "normal", "timed", "special" }
local doorSlots = {
    "left", "up", "right", "down", "left_2", "up_2", "right_2", "down_2",
}
local GRID_WIDTH = 13
local modeNames = {
    [Difficulty.DIFFICULTY_NORMAL] = "normal",
    [Difficulty.DIFFICULTY_HARD] = "hard",
    [Difficulty.DIFFICULTY_GREED] = "greed",
    [Difficulty.DIFFICULTY_GREEDIER] = "greedier",
}
local roomNames = {}
for name, id in pairs(RoomType) do
    if name:sub(1, 5) == "ROOM_" then
        roomNames[id] = name:sub(6):lower()
    end
end
local curseNames = { "darkness", "labyrinth", "lost", "unknown", "cursed", "maze", "blind", "giant" }

local runId, gameRunId
local runNumber = 0
local seq = 0
local nextPoll = 0
local passiveIds
local lastMessage
local floorInstance, roomVisit = 0, 0
local floorTag
local mapLinks, pickupIds = {}, {}
local nextPickupId = 0

local function enterRoom()
    roomVisit = roomVisit + 1
    pickupIds = {}
end

local function enterFloor()
    floorInstance = floorInstance + 1
    floorTag = nil
    mapLinks = {}
end

local function optional(read, ...)
    local ok, value, reason = pcall(read, ...)
    if ok then return value, reason end
    return nil, "not_collected"
end

local function gameVariant(room)
    if room and type(room.DamageGridWithSource) == "function" then return "repentance_plus" end
    if REPENTANCE then return "repentance" end
    return json.null
end

local function publish(kind)
    lastMessage = json.encode({
        protocol_version = 1,
        bridge_version = version,
        type = kind,
        run_id = runId,
        game_run_id = gameRunId,
        game_variant = gameVariant(Game():GetRoom()),
    })
    mod:SaveData(lastMessage)
end

local function startRun(_, isContinued)
    local now = Isaac.GetTime()
    local seed = Game():GetSeeds():GetStartSeed() & 0xffffffff
    local previousId, serial, previousSeed
    local saved = mod:LoadData()
    if type(saved) == "string" and #saved <= maxResponseBytes then
        local ok, previous = pcall(json.decode, saved)
        if ok and type(previous) == "table" and type(previous.game_run_id) == "string" then
            previousId = previous.game_run_id
            serial, previousSeed = previousId:match("^([1-9]%d*)%-%d+%-(%d+)$")
        end
    end
    serial = tonumber(serial)
    if not serial or serial >= 999999999999999 then serial = 0 end
    -- Resume the saved game ID when its seed matches the continued run.
    if isContinued and serial > 0 and tonumber(previousSeed) == seed then
        gameRunId = previousId
    else
        gameRunId = string.format("%d-%d-%d", serial + 1, now & 0xffffffff, seed)
    end
    runNumber = runNumber + 1
    runId = now .. "-" .. runNumber
    seq = 0
    nextPoll = 0
    passiveIds = nil
    floorInstance, roomVisit, nextPickupId = 0, 0, 0
    enterFloor()
    enterRoom()
    publish("ready")
end

local function identifyPill(pill, player, itemPool)
    local color = pill & PillColor.PILL_COLOR_MASK
    local identified = itemPool:IsPillIdentified(color)
    local effectId
    if identified and color ~= PillColor.PILL_GOLD then
        local effect = itemPool:GetPillEffect(color, player)
        if type(effect) == "number" and effect >= 0 then effectId = effect end
    end
    return color, identified, effectId
end

local function readInventory(player, itemPool)
    local config = Isaac.GetItemConfig()
    if not passiveIds then
        passiveIds = {}
        for id = 1, config:GetCollectibles().Size - 1 do
            local item = config:GetCollectible(id)
            if item and (item.Type == ItemType.ITEM_PASSIVE or item.Type == ItemType.ITEM_FAMILIAR) then
                passiveIds[#passiveIds + 1] = id
            end
        end
    end

    local items = { passive_collectibles = {}, active_slots = {}, trinkets = {}, pocket_items = {} }
    for _, id in ipairs(passiveIds) do
        local count = player:GetCollectibleNum(id, true)
        if count > 0 then
            items.passive_collectibles[#items.passive_collectibles + 1] = { id = id, count = count }
        end
    end
    for _, entry in ipairs(activeSlots) do
        local slot, name = entry[1], entry[2]
        local id = player:GetActiveItem(slot)
        if id > 0 then
            local definition = config:GetCollectible(id)
            local chargeType = definition and chargeTypes[definition.ChargeType]
            local maxCharge = definition and definition.MaxCharges
            items.active_slots[#items.active_slots + 1] = {
                slot = name,
                id = id,
                charge = player:GetActiveCharge(slot),
                battery_charge = player:GetBatteryCharge(slot),
                charge_type = chargeType,
                max_charge = type(maxCharge) == "number" and maxCharge >= 0 and maxCharge or nil,
            }
        end
    end
    for slot = 0, player:GetMaxTrinkets() - 1 do
        local trinket = player:GetTrinket(slot)
        if trinket > 0 then
            items.trinkets[#items.trinkets + 1] = {
                slot = slot,
                id = trinket & TrinketType.TRINKET_ID_MASK,
                golden = (trinket & TrinketType.TRINKET_GOLDEN_FLAG) ~= 0,
            }
        end
    end
    for slot = 0, player:GetMaxPocketItems() - 1 do
        local card, pill = player:GetCard(slot), player:GetPill(slot)
        if card > 0 then
            local entry = config:GetCard(card)
            local kind = entry and (entry:IsRune() and "rune" or "card") or json.null
            items.pocket_items[#items.pocket_items + 1] = { slot = slot, type = kind, id = card }
        elseif pill > 0 then
            local color, identified, effectId = identifyPill(pill, player, itemPool)
            items.pocket_items[#items.pocket_items + 1] = {
                slot = slot,
                type = "pill",
                id = color,
                giant = (pill & PillColor.PILL_GIANT_FLAG) ~= 0,
                identified = identified,
                effect_id = effectId,
            }
        end
    end
    return items
end

local function readHealth(player)
    local soulHalf, blackHalf = player:GetSoulHearts(), 0
    for index = 1, soulHalf, 2 do
        if player:IsBlackHeart(index) then
            blackHalf = blackHalf + math.min(2, soulHalf - index + 1)
        end
    end
    local rotten = player:GetRottenHearts()
    return {
        red_hearts = math.max(0, player:GetHearts() / 2 - rotten),
        red_heart_containers = player:GetMaxHearts() / 2,
        soul_hearts = (soulHalf - blackHalf) / 2,
        black_hearts = blackHalf / 2,
        bone_hearts = player:GetBoneHearts(),
        golden_hearts = player:GetGoldenHearts(),
        eternal_hearts = player:GetEternalHearts(),
        rotten_hearts = rotten,
        broken_hearts = player:GetBrokenHearts(),
        extra_lives = player:GetExtraLives(),
    }
end

local function readPlayerStats(player)
    local fireDelay = player.MaxFireDelay
    return {
        damage = player.Damage,
        tears_per_second = fireDelay > -1 and math.floor(3000 / (fireDelay + 1) + 0.5) / 100 or json.null,
        movement_speed = player.MoveSpeed,
        tear_range = player.TearRange / 40,
        shot_speed = player.ShotSpeed,
        luck = player.Luck,
    }
end

local function position(index, width)
    if index < 0 then return nil end
    return { x = index % width, y = index // width }
end

local function descriptorId(descriptor)
    local index = descriptor and descriptor.Data and descriptor.ListIndex
    if type(index) == "number" and index >= 0 then return index end
end

local function readMap(level, current, curses)
    if (curses & LevelCurse.CURSE_OF_THE_LOST) ~= 0 then
        return nil, "curse_of_lost"
    end
    local currentId = descriptorId(current)
    if currentId == nil or current.GridIndex < 0 then return nil, "outside_floor_map" end

    local dimension
    for index = 0, 2 do
        if descriptorId(level:GetRoomByIdx(current.SafeGridIndex, index)) == currentId then
            dimension = index
            break
        end
    end
    if dimension == nil then return nil, "not_collected" end

    local descriptors, rooms, visible = level:GetRooms(), {}, {}
    for index = 0, descriptors.Size - 1 do
        local descriptor = descriptors:Get(index)
        local layout = descriptor and descriptor.Data
        local id = descriptorId(descriptor)
        if layout and id ~= nil and descriptor.GridIndex >= 0
            and descriptorId(level:GetRoomByIdx(descriptor.SafeGridIndex, dimension)) == id then
            local visited = descriptor.VisitedCount > 0 or id == currentId
            local flags = math.max(0, descriptor.DisplayFlags)
            local hasIcon = (flags & 4) ~= 0
            if visited or hasIcon or (flags & 1) ~= 0 then
                local node = {
                    id = id,
                    position = position(descriptor.GridIndex, GRID_WIDTH),
                    shape = layout.Shape,
                    visited = visited,
                    type = (visited or hasIcon) and roomNames[layout.Type] or nil,
                }
                if visited then node.cleared = descriptor.Clear end
                rooms[#rooms + 1] = node
                visible[id] = true
            end
        end
    end
    if not visible[currentId] then return nil, "outside_floor_map" end
    return {
        dimension = dimension,
        current_room = currentId,
        rooms = rooms,
        connections = {},
    }, visible
end

local function readDoors(level, room, map, visible)
    local doors = {}
    for index, slot in ipairs(doorSlots) do
        local door = room:GetDoor(index - 1)
        if door then
            local open = door:IsOpen()
            local index = door.TargetRoomIndex
            local descriptor = type(index) == "number" and index >= 0 and level:GetRoomByIdx(index) or nil
            local target = descriptorId(descriptor)
            local known = visible and target ~= nil and visible[target]
            local targetType = descriptor and descriptor.Data and descriptor.Data.Type or door.TargetRoomType
            local secret = targetType == RoomType.ROOM_SECRET or targetType == RoomType.ROOM_SUPERSECRET
                or targetType == RoomType.ROOM_ULTRASECRET
            -- Closed hidden entrances can have a door object even before the wall is opened.
            if open or (targetType ~= nil and not secret) then
                doors[#doors + 1] = {
                    slot = slot,
                    state = open and "open" or (door:IsLocked() and "locked" or "closed"),
                    target_room = known and target or nil,
                }
                if known and map.current_room ~= target then
                    local first, second = math.min(map.current_room, target), math.max(map.current_room, target)
                    local key = first .. ":" .. second
                    mapLinks[key] = { from_room = first, to_room = second }
                end
            end
        end
    end
    return doors
end

local function readTintedRocks(room)
    local rocks = {}
    local width = room:GetGridWidth()
    for index = 0, room:GetGridSize() - 1 do
        local grid = room:GetGridEntity(index)
        if grid and grid.State ~= 2 then
            local kind = grid:GetType()
            if kind == GridEntityType.GRID_ROCKT or kind == GridEntityType.GRID_ROCK_SS then
                rocks[#rocks + 1] = {
                    kind = kind == GridEntityType.GRID_ROCKT and "tinted" or "super_tinted",
                    position = position(index, width),
                }
            end
        end
    end
    return rocks
end

local function readRoomEntities(level, room, curses, player, itemPool)
    local roomType = room:GetType()
    local blindCurse = (curses & LevelCurse.CURSE_OF_BLIND) ~= 0
    local stageType = level:GetStageType()
    local altTreasure = roomType == RoomType.ROOM_TREASURE
        and (stageType == StageType.STAGETYPE_REPENTANCE or stageType == StageType.STAGETYPE_REPENTANCE_B)
    local enemies, groups, pickups, seenPickups = {}, {}, {}, {}
    local width, size = room:GetGridWidth(), room:GetGridSize()
    for _, entity in ipairs(Isaac.GetRoomEntities()) do
        local pickup = entity:ToPickup()
        if pickup and not pickup:IsDead() and pickup:IsVisible() then
            local variant, subtype = pickup.Variant, pickup.SubType
            if variant == PickupVariant.PICKUP_COLLECTIBLE and subtype > 0 then
                local blind = blindCurse and not pickup.Touched
                if type(pickup.IsBlind) == "function" then
                    blind = blind or pickup:IsBlind()
                else
                    -- The base API does not identify the hidden pedestal on the alt path.
                    blind = blind or altTreasure
                end
                if blind then subtype = json.null end
            end
            if variant ~= PickupVariant.PICKUP_COLLECTIBLE or subtype ~= 0 then
                local address = GetPtrHash(pickup)
                local old = pickupIds[address]
                local identifier
                if old and old.seed == pickup.InitSeed then
                    identifier = old.id
                else
                    nextPickupId = nextPickupId + 1
                    identifier = nextPickupId
                end
                seenPickups[address] = { id = identifier, seed = pickup.InitSeed }
                local gridIndex = room:GetGridIndex(pickup.Position)
                local identified, effectId
                if variant == PickupVariant.PICKUP_PILL and subtype > 0 then
                    local _, known, effect = identifyPill(subtype, player, itemPool)
                    identified, effectId = known, effect
                end
                pickups[#pickups + 1] = {
                    id = identifier,
                    position = gridIndex < size and position(gridIndex, width) or nil,
                    variant = variant,
                    subtype = subtype,
                    price = pickup.Price,
                    option_group_id = pickup.OptionsPickupIndex,
                    pill_identified = identified,
                    pill_effect_id = effectId,
                }
            end
        elseif not pickup and entity:IsVisible() and entity:IsActiveEnemy(false)
            and not entity:HasEntityFlags(EntityFlag.FLAG_FRIENDLY) then
            local npc = entity:ToNPC()
            if npc then
                local boss, champion = npc:IsBoss(), npc:IsChampion()
                local key = table.concat({ npc.Type, npc.Variant, npc.SubType, boss and 1 or 0, champion and 1 or 0 }, ":")
                if groups[key] then
                    groups[key].count = groups[key].count + 1
                else
                    local group = {
                        type = npc.Type, variant = npc.Variant, subtype = npc.SubType,
                        count = 1, is_boss = boss, is_champion = champion,
                    }
                    groups[key] = group
                    enemies[#enemies + 1] = group
                end
            end
        end
    end
    pickupIds = seenPickups
    return { enemies = enemies, pickups = pickups }
end

local function percent(fraction)
    return math.floor(math.max(0, math.min(fraction, 1)) * 10000 + 0.5) / 100
end

local function dealChances(game, level, room, player, mode)
    if mode ~= "normal" and mode ~= "hard" then return json.null, json.null end
    local stage, stageType = level:GetStage(), level:GetStageType()
    if level:IsAscent() then return 0, 0 end
    if stage == LevelStage.STAGE1_1 and stageType < StageType.STAGETYPE_REPENTANCE then
        return 0, 0
    end
    if stage < LevelStage.STAGE1_2 or stage > LevelStage.STAGE4_2 or game:GetNumPlayers() ~= 1 then
        return json.null, json.null
    end
    local playerType = player:GetPlayerType()
    if playerType == PlayerType.PLAYER_LAZARUS_B or playerType == PlayerType.PLAYER_LAZARUS2_B
        or player:HasCollectible(CollectibleType.COLLECTIBLE_DUALITY) then
        return json.null, json.null
    end

    -- Split the floor's deal chance using the native deal flags and angel modifiers.
    -- https://wofsauge.github.io/IsaacDocs/rep/Room.html#getdevilroomchance
    local total = math.max(0, math.min(room:GetDevilRoomChance(), 1))
    if total == 0 then return 0, 0 end
    if player:HasCollectible(CollectibleType.COLLECTIBLE_EUCHARIST) then
        return 0, percent(total)
    end

    local angelBonus = level:GetAngelRoomChance()
    local virtues = player:HasCollectible(CollectibleType.COLLECTIBLE_BOOK_OF_VIRTUES)
    local contrition = player:HasCollectible(CollectibleType.COLLECTIBLE_ACT_OF_CONTRITION)
    local devilSpawned = game:GetStateFlag(GameStateFlag.STATE_DEVILROOM_SPAWNED)
    local devilVisited = game:GetStateFlag(GameStateFlag.STATE_DEVILROOM_VISITED)
    local angelSpawned = game:GetStateFlag(GameStateFlag.STATE_FAMINE_SPAWNED)
    if devilSpawned and devilVisited and game:GetDevilRoomDeals() > 0
        and not (virtues or contrition or angelBonus > 0) then
        return percent(total), 0
    end
    if not (devilSpawned or virtues or angelBonus > 0) then
        return percent(total), 0
    end
    if not (devilVisited or angelSpawned) then return 0, percent(total) end

    local devilShare = 0.5
    if player:HasTrinket(TrinketType.TRINKET_ROSARY_BEAD) then devilShare = devilShare / 2 end
    if game:GetDonationModAngel() >= 10 then devilShare = devilShare / 2 end
    if player:HasCollectible(CollectibleType.COLLECTIBLE_KEY_PIECE_1) then devilShare = devilShare * 0.75 end
    if player:HasCollectible(CollectibleType.COLLECTIBLE_KEY_PIECE_2) then devilShare = devilShare * 0.75 end
    if level:GetStateFlag(LevelStateFlag.STATE_EVIL_BUM_KILLED) then devilShare = devilShare * 0.75 end
    local bumLeft = level:GetStateFlag(LevelStateFlag.STATE_BUM_LEFT)
    local evilBumLeft = level:GetStateFlag(LevelStateFlag.STATE_EVIL_BUM_LEFT)
    if bumLeft ~= evilBumLeft then devilShare = devilShare * (bumLeft and 0.9 or 1.1) end
    if angelBonus > 0 or virtues or contrition then devilShare = devilShare * (1 - angelBonus) end
    if virtues then devilShare = devilShare * 0.75 end
    devilShare = math.max(0, math.min(devilShare, 1))
    return percent(total * devilShare), percent(total * (1 - devilShare))
end

local function collectState()
    local player = Isaac.GetPlayer(0)
    local game = Game()
    local level, room = game:GetLevel(), game:GetRoom()
    local tag = table.concat({ level:GetStage(), level:GetStageType(), level:GetDungeonPlacementSeed() }, ":")
    if floorTag and floorTag ~= tag then enterFloor() end
    floorTag = tag
    local itemPool = game:GetItemPool()
    local poolType = itemPool:GetPoolForRoom(room:GetType(), room:GetSpawnSeed())
    local pool = type(poolType) == "number" and poolType >= 0 and { pool_type = poolType } or json.null
    local challenge = Isaac.GetChallenge()
    local mode = challenge > 0 and "challenge:" .. challenge or modeNames[game.Difficulty] or json.null
    local curses, curseMask = {}, level:GetCurses()
    for index, name in ipairs(curseNames) do
        if (curseMask & (1 << (index - 1))) ~= 0 then curses[#curses + 1] = name end
    end
    local devilChance, angelChance = dealChances(game, level, room, player, mode)
    local planetariumChance = json.null
    if type(level.GetPlanetariumChance) == "function" then
        planetariumChance = percent(level:GetPlanetariumChance())
    end

    local current = level:GetCurrentRoomDesc()
    local floorMap, visible = optional(readMap, level, current, curseMask)
    local roomState = optional(readRoomEntities, level, room, curseMask, player, itemPool) or {}
    local roomType = room:GetType()
    roomState.id = descriptorId(current)
    roomState.visit = roomVisit
    roomState.type = roomNames[roomType] or "unknown"
    roomState.type_id = roomType
    roomState.index = level:GetCurrentRoomIndex()
    roomState.is_clear = room:IsClear()
    roomState.doors = optional(readDoors, level, room, floorMap, floorMap and visible)
    roomState.tinted_rocks = optional(readTintedRocks, room)
    if floorMap then
        for _, link in pairs(mapLinks) do
            if visible[link.from_room] and visible[link.to_room] then
                floorMap.connections[#floorMap.connections + 1] = link
            end
        end
        table.sort(floorMap.connections, function(a, b)
            if a.from_room ~= b.from_room then return a.from_room < b.from_room end
            return a.to_room < b.to_room
        end)
    end
    local health = json.null
    if (curseMask & LevelCurse.CURSE_OF_THE_UNKNOWN) == 0 then
        health = optional(readHealth, player) or json.null
    end

    return {
        run = {
            game_variant = gameVariant(room),
            mode = mode,
            floor = {
                instance = floorInstance, stage = level:GetStage(), stage_type = level:GetStageType(),
                name = level:GetName(), curses = curses,
            },
            stats = {
                devil_room_chance = devilChance,
                angel_room_chance = angelChance,
                planetarium_chance = planetariumChance,
            },
            room = roomState,
            map = floorMap,
            map_reason = not floorMap and visible or nil,
            item_pool = pool,
        },
        players = {{
            player_id = 0,
            character = { id = player:GetPlayerType(), name = player:GetName() },
            health = health,
            resources = { coins = player:GetNumCoins(), keys = player:GetNumKeys(), bombs = player:GetNumBombs() },
            stats = optional(readPlayerStats, player),
            inventory = optional(readInventory, player, itemPool),
        }},
    }
end

local function poll()
    if not runId then return end
    local now = Isaac.GetTime()
    if now < nextPoll then return end
    nextPoll = now + pollInterval

    local message = mod:LoadData()
    if type(message) ~= "string" or #message > maxRequestBytes or message == lastMessage then return end
    lastMessage = message
    local ok, request = pcall(json.decode, message)
    if not ok
        or type(request) ~= "table"
        or request.protocol_version ~= 1
        or request.type ~= "request"
        or request.run_id ~= runId
        or request.game_run_id ~= gameRunId
        or type(request.request_id) ~= "string"
        or #request.request_id ~= 32
        or not request.request_id:match("^[0-9a-f]+$")
        or type(request.generation) ~= "string"
        or #request.generation > 20
        or not request.generation:match("^%d+$")
        or (request.command ~= "ping" and request.command ~= "snapshot")
    then
        return
    end

    local reply = {
        protocol_version = 1,
        bridge_version = version,
        type = "reply",
        run_id = runId,
        game_run_id = gameRunId,
        generation = request.generation,
        request_id = request.request_id,
        command = request.command,
        game_variant = gameVariant(Game():GetRoom()),
        status = "ok",
    }
    if request.command == "snapshot" then
        local captured, snapshot = pcall(collectState)
        if captured then
            seq = seq + 1
            reply.seq, reply.snapshot, reply.snapshot_schema = seq, snapshot, snapshotSchema
        else
            reply.status = "error"
        end
    end
    local serialized, encoded = pcall(json.encode, reply)
    if not serialized or #encoded > maxResponseBytes then
        reply.status, reply.seq, reply.snapshot = "error", nil, nil
        encoded = json.encode(reply)
    end
    -- The desktop may have written another request while the snapshot was collected.
    if mod:LoadData() == message then
        mod:SaveData(encoded)
        lastMessage = encoded
    end
end

local function closeRun()
    if not runId then return end
    publish("closed")
    runId, gameRunId = nil, nil
end

mod:AddCallback(ModCallbacks.MC_POST_GAME_STARTED, startRun)
mod:AddCallback(ModCallbacks.MC_POST_NEW_LEVEL, enterFloor)
mod:AddCallback(ModCallbacks.MC_POST_NEW_ROOM, enterRoom)
mod:AddCallback(ModCallbacks.MC_POST_RENDER, poll)
mod:AddCallback(ModCallbacks.MC_PRE_GAME_EXIT, closeRun)
mod:AddCallback(ModCallbacks.MC_POST_GAME_END, closeRun)
