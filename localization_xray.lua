-- Localization Manager for X-Ray Plugin (with .po support)

local logger = require("logger")
local gettext = require("gettext")

-- Dynamically discover plugin directory from this script's location
local function getPluginDir()
    local info = debug.getinfo(1, "S")
    local script_path = info.source
    -- Remove leading @ if present
    if script_path:sub(1, 1) == "@" then
        script_path = script_path:sub(2)
    end
    -- Get directory from path (works for both / and \ separators)
    local dir = script_path:match("^(.*)[/\\]")
    if dir then
        logger.info("Localization: Plugin directory discovered:", dir)
        return dir
    end
    -- Fallback to relative path (for Kindle)
    logger.warn("Localization: Could not discover plugin path, using fallback")
    return "plugins/xray.koplugin"
end

local PLUGIN_DIR = getPluginDir()

local Localization = {
    current_language = "en",
    translations = {},
    english = {},
    plugin_dir = PLUGIN_DIR,
}

-- Simple .po file parser
function Localization:parsePO(filepath)
    local translations = {}
    local file = io.open(filepath, "r")

    if not file then
        logger.warn("Localization: Cannot open .po file:", filepath)
        return nil
    end

    local msgid = nil
    local msgstr = nil
    local in_msgid = false
    local in_msgstr = false

    for line in file:lines() do
        -- Skip comments and empty lines
        if line:match("^#") or line:match("^%s*$") then
            goto continue
        end

        -- Start of msgid
        if line:match('^msgid%s+"') then
            -- Save previous translation
            if msgid and msgstr then
                translations[msgid] = msgstr
            end

            msgid = line:match('^msgid%s+"(.*)"')
            msgstr = nil
            in_msgid = true
            in_msgstr = false

        -- Start of msgstr
        elseif line:match('^msgstr%s+"') then
            msgstr = line:match('^msgstr%s+"(.*)"')
            in_msgid = false
            in_msgstr = true

        -- Continuation line
        elseif line:match('^"') then
            local continuation = line:match('^"(.*)"')
            if in_msgid and msgid then
                msgid = msgid .. continuation
            elseif in_msgstr and msgstr then
                msgstr = msgstr .. continuation
            end
        end

        ::continue::
    end

    -- Save last translation
    if msgid and msgstr then
        translations[msgid] = msgstr
    end

    file:close()

    -- Process escape sequences
    for key, value in pairs(translations) do
        value = value:gsub("\\n", "\n")
        value = value:gsub("\\t", "\t")
        value = value:gsub('\\"', '"')
        value = value:gsub("\\\\", "\\")
        translations[key] = value
    end

    return translations
end

local function catalogFor(locale)
    local tag = locale:lower():gsub("-", "_"):match("^[^.@]+") or ""
    if tag == "zh" then return "zh" end
    if not tag:match("^zh_") then return "en" end
    local variant = tag:match("^zh_([^_]+)")
    if variant == "hant" or variant == "tw" or variant == "hk" or variant == "mo" then
        return "zh_TW"
    end
    return "zh"
end

function Localization:init()
    local locale = G_reader_settings and G_reader_settings:readSetting("language")
    local language = catalogFor(locale or gettext.current_lang or "en")
    local dir = self.plugin_dir .. "/languages/"
    self.english = self:parsePO(dir .. "en.po") or {}
    local translations
    if language ~= "en" then
        translations = self:parsePO(dir .. language .. ".po")
    end
    self.current_language = translations and language or "en"
    self.translations = translations or self.english
end

function Localization:getLanguage()
    return self.current_language
end

-- Keep essential controls usable if the installation is incomplete.
local fallbacks = {
    menu_xray = "X-Ray",
    close = "Close",
    error_title = "Error",
    unknown_name = "Unknown",
    event_label = "Event",
    add_note_for = "Add Note for %s",
    invalid_analysis = "Invalid X-Ray data.",
    unread_material = "Keep reading to see this content.",
}

function Localization:t(key, ...)
    local translation = self.translations[key]
    if not translation or translation == "" then
        translation = self.english[key]
    end
    if not translation or translation == "" then
        logger.warn("Localization: Missing translation key:", key)
        translation = fallbacks[key] or key
    end
    if select("#", ...) > 0 then
        local ok, result = pcall(string.format, translation, ...)
        if ok then return result end
        logger.warn("Localization: Format error for key:", key, result)
    end
    return translation
end

return Localization
