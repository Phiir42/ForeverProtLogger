-- The section symbols of the addon's pages, drawn with the client's Line regions so that no picture file is needed.
-- Each symbol is a list of strokes on a 24 x 24 grid, x to the right and y down: { x1, y1, x2, y2, ... }.
local _, ns = ...
local UI = ns.ui
if not UI then return end

local GRID, STROKE = 24, 1.75
local STROKES = {
    bolt = { { 14, 2, 4, 14, 11, 14, 9, 22, 20, 10, 13, 10, 14, 2 } },
    chart = { { 4, 21, 4, 13 }, { 12, 21, 12, 3 }, { 20, 21, 20, 8 } },
    check = { { 3, 12, 10, 19, 21, 5 } },
    close = { { 4, 4, 20, 20 }, { 4, 20, 20, 4 } },
    cross = { { 3, 3, 21, 21 }, { 21, 3, 3, 21 }, { 13, 20, 20, 13 }, { 4, 13, 11, 20 } },
    down = { { 4, 8, 12, 16, 20, 8 } },
    flask = { { 7, 3, 17, 3 }, { 9, 3, 9, 10, 3, 21, 21, 21, 15, 10, 15, 3 }, { 7, 15, 17, 15 } },
    gear = { { 2, 6, 8, 3, 12, 7, 16, 3, 22, 6, 22, 12, 18, 12, 18, 21, 6, 21, 6, 12, 2, 12, 2, 6 } },
    guard = { { 12, 2, 3, 5, 3, 13, 6, 18, 12, 22, 18, 18, 21, 13, 21, 5, 12, 2 },
        { 12, 6, 12, 17 }, { 7, 10, 17, 10 } },
    heal = { { 12, 2, 12, 22 }, { 2, 12, 22, 12 } },
    loot = { { 3, 8, 21, 8, 21, 21, 3, 21, 3, 8 }, { 8, 8, 8, 3, 16, 3, 16, 8 }, { 3, 14, 21, 14 } },
    notes = { { 2, 4, 12, 7, 22, 4, 22, 18, 12, 21, 2, 18, 2, 4 }, { 12, 7, 12, 21 } },
    party = { { 5, 7, 9, 3, 13, 7, 9, 11, 5, 7 }, { 2, 21, 2, 17, 9, 14, 16, 17, 16, 21 },
        { 16, 4, 20, 8, 16, 12 }, { 18, 14, 22, 17, 22, 21 } },
    right = { { 8, 4, 16, 12, 8, 20 } },
    tune = { { 2, 6, 22, 6 }, { 2, 12, 22, 12 }, { 2, 18, 22, 18 },
        { 8, 3, 8, 9 }, { 16, 9, 16, 15 }, { 8, 15, 8, 21 } },
}
UI.GLYPHS = STROKES

local function setColor(g, c)
    g.color = c
    for _, line in ipairs(g.lines) do line:SetVertexColor(c[1], c[2], c[3], c[4] or 1) end
end

-- One symbol, `size` pixels square. An unknown name gives an empty frame.
function UI.glyph(parent, name, size, color)
    local g = CreateFrame("Frame", nil, parent)
    g:SetSize(size, size)
    g.lines, g.SetColor = {}, setColor
    local k = size / GRID
    local thickness = math.max(name == "check" and 2.5 or 2, STROKE * k)
    for _, stroke in ipairs(g.CreateLine and STROKES[name] or {}) do
        for i = 1, #stroke - 3, 2 do
            local line = g:CreateLine(nil, "ARTWORK")
            line:SetColorTexture(1, 1, 1, 1)
            line:SetThickness(thickness)
            line:SetStartPoint("TOPLEFT", g, stroke[i] * k, -stroke[i + 1] * k)
            line:SetEndPoint("TOPLEFT", g, stroke[i + 2] * k, -stroke[i + 3] * k)
            g.lines[#g.lines + 1] = line
        end
    end
    g:SetColor(color or UI.C.gold)
    return g
end
