-- The highlight around an icon or an action button in three colours: gold (do this now), blue (consider this) and red
-- (urgent). It is the client's animated proc border on a frame of our own, or a plain outline where the client lacks the
-- animation. The middle of the border's art is clear, so the icon under it keeps its colours: never add a fill or change
-- the icon itself. On one button red wins over gold, and gold over blue.
local _, ns = ...
local UI = ns.ui
if not UI then return end

-- 6 x 5 frames, one second a loop, 1.4 times the button's size, as Blizzard and EllesmereUI draw it.
local PROC_ATLAS = "UI-HUD-ActionBar-Proc-Loop-Flipbook"
local PROC_SCALE = 1.4
-- The client's own blue copy of the same animation, with the same frames, size and light sparks.
local BLUE_ATLAS = "RotationHelper-ProcLoopBlue-Flipbook"
local EDGE = 3
local ORDER = { "red", "gold", "blue" }
local RANK = { red = 1, gold = 2, blue = 3 }
-- The colour of each kind for text and the plain outline, and `art`, the tint of its animation. Gold keeps the client's
-- colours. Blue takes the green out of the client's blue, which is nearly cyan. Red tints the gold art, whose ring is
-- (1, 0.89, 0.25) and whose sparks are nearly white: the ring turns red and the sparks a lighter rose, so the movement
-- stays visible. `grey` tints a colourless copy of the gold art, for a client without the blue one.
UI.GLOW = {
    gold = { 1, 0.69, 0.12, art = { 1, 1, 1 } },
    blue = { 0.33, 0.78, 1, art = { 0.62, 0.80, 1 }, grey = { 0.36, 0.80, 1 } },
    red = { 1, 0.28, 0.20, art = { 1, 0.26, 0.45 } },
}

local function atlasInfo(name)
    local get = C_Texture and C_Texture.GetAtlasInfo
    if type(get) == "function" then return get(name) or false end
end

local function animated() return atlasInfo(PROC_ATLAS) ~= false end

-- The tint of a kind's animation, and whether its art has to lose its own colour first.
local function artOf(kind)
    local c = UI.GLOW[kind]
    if c.grey and not atlasInfo(BLUE_ATLAS) then return c.grey, true end
    return c.art, false
end

local function flipbook(tex, kind)
    local _, grey = artOf(kind)
    if tex:SetAtlas(kind == "blue" and not grey and BLUE_ATLAS or PROC_ATLAS) == false then tex:Hide(); return end
    if grey then tex:SetDesaturated(true) end
    local group = tex:CreateAnimationGroup()
    group:SetLooping("REPEAT")
    local flip = group:CreateAnimation("FlipBook")
    flip:SetFlipBookRows(6)
    flip:SetFlipBookColumns(5)
    flip:SetFlipBookFrames(30)
    flip:SetFlipBookFrameWidth(0)
    flip:SetFlipBookFrameHeight(0)
    flip:SetDuration(1)
    return group
end

-- Aura slots accept writes only at creation. Leave the loop running and let the client show it with the slot. The slot
-- has no size yet, so the caller gives the button's.
function UI.cleanseGlow(slot, size)
    local tex
    local ok, started = pcall(function()
        if not animated() then return end
        tex = slot:CreateTexture(nil, "OVERLAY", nil, 1)
        local out = size * (PROC_SCALE - 1) / 2
        tex:SetPoint("TOPLEFT", slot, "TOPLEFT", -out, out)
        tex:SetPoint("BOTTOMRIGHT", slot, "BOTTOMRIGHT", out, -out)
        local group = flipbook(tex, "blue")
        if not group then return end
        local c = artOf("blue")
        tex:SetVertexColor(c[1], c[2], c[3], 1)
        group:Play()
        return true
    end)
    if ok and started then return true end
    if tex then pcall(tex.Hide, tex) end
end

local function proc(f, kind)
    local tex = f:CreateTexture(nil, "OVERLAY")
    tex:SetPoint("CENTER", f, "CENTER")
    local group = flipbook(tex, kind)
    if not group then return end
    f.tex, f.anim, f.parts = tex, group, { tex }
    return true
end

-- All four edges are inside the button, so a clipped button still shows them.
local function outline(f)
    f.parts = {}
    for _, e in ipairs({ { "TOPLEFT", "TOPRIGHT", nil, EDGE }, { "BOTTOMLEFT", "BOTTOMRIGHT", nil, EDGE },
        { "TOPLEFT", "BOTTOMLEFT", EDGE, nil }, { "TOPRIGHT", "BOTTOMRIGHT", EDGE, nil } }) do
        local t = f:CreateTexture(nil, "OVERLAY")
        t:SetColorTexture(1, 1, 1, 1)
        t:SetPoint(e[1], f, e[1])
        t:SetPoint(e[2], f, e[2])
        if e[3] then t:SetWidth(e[3]) else t:SetHeight(e[4]) end
        f.parts[#f.parts + 1] = t
    end
end

local function tint(layer, r, g, b, a)
    for _, t in ipairs(layer.parts) do t:SetVertexColor(r, g, b, a) end
end

local function plainTint(layer)
    local c = layer.color
    tint(layer, c[1], c[2], c[3], 1)
end

-- One colour of one glow, created when it is first needed.
local function layerOf(g, kind)
    local f = g.layers[kind]
    if f then return f end
    f = CreateFrame("Frame", nil, g)
    f:SetAllPoints(g)
    f:SetFrameLevel((g:GetFrameLevel() or 0) + (#ORDER - RANK[kind]))
    f:Hide()
    local ok, made = false, nil
    if animated() then ok, made = pcall(proc, f, kind) end
    if ok and made then
        f.color = artOf(kind)
        f.style = "proc"
    else
        if f.tex then f.tex:Hide() end
        f.tex, f.anim = nil, nil
        outline(f)
        f.color = UI.GLOW[kind]
        f.style = "outline"
    end
    plainTint(f)
    g.layers[kind], UI.glowStyle = f, f.style                  -- "proc" or "outline", for the self-checks
    return f
end

local function showLayer(g, kind, on)
    local f = g.layers[kind]
    if not on then
        if f and f:IsShown() then
            f:Hide()
            if f.anim then f.anim:Stop() end
        end
        return
    end
    f = layerOf(g, kind)
    if f.tex then
        local w, h = g:GetWidth(), g:GetHeight()
        if UI.plain(w, "number") and UI.plain(h, "number") and (w ~= f.w or h ~= f.h) then
            f.w, f.h = w, h
            f.tex:SetSize(w * PROC_SCALE, h * PROC_SCALE)
        end
    end
    if not f:IsShown() then
        f:Show()
        if f.anim then f.anim:Play() end
    end
end

-- The armed cue shows with the plain kind unless that one is as strong or stronger.
local function update(g)
    local plain, armed = g.kind, g.armed and g.armed.kind
    if plain and armed and RANK[plain] <= RANK[armed] then armed = nil end
    g.arming = armed
    for _, kind in ipairs(ORDER) do showLayer(g, kind, kind == plain or kind == armed) end
    if plain then plainTint(layerOf(g, plain)) end
    g:SetShown(plain ~= nil or armed ~= nil)
    if armed then
        tint(layerOf(g, armed), 1, 1, 1, 0)       -- clear until the client's colour is known
        if g.read then g:Paint(g.read) end
    end
end

local methods = {}

-- The kind Lua knows to be right now: "gold", "blue", "red" or nil.
function methods.Set(g, kind)
    if g.kind == kind then return end
    g.kind = kind
    update(g)
end

-- A cue that only the client can switch on, because it depends on hidden health or mana. `set` comes from
-- UI.armed(share, kind); nil takes the cue away. Paint colours it.
function methods.Arm(g, set)
    if g.armed == set then return end
    g.armed, g.read = set, nil
    update(g)
end

-- Colours an armed glow. `read(curve)` returns the client's colour for a step curve, such as
-- UnitHealthPercent("player", true, curve). The colours can be secret, so they are only handed on. Under the share the
-- armed colour shows and a weaker one beneath it is clear. Returns false when the client gives no colour.
function methods.Paint(g, read)
    g.read = read
    local set, kind = g.armed, g.arming
    if not kind then return true end
    local top = layerOf(g, kind)
    local shown = set[kind][top.style] and pcall(methods.apply, top, read, set[kind][top.style])
    if not shown then tint(top, 1, 1, 1, 0) end
    if g.kind then
        local under = layerOf(g, g.kind)
        if not (shown and pcall(methods.apply, under, read, set[g.kind][under.style])) then plainTint(under) end
    end
    return shown and true or false
end

function methods.apply(layer, read, curve)
    tint(layer, read(curve):GetRGBA())
end

-- A glow over `host`, `size` pixels square or as large as the host. `level` is how far above the host it is drawn;
-- bar addons raise their borders by up to 30 levels.
function UI.glow(host, size, level)
    local g = CreateFrame("Frame", nil, host)
    if size then
        g:SetSize(size, size)
        g:SetPoint("CENTER", host, "CENTER")
    else
        g:SetAllPoints(host)
    end
    g:SetFrameLevel((host:GetFrameLevel() or 0) + (level or 3))
    g.layers = {}
    g.Set, g.Arm, g.Paint = methods.Set, methods.Arm, methods.Paint
    g:Hide()
    return g
end

-- A curve over a hidden share of health or mana: the colour is opaque under `share` and clear above it, or the other
-- way round with `above`. Nil when the client has no colour curves.
function UI.step(share, r, g, b, above)
    local util = _G.C_CurveUtil
    if type(util) ~= "table" or type(util.CreateColorCurve) ~= "function" or type(CreateColor) ~= "function" then return end
    local ok, curve = pcall(function()
        local c = util.CreateColorCurve()
        local types = type(Enum) == "table" and Enum.LuaCurveType
        if type(types) == "table" and types.Step ~= nil and c.SetType then c:SetType(types.Step) end
        c:AddPoint(0, CreateColor(r, g, b, above and 0 or 1))
        c:AddPoint(share, CreateColor(r, g, b, above and 1 or 0))
        return c
    end)
    return ok and curve or nil
end

-- The curves of a cue under `share`, or above it with `over`, built once: `kind` is opaque on that side and the weaker
-- colours on the other, each for both styles. Nil when the client has no colour curves.
local sets = {}
function UI.armed(share, kind, over)
    kind = kind or "red"
    local key = kind .. (over and ">" or "") .. share
    local set = sets[key]
    if set == nil then
        set = { share = share, kind = kind }
        for i = RANK[kind], #ORDER do
            local k = ORDER[i]
            local c, art, above = UI.GLOW[k], artOf(k), (k ~= kind) ~= (over == true)
            set[k] = { proc = UI.step(share, art[1], art[2], art[3], above),
                       outline = UI.step(share, c[1], c[2], c[3], above) }
        end
        if not set[kind].proc then set = false end
        sets[key] = set
    end
    return set or nil
end
