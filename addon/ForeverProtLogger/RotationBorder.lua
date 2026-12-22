-- The Forever meter and chat latch their border style until reload. Read it when
-- enabling the option. The rim's own size handler follows the panel's anchors.
local _, ns = ...

local function selected(e)
    local modules = e._ModuleNS
    if not (modules and e.ForeverBorderOK and e.ForeverBorderOK()) then return end
    local dm, chat = modules.EllesmereUIDamageMeters, modules.EllesmereUIChat
    -- The same shared lookup as EllesmereUIForeverEssentials_Window.lua.
    local kind = dm and dm.DMFvKindShared and dm.DMFvKindShared()
    if not kind then kind = chat and chat.ChatFvKind and chat.ChatFvKind() end
    if kind == "heavy" then
        if e.ForeverHeavy and e.ForeverHeavySeat and e.ForeverHeavyOK and e.ForeverHeavyOK() then
            return kind, e.FOREVER_HEAVY
        end
    elseif (kind == "slim" or kind == "textured") and e.ForeverBorder and e.ForeverBorderSeat then
        return kind, e.FOREVER_BORDER
    end
end

-- EUI_DamageMeters_Style.lua DM_FV crops the 300 x 40 atlas to its warm band,
-- lower bronze rod and shadow. End the shadow above the icon at y = -31.
local function header(f, inset)
    local info = C_Texture and C_Texture.GetAtlasInfo
        and C_Texture.GetAtlasInfo("ui-questtracker-primary-objective-header")
    if not (info and (info.file or info.filename)) then return end
    local l, t = info.leftTexCoord, info.topTexCoord
    local w, h = info.rightTexCoord - l, info.bottomTexCoord - t
    local tex = f:CreateTexture(nil, "BACKGROUND", nil, -6)
    tex:Hide()
    tex:SetTexture(info.file or info.filename)
    tex:SetTexCoord(l + w * 64/300, l + w * 176/300, t + h * 9/40, t + h * 39/40)
    tex:SetPoint("TOPLEFT", f, "TOPLEFT", inset - 2, -inset)
    tex:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", 2 - inset, -29)
    return tex
end

local function build(art, f, e, kind, spec)
    local host = CreateFrame("Frame", nil, f)
    host:Hide() -- A missing piece or a helper error must leave no partial rim.
    art.host = host
    local heavy = kind == "heavy"
    if heavy then host:SetScale(spec.k) end
    host:SetFrameLevel(f:GetFrameLevel() + 1)
    host:SetAllPoints(f)
    local make = heavy and e.ForeverHeavy or e.ForeverBorder
    local seat = heavy and e.ForeverHeavySeat or e.ForeverBorderSeat
    local ring = make(host, "ARTWORK", 0, nil, kind)
    if not ring then return false end
    seat(ring, f)
    -- The meter's body sits inside the chamfers and under the art's inner shadow.
    local body = f:CreateTexture(nil, "BACKGROUND", nil, -8)
    body:Hide()
    body:SetColorTexture(0, 0, 0, 245/255)
    body:SetPoint("TOPLEFT", f, "TOPLEFT", spec.fill, -spec.fill)
    body:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -spec.fill, spec.fill)
    art.body = body
    art.header = header(f, heavy and spec.band or spec.shade)
    return true
end

local function show(art, on)
    art.host:SetShown(on)
    art.body:SetShown(on)
    if art.header then art.header:SetShown(on) end
end

function ns.rotationBorder(ui, f, e)
    local art
    if e then
        local ok, kind, spec = pcall(selected, e)
        if ok and spec then
            ui.borders = ui.borders or {}
            art = ui.borders[kind]
            if art == nil then
                art = {}
                local made, ready = pcall(build, art, f, e, kind, spec)
                if not made or not ready then art = false end
                ui.borders[kind] = art
            end
        end
    end
    if ui.bronze == art then return end
    if ui.bronze then show(ui.bronze, false) end
    ui.bronze = art
    if art then show(art, true) end
    ui.bg:SetShown(not art)
    for _, side in ipairs(ui.edge) do side:SetShown(not art) end
    for _, side in ipairs(ui.inner) do side:SetShown(not art) end
end
