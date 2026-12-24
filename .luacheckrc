-- Luacheck settings for the addon. Run from the repository root: luacheck addon
-- The client runs Lua 5.1. The names below are the client API the addon reads and the
-- globals the addon defines (saved variables, slash commands, binding labels, view tables).
-- A new client call or addon global is added here in the change that introduces it.
std = "lua51"
max_line_length = false
exclude_files = { "addon/ForeverProtLogger/*Data.lua" }

-- Not reported: the unused vararg name every file takes from the loader, unused callback
-- arguments, a local or argument that reuses a name from an outer scope (42x, 43x), and an empty
-- branch kept for its comment. Redefining a name in the same scope (41x) is reported.
ignore = { "211/ADDON_NAME", "311/ADDON_NAME", "212", "42.", "43.", "542" }

globals = {
    "BINDING_HEADER_FPL", "BINDING_NAME_FPL_OPEN_SETTINGS", "BINDING_NAME_FPL_TOGGLE_PANEL",
    "FPLLauncher", "FPLOptions", "FPLRotationDB", "FPLSettings",
    "FPL_OnAddonCompartmentClick", "FPL_OnAddonCompartmentEnter",
    "FPL_OnAddonCompartmentLeave", "ForeverProtLoggerDB", "SLASH_FPL1", "SlashCmdList",
    "StaticPopupDialogs",
}

read_globals = {
    "BANK_CONTAINER", "BOOKTYPE_SPELL", "C_ActionBar", "C_AddOns", "C_ClassTalents", "C_Container", "C_CurveUtil",
    "C_Item", "C_NamePlate", "C_Spell", "C_SpellBook", "C_Texture", "C_Timer", "C_TooltipInfo", "C_Traits",
    "C_UnitAuras", "CombatLogGetCurrentEventInfo", "CreateColor", "CreateFrame",
    "CreateSettingsButtonInitializer", "CreateSettingsListSectionHeaderInitializer",
    "ERR_OUT_OF_MANA", "EllesmereUI", "debugprofilestop", "Enum", "EnumerateFrames", "FPLAdvice", "FPLGearScores",
    "FPLRunReview", "FPLServiceHealth",
    "FPLRotationData", "GameFontNormal", "GameTooltip", "GetActionInfo", "GetActionText", "GetAddOnMetadata",
    "GetBindingAction", "GetBuildInfo", "GetCursorPosition", "GetInstanceInfo",
    "GetInventoryItemID", "GetInventoryItemLink", "GetInventoryItemTexture", "GetInventorySlotInfo", "GetMacroBody", "GetMacroIndexByName",
    "GetMacroInfo", "GetMacroSpell", "GetNumShapeshiftForms", "GetNumSubgroupMembers",
    "GetShapeshiftFormInfo", "GetSpellBaseCooldown", "GetSpellTexture", "GetTime",
    "GetWeaponEnchantInfo", "InCombatLockdown", "InterfaceOptionsFrame_OpenToCategory",
    "InterfaceOptions_AddCategory", "IsInGroup", "IsInInstance", "IsInRaid", "IsShiftKeyDown",
    "LibStub", "MinimalSliderWithSteppersMixin", "Minimap", "NO", "NUM_BAG_SLOTS", "PixelUtil", "RAID_CLASS_COLORS",
    "RETRIEVING_ITEM_INFO", "Settings", "StaticPopup_Show", "TRANSMOGRIFIED_HEADER",
    "TooltipDataProcessor", "TooltipUtil", "UIParent", "UISpecialFrames", "UnitAffectingCombat",
    "UnitCanAttack", "UnitCastingInfo", "UnitChannelInfo", "UnitClass", "UnitClassification",
    "UnitCreatureFamily", "UnitCreatureType", "UnitIsBossMob", "UnitIsLieutenant", "UnitPosition", "UnitPowerType",
    "UnitSex", "GetRaidTargetIndex", "IsSpellInRange", "GetSubZoneText", "GetMinimapZoneText",
    "UnitDetailedThreatSituation", "UnitExists", "UnitGroupRolesAssigned", "UnitGUID", "UnitHealth", "UnitHealthMax",
    "UnitHealthPercent", "UnitIsConnected", "UnitIsDead", "UnitIsPlayer", "UnitIsUnit", "UnitIsVisible", "UnitLevel", "UnitName",
    "UnitPower", "UnitPowerMax", "UnitPowerPercent", "UnitStat", "UnitThreatSituation",
    "WOW_PROJECT_CLASSIC", "WOW_PROJECT_ID", "WorldFrame", "YES", "date", "issecretvalue", "time",
}
