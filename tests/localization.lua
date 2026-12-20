-- Run from the plugin root, including inside the extracted release ZIP.
local function noop() end
package.loaded.logger = { info = noop, warn = noop }
package.loaded.gettext = { current_lang = "C" }
local loc = dofile("./localization_xray.lua")
local locale
G_reader_settings = { readSetting = function(_, key)
    assert(key == "language")
    return locale
end }

loc:init()
assert(loc:getLanguage() == "en")
assert(loc:t("menu_characters") == "Characters")
assert(loc:t("gemini_key_desc"):find('= "AIzaSy..."', 1, true))
assert(loc:t("about_text"):find("\n\n", 1, true))
assert(loc:t("add_note_for", "Mira"):find("Mira", 1, true))

for tag, expected in pairs({
    en_US = "en", fr = "en", zh = "zh", zh_CN = "zh", zh_SG = "zh",
    ["zh-Hans"] = "zh", ["zh-TW.UTF-8"] = "zh_TW", zh_HK = "zh_TW",
    zh_MO = "zh_TW", ["zh-Hant-HK"] = "zh_TW",
}) do
    locale = tag
    loc:init()
    assert(loc:getLanguage() == expected, tag)
    for key in pairs(loc.english) do
        assert(loc.translations[key] and loc.translations[key] ~= "", tag .. ": " .. key)
    end
end

locale = nil
package.loaded.gettext.current_lang = "zh_TW"
loc:init()
assert(loc:t("view_events") == "檢視事件")
loc.translations.view_events = ""
assert(loc:t("view_events") == "View Events")
locale = "zh_CN"
loc:init()
assert(loc:t("view_events") == "查看事件")
local parse = loc.parsePO
loc.parsePO = function(self, file)
    if file:match("/en%.po$") then return parse(self, file) end
end
loc:init()
assert(loc:getLanguage() == "en" and loc:t("menu_characters") == "Characters")
loc.parsePO = noop
loc:init()
assert(loc:t("close") == "Close" and loc:t("missing") == "missing")
print("Reader localization passed")
