-- Run with luajit tests/reader_progress.lua from the plugin root.
-- Only stub the KOReader services required to load these modules.
for _, module in ipairs({
    "libs/libkoreader-lfs", "docsettings", "json", "ui/uimanager", "ui/widget/infomessage",
    "ui/widget/progressbardialog", "ui/widget/menu", "gettext", "device", "pluginshare",
    "dispatcher", "ui/event",
}) do
    package.loaded[module] = {}
end
local function noop() end
package.loaded.logger = { dbg = noop, info = noop, warn = noop }
package.loaded["ui/elements/reader_menu_order"] = { tools = {} }
package.loaded["ui/widget/container/widgetcontainer"] = { new = function(_, o) return o end }
local reader = dofile("main.lua")
local cache = dofile("cachemanager.lua"):new()
reader.cache_manager = cache
local descriptions = { { percent = 90, text = "ending" }, { percent = 40, text = "meeting" } }
assert(cache:getDescriptionForProgress(descriptions, 39) == "", "future description exposed")
assert(cache:getDescriptionForProgress(descriptions, 40) == "meeting")
assert(cache:getDescriptionForProgress(descriptions, 89) == "meeting")
assert(cache:getDescriptionForProgress(descriptions, 90) == "ending")
assert(reader:getReaderProgress() == 0)

local page, chapter_start = 10, 20
reader.settings = {}
reader.ui = { rolling = {}, document = {
    file = "fixture.epub",
    getCurrentPage = function() return page end,
    getPageCount = function() return 100 end,
    getPageFromXPointer = function(_, xp)
        if xp == "/body/DocFragment[2]" then return chapter_start end
        return 0
    end,
} }
local event = { event = "first meeting", xref = { spine = 1, chapter_len = 100, offset = 0 } }
local missing = { event = "ending", xref = { spine = 99, chapter_len = 100, offset = 0 } }
local hero = { name = "Ivy", aliases = {"Vee"}, events = { event, missing }, descriptions = descriptions }
reader.characters = { hero }
reader.locations = { { name = "Harbor", descriptions = descriptions } }
reader.themes = { "Ending", { name = "Travel", percent = 20 } }
reader.timeline = { event, missing }
reader.xray_data = { analysis_progress = 100 }
-- The footer can be at 100% of chapter one while the book is at 10%.
reader.ui.view = { footer = { settings = { chapter_progress_bar = true }, progress_bar = { percentage = 1 } } }
assert(reader:getReaderProgress() == 10, "used chapter progress as book progress")
cache.searchEntityInForwardCaches = function() error("searched unread caches") end
assert(not reader:matchXRayEntity("Vee"))
assert(not reader:findCharacterByName("Ivy"))
assert(not reader:matchXRayEntity("Harbor"))
assert(not reader:matchXRayEntity("Ending"))
assert(reader:getMenuCounts().timeline == 0)
page = 20
assert(reader:matchXRayEntity("Ivy") == hero)
assert(reader:getMenuCounts().timeline == 1)
assert(reader:getMenuCounts().themes == 1)
assert(reader:matchXRayEntity("Travel"))
local body, events, metadata
reader.loc = { t = function(_, key) return key end }
reader.showNativeDetails = function(_, _, text, details, buttons)
    body = text
    metadata = table.concat(details)
    if buttons and buttons[1] then buttons[1].callback() end
end
reader.showCharacterEventsList = function(_, _, items) events = items end
reader:showCharacterDetails(hero)
assert(body == "unread_material" and #events == 1 and events[1] == event)
local legacy = {name = "Cave", description = "ending", importance = "ending", events = {{percent = 10}}}
assert(reader:isEntityVisible(legacy, page))
reader:showLocationDetails(legacy)
assert(body ~= "ending" and metadata == "", "untimed location details exposed")
assert(not reader:matchXRayEntity("Vee"), "untimed alias exposed")
assert(not reader:isEntityOnPage(hero, "Vee", page))
assert(not reader:isEntityVisible({xref = {spine = 1, offset = -100, chapter_len = 100}}, page))
assert(not reader:getPageForXref({spine = 1, offset = 101, chapter_len = 100}))
assert(reader:getPageForXref({spine = 1, offset = 100, chapter_len = 100}) == 100)
reader:showThemeDetails(legacy)
assert(body ~= "ending")
reader:showHistoricalFigureDetails({name = "Ada", biography = "ending", role = "ending", death_year = 1999})
assert(body ~= "ending" and metadata == "")
reader.summary = "ending"
package.loaded["ui/widget/infomessage"].new = function(_, message) return message end
package.loaded["ui/uimanager"].show = function(_, message) body = message.text end
body = nil
reader:showSummary()
assert(body == "unread_material")
missing.percent = 20
assert(reader:getMenuCounts().timeline == 2)
missing.percent = nil
chapter_start = 30
reader:onDocumentRerendered()
assert(not reader:matchXRayEntity("Ivy"))
reader.settings.show_spoilers = true
assert(reader:matchXRayEntity("Vee") == hero)
reader:showLocationDetails(legacy)
assert(body == "ending" and metadata:find("ending"))
assert(reader:matchXRayEntity("Ivy") == hero)
assert(reader:matchXRayEntity("Harbor"))
assert(reader:getMenuCounts().timeline == 2)
assert(reader:getMenuCounts().themes == 2)
reader:showCharacterDetails(hero)
assert(body == "ending" and #events == 2)
reader:showSummary()
assert(body == "ending")
-- Navigation must remember the original position before seeding the anchor search.
local stack_page, destination
reader.closeAllMenus = noop
reader.ui.link = { addCurrentLocationToStack = function() stack_page = page end }
reader.ui.document.gotoPage = function(_, target) page = target end
reader.ui.document.findText = function() return {} end
package.loaded["ui/event"].new = function(_, kind, target) return { kind, target } end
reader.ui.handleEvent = function(_, action) destination = action end
event.anchor = "absent anchor"
assert(reader:goToEventReference(event))
assert(stack_page == 20 and destination[1] == "GotoPage" and destination[2] == 30)
assert(not reader:goToEventReference({xref = {spine = 1, offset = -100, chapter_len = 100}}))
reader.settings.show_spoilers = false
page = 40
reader.ui.document.findText = function() return {{start="later-occurrence"}} end
reader.ui.document.getPageFromXPointer = function() return 80 end
assert(reader:goToEventReference(event))
assert(destination[1] == "GotoPage" and destination[2] == 30, "anchor jumped into unread material")
page = 10
assert(not reader:matchXRayEntity("Ivy"))
print("Reader progress checks passed")
