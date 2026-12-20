-- Only run inside the disposable profile created by prepare.py.
local home = os.getenv("KO_HOME")
local Device = require("device")
local UIManager = require("ui/uimanager")
if not home or not Device:isEmulator() then return end

local function capture(name)
    UIManager:forceRePaint()
    assert(Device.screen:shot(home .. "/" .. name .. ".png"))
end

local function check(reader)
    local xray = assert(reader.xray, "X-Ray did not load")
    local language = G_reader_settings:readSetting("language") or "en"
    local titles = { en = "X-Ray Quick Access", zh_CN = "X-Ray快速访问", zh_TW = "X-Ray快速訪問" }
    if titles[language] then
        assert(xray.loc:t("quick_menu_title") == titles[language], "Unexpected X-Ray menu language")
    end
    local path = xray:getBookPath()
    assert(path == home .. "/book.epub", "Unexpected test book")
    local pages = reader.document:getPageCount()
    assert(pages > 5, "Check the EPUB and emulator dimensions")
    local mira = assert(xray:matchXRayEntity("Mira"))
    assert(not xray:matchXRayEntity("Noah"))
    assert(xray:getVisibleDescription(mira, xray:getReaderProgress()) == "Beacon keeper.")
    capture("book")
    xray:onShowXRayMenu()
    capture("menu")
    UIManager:close(xray.quick_dialog)
    xray:showCharacterDetails(mira)
    capture("detail")
    xray:closeAllMenus()

    local notes = require("characternotes"):new()
    assert(notes:saveNotes(path, { Mira = { text = "test note" } }))
    assert(notes:loadNotes(path).Mira.text == "test note")
    assert(require("sync"):new{ loc = xray.loc })
    reader.rolling:onGotoPage(pages)
    assert(xray:matchXRayEntity("Noah"))
    assert(xray:getVisibleDescription(mira, xray:getReaderProgress()) == "Ending.")
    reader.rolling:onGotoPage(1)
    assert(not xray:matchXRayEntity("Noah"))
    print("XRAY EMULATOR PASS", Device.model, pages)
    UIManager:quit()
end

local attempts = 0
local function waitForReader()
    local reader = require("apps/reader/readerui").instance
    attempts = attempts + 1
    if reader then
        -- Allow first-run notifications to clear before capturing the menu.
        UIManager:scheduleIn(6, function() check(reader) end)
    elseif attempts < 30 then
        UIManager:scheduleIn(1, waitForReader)
    else
        error("ReaderUI did not start")
    end
end
G_reader_settings:makeTrue("color_rendering")
UIManager:scheduleIn(1, waitForReader)
