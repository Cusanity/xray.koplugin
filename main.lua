-- X-Ray Plugin for KOReader v2.0.0

local UIManager = require("ui/uimanager")
local InfoMessage = require("ui/widget/infomessage")
local ProgressbarDialog = require("ui/widget/progressbardialog")
local Menu = require("ui/widget/menu")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local logger = require("logger")
local _ = require("gettext")
local Device = require("device")
local Screen = Device.screen
local PluginShare = require("pluginshare")
local Dispatcher = require("dispatcher")
local Event = require("ui/event")

local function newSync(loc)
    local Sync = require("sync")
    return Sync:new{ loc = loc }
end

-- prioritize xray in the tools menu
table.insert(require("ui/elements/reader_menu_order").tools, 1, "xray")

-- KOReader used to ship a standalone frontend/apps/cloudstorage/syncservice module;
-- newer versions removed it and folded its logic into the cloudstorage.koplugin
-- plugin instance (self.ui.cloudstorage) instead. Support both so this plugin keeps
-- working regardless of which KOReader version the user is on. Returns a table with
-- :onShowCloudStorageList(callback), or nil.
local function get_cloud_sync(ui)
    local ok, OldSyncService = pcall(require, "frontend/apps/cloudstorage/syncservice")
    if ok and OldSyncService then
        return {
            onShowCloudStorageList = function(_, callback)
                local dialog = OldSyncService:new{}
                dialog.onClose = function(this) UIManager:close(this) end
                dialog.onConfirm = callback
                UIManager:show(dialog)
            end,
        }
    end
    return ui and ui.cloudstorage
end

local XRayPlugin = WidgetContainer:new{
    name = "xray",
    is_doc_only = true,
}

function XRayPlugin.preventSleep(_, enable)
    if Device:isKindle() then
        if enable then
            os.execute("lipc-set-prop com.lab126.powerd preventScreenSaver 1")
        else
            os.execute("lipc-set-prop com.lab126.powerd preventScreenSaver 0")
        end
    elseif Device:isCervantes() or Device:isKobo() then
        PluginShare.pause_auto_suspend = enable
    end
end

function XRayPlugin:showNativeDetails(title, main_text, metadata_items, extra_buttons)
    local FrameContainer = require("ui/widget/container/framecontainer")
    local ScrollTextWidget = require("ui/widget/scrolltextwidget")
    local VerticalGroup = require("ui/widget/verticalgroup")
    local MovableContainer = require("ui/widget/container/movablecontainer")
    local TitleBar = require("ui/widget/titlebar")
    local ButtonTable = require("ui/widget/buttontable")
    local VerticalSpan = require("ui/widget/verticalspan")
    local CenterContainer = require("ui/widget/container/centercontainer")
    local Geom = require("ui/geometry")
    local Size = require("ui/size")
    local Blitbuffer = require("ffi/blitbuffer")
    local Font = require("ui/font")

    -- 1. Create Title Bar
    local title_bar = TitleBar:new{
        width = Screen:getWidth() * 0.85,
        title = title,
        with_bottom_line = true,
        close_callback = function()
            if self.native_dialog then
                UIManager:close(self.native_dialog)
                self.native_dialog = nil
                UIManager:setDirty(nil, "full")
            end
        end,
        show_parent = self,
    }

    local inner_width = title_bar.width
    local content_padding = Size.padding.large

    -- 2. Create Scroll Text Widget for Description
    -- We use a fixed percentage of screen height for the scroll area
    local scroll_height = math.floor(Screen:getHeight() * 0.4)
    local scroll_widget = ScrollTextWidget:new{
        text = main_text or "",
        width = inner_width - 2 * content_padding,
        height = scroll_height,
        face = Font:getFace("cfont", 20),
        alignment = "left",
        justified = false,
    }

    -- 3. Metadata Section (Dynamic)
    local metadata_widgets = {}
    if metadata_items and #metadata_items > 0 then
        -- Add a bit of space before metadata
        table.insert(metadata_widgets, VerticalSpan:new{ width = Size.padding.default })
        for _, item in ipairs(metadata_items) do
            table.insert(metadata_widgets, require("ui/widget/textwidget"):new{
                text = item,
                face = Font:getFace("xx_smallinfofont", 18),
                width = inner_width - 2 * content_padding,
                padding_left = content_padding,
                padding_right = content_padding,
            })
        end
    end

    -- 4. Actions Section (ButtonTable)
    local buttons = {}

    -- Extra buttons row(s)
    if extra_buttons and #extra_buttons > 0 then
        local row = {}
        for _, btn_def in ipairs(extra_buttons) do
            table.insert(row, {
                text = btn_def.text,
                callback = function()
                    if self.native_dialog then
                        UIManager:close(self.native_dialog)
                        self.native_dialog = nil
                    end
                    if btn_def.callback then
                        btn_def.callback()
                    end
                end,
            })
        end
        table.insert(buttons, row)
    end

    -- Close button row
    table.insert(buttons, {
        {
            text = self.loc:t("close"),
            callback = function()
                if self.native_dialog then
                    UIManager:close(self.native_dialog)
                    self.native_dialog = nil
                    UIManager:setDirty(nil, "full")
                end
            end,
        }
    })

    local button_table = ButtonTable:new{
        width = inner_width,
        buttons = buttons,
        zero_sep = true,
        show_parent = self,
    }

    -- 5. Layout Container (Frame)
    local frame = FrameContainer:new{
        padding = 0,
        margin = 0,
        background = Blitbuffer.COLOR_WHITE,
        radius = Size.radius.window,
        bordersize = Size.border.window,
        VerticalGroup:new{
            align = "center",
            title_bar,
            VerticalSpan:new{ width = Size.padding.medium },
            CenterContainer:new{
                dimen = Geom:new{ w = inner_width, h = scroll_widget:getSize().h },
                scroll_widget
            },
            VerticalGroup:new{
                align = "left",
                unpack(metadata_widgets)
            },
            VerticalSpan:new{ width = Size.padding.medium },
            button_table,
        }
    }

    -- 6. Movable and Widget Container
    self.native_dialog = WidgetContainer:new{
        align = "center",
        dimen = Screen:getSize(),
        MovableContainer:new{
            frame,
        }
    }

    -- Close on tap outside
    self.native_dialog.onTapClose = function(_, ges_ev)
         if ges_ev.pos:notIntersectWith(frame.dimen) then
             UIManager:close(self.native_dialog)
             self.native_dialog = nil
             return true
         end
    end

    -- Link scroll widget to dialog for refreshes
    scroll_widget.dialog = self.native_dialog

    UIManager:show(self.native_dialog)
    UIManager:setDirty(nil, "full")
end

-- Deprecated: Kept as alias if needed, but redirects to native
function XRayPlugin:showHtmlDialog(title, content)
    -- clean html tags for fallback
    local clean_text = content:gsub("<[^>]+>", "")
    self:showNativeDetails(title, clean_text)
end

function XRayPlugin:loadSettings()
    self.settings = self.settings or {}
    local function read_bool(key, default)
        local val = G_reader_settings:readSetting(key)
        if val == nil then return default end
        return val
    end

    self.settings.show_characters = read_bool("xray_show_characters", true)
    self.settings.show_chapter_characters = read_bool("xray_show_chapter_characters", false)
    self.settings.show_character_notes = read_bool("xray_show_character_notes", false)
    self.settings.show_timeline = read_bool("xray_show_timeline", true)
    self.settings.show_historical_figures = read_bool("xray_show_historical_figures", false)
    self.settings.show_locations = read_bool("xray_show_locations", true)
    self.settings.show_spoilers = read_bool("xray_show_spoilers", false)
    self.settings.show_themes = read_bool("xray_show_themes", false)
    self.settings.show_summary = read_bool("xray_show_summary", false)
    self.settings.show_author_info = read_bool("xray_show_author_info", false)

    self.settings.sync_server = G_reader_settings:readSetting("xray_sync_server")
end

function XRayPlugin:init()
    self:loadSettings()

    -- CSS for HTML viewer
    self.css = [[
        @page { margin: 0; }
        body { margin: 0; padding: 0.5em;
            font-family: "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans", sans-serif;
            font-style: normal; font-weight: normal; }
        p { margin-top: 0.5em; margin-bottom: 0.5em;
            font-family: "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans", sans-serif;
            font-style: normal; font-weight: normal; }
        h1, h2, h3 { margin-top: 0.5em; margin-bottom: 0.3em;
            font-family: "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans", sans-serif;
            font-weight: normal; font-style: normal; }
        h1 { font-size: 1.4em; }
        h2 { font-size: 1.25em; }
        h3 { font-size: 1.1em; }
        b, strong { font-family: "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans", sans-serif;
            font-weight: normal; font-style: normal; }
        em, i, cite, var, address, dfn {
            font-family: "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans", sans-serif;
            font-style: normal; font-weight: normal; }
    ]]
    self.ui.menu:registerToMainMenu(self)

    -- Load localization module
    local Localization = require("localization_xray")
    self.loc = Localization
    self.loc:init() -- Load saved language preference

    self:onDispatcherRegisterActions()

    logger.info("XRayPlugin v1.0.0: Initialized with language:", self.loc:getLanguage())
end

-- Get current reader progress as percentage (0-100)
function XRayPlugin:getReaderProgress()
    -- If Full Text Mode (show_spoilers) is enabled, always return 100 to show all data
    if self.settings and self.settings.show_spoilers then
        logger.dbg("XRayPlugin: getReaderProgress returning 100 (Full Text Mode)")
        return 100
    end

    -- The footer progress bar may show chapter progress instead of book progress.
    local doc = self.ui and self.ui.document
    if doc and doc.getCurrentPage and doc.getPageCount then
        local current, total = doc:getCurrentPage(), doc:getPageCount()
        if current and total and total > 1 then
            return math.floor(current * 100 / total)
        end
    end
    local footer = self.ui and self.ui.view and self.ui.view.footer
    if footer and footer.percent_finished then
        return math.floor(footer.percent_finished * 100)
    end

    -- Missing progress must never silently enable Full Text Mode.
    return 0
end

function XRayPlugin:onDocumentRerendered()
    self._chapter_page_cache = nil
end

-- Compute the KOReader page number for a spine xref.
-- Uses a per-book cache (keyed by spine index) for chapter page boundaries.
function XRayPlugin:getPageForXref(xref)
    if not xref or not self.ui or not self.ui.rolling or not self.ui.document then
        return nil
    end
    local spine = xref.spine
    if type(spine) ~= "number" or spine < 0 or spine % 1 ~= 0
            or type(xref.offset) ~= "number" or type(xref.chapter_len) ~= "number"
            or xref.chapter_len <= 0 or xref.offset < 0 or xref.offset > xref.chapter_len then
        return nil
    end
    -- Cache chapter start/end pages by spine index to avoid repeated C++ calls.
    if not self._chapter_page_cache then self._chapter_page_cache = {} end
    if not self._chapter_page_cache[spine] then
        local frag_n = spine + 1
        local frag_xp = frag_n == 1
            and "/body/DocFragment"
            or ("/body/DocFragment[" .. frag_n .. "]")
        local s = self.ui.document:getPageFromXPointer(frag_xp)
        if not s or s <= 0 then return nil end
        local next_xp = "/body/DocFragment[" .. (frag_n + 1) .. "]"
        local e = self.ui.document:getPageFromXPointer(next_xp)
        if not e or e <= s then e = self.ui.document:getPageCount() + 1 end
        self._chapter_page_cache[spine] = {s, e}
    end
    local bounds = self._chapter_page_cache[spine]
    local chapter_pages = math.max(1, bounds[2] - bounds[1])
    local ratio = xref.offset / xref.chapter_len
    -- Generator offsets can equal chapter_len. Stay on the last page of this chapter.
    return math.min(bounds[2] - 1, bounds[1] + math.floor(ratio * chapter_pages)), bounds[1], bounds[2]
end

-- Untimed material (e.g. the combined summary and plain theme names)
-- covers the entire analyzed range, including any chapters still unread.
function XRayPlugin:isAnalysisVisible(progress)
    return progress >= (self.xray_data and self.xray_data.analysis_progress or 100)
end

function XRayPlugin:isEntityVisible(entity, progress)
    if not entity then return false end
    if progress >= 100 then return true end
    if type(entity) == "string" then return self:isAnalysisVisible(progress) end

    -- Prefer the live page mapping. An unresolved reference without a
    -- percentage is not evidence that an event happened at the beginning.
    if entity.xref then
        local page = self:getPageForXref(entity.xref)
        if page then return page <= self.ui.document:getCurrentPage() end
    end
    if entity.percent then return entity.percent <= progress end
    if entity.xref then return false end

    for _, desc in ipairs(entity.descriptions or {}) do
        if desc.percent and desc.percent <= progress then return true end
    end
    for _, event in ipairs(entity.events or {}) do
        if self:isEntityVisible(event, progress) then return true end
    end
    return not entity.descriptions and not entity.events and self:isAnalysisVisible(progress)
end

function XRayPlugin:getVisibleCharacters()
    local progress = self:getReaderProgress()
    local visible = {}
    for _, char in ipairs(self.characters or {}) do
        if self:isEntityVisible(char, progress) then
            table.insert(visible, char)
        end
    end
    return visible
end

-- Called when page changes
function XRayPlugin:onPageUpdate(_pageno)
    -- Auto-load partial cache if available for this new position
    self:syncCacheFromPartials()
end


function XRayPlugin:onDispatcherRegisterActions()

    -- X-Ray Quick Menu action
    Dispatcher:registerAction("xray_quick_menu", {
        category = "none",
        event = "ShowXRayQuickMenu",
        title = self.loc:t("quick_menu_title"),
        reader = true,
        separator = true,
    })

    -- X-Ray Characters action
    Dispatcher:registerAction("xray_characters", {
        category = "none",
        event = "ShowXRayCharacters",
        title = self.loc:t("menu_characters"),
        reader = true,
    })

    -- X-Ray Chapter Characters action
    Dispatcher:registerAction("xray_chapter_characters", {
        category = "none",
        event = "ShowXRayChapterCharacters",
        title = self.loc:t("menu_chapter_characters"),
        reader = true,
    })

    -- X-Ray Timeline action
    Dispatcher:registerAction("xray_timeline", {
        category = "none",
        event = "ShowXRayTimeline",
        title = self.loc:t("menu_timeline"),
        reader = true,
    })

    -- X-Ray Historical Figures action
    Dispatcher:registerAction("xray_historical", {
        category = "none",
        event = "ShowXRayHistorical",
        title = self.loc:t("menu_historical_figures"),
        reader = true,
    })

    -- X-Ray Themes action
    Dispatcher:registerAction("xray_themes", {
        category = "none",
        event = "ShowXRayThemes",
        title = self.loc:t("menu_themes"),
        reader = true,
    })

    -- X-Ray Locations action
    Dispatcher:registerAction("xray_locations", {
        category = "none",
        event = "ShowXRayLocations",
        title = self.loc:t("menu_locations"),
        reader = true,
    })
end

-- Event handlers for Dispatcher actions
function XRayPlugin:onShowXRayQuickMenu()
    self:showQuickXRayMenu()
    return true
end

function XRayPlugin:onShowXRayFullMenu()
    self:showFullXRayMenu()
    return true
end

-- Register X-Ray button in the highlight selection menu
function XRayPlugin:onReaderReady()
    logger.info("XRayPlugin: onReaderReady - registering X-Ray button in highlight menu")

    -- Add X-Ray button to the highlight dialog
    self.ui.highlight:addToHighlightDialog("08_xray", function(highlight_instance)
        return {
            text = "X-Ray",
            show_in_highlight_dialog_func = function()
                self:autoLoadCache()

                if not highlight_instance.selected_text or not highlight_instance.selected_text.text then
                    return false
                end

                local matched_entity, entity_type = self:matchXRayEntity(highlight_instance.selected_text.text)
                if matched_entity then
                    -- Cache the match so we don't have to search again in callback
                    self._cached_xray_match = {entity = matched_entity, type = entity_type}
                    return true
                end

                return false
            end,
            callback = function()
                logger.info("XRayPlugin: X-Ray button clicked")
                if self._cached_xray_match then
                    local entity      = self._cached_xray_match.entity
                    local entity_type = self._cached_xray_match.type
                    self._cached_xray_match = nil
                    logger.warn("[XRAY-DBG] callback: entity_type=", entity_type,
                        "entity.name=", entity and entity.name or "nil",
                        "entity.events count=", entity and entity.events and #entity.events or 0,
                        "self.characters count=", self.characters and #self.characters or 0)
                    logger.warn("[XRAY-DBG] calling highlight_instance:onClose()")
                    highlight_instance:onClose()
                    logger.warn("[XRAY-DBG] onClose() done, scheduling nextTick")
                    UIManager:nextTick(function()
                        logger.warn("[XRAY-DBG] nextTick fired, calling showXRayPopup")
                        self:showXRayPopup(entity, entity_type)
                    end)
                end
            end,
        }
    end)

    logger.info("XRayPlugin: X-Ray button registered successfully")

    -- Auto-download from cloud if sync is configured and no local data exists
    if self.settings.sync_server then
        self:autoLoadCache()
        local book_path = self:getBookPath()
        if book_path and not self.xray_data then
            logger.info("XRayPlugin: No local X-Ray data, attempting auto-download from cloud")
            UIManager:nextTick(function()
                self:downloadXRayData()
            end)
        end
    end
end

function XRayPlugin:onShowXRayCharacters()
    self:showCharacters(true)
    return true
end

function XRayPlugin:onShowXRayChapterCharacters()
    self:showChapterCharacters()
    return true
end

function XRayPlugin:onShowXRayTimeline()
    self:showTimeline(true)
    return true
end

function XRayPlugin:onShowXRayHistorical()
    self:showHistoricalFigures(true)
    return true
end

function XRayPlugin:onShowXRayThemes()
    self:showThemes(true)
    return true
end

function XRayPlugin:onShowXRayLocations()
    self:showLocations(true)
    return true
end

function XRayPlugin:autoLoadCache()
    if not self.cache_manager then
        local CacheManager = require("cachemanager")
        self.cache_manager = CacheManager:new()
    end


    local book_path = self:getBookPath()
    if not book_path then return end

    logger.info("XRayPlugin: Auto-loading cache for:", book_path)

    -- Try new xray_data.json first
    local cached_data = self.cache_manager:getXRayData(book_path)

    -- Fallback to legacy xray_cache.lua if not found
    if not cached_data then
        cached_data = self.cache_manager:loadCache(book_path)
    end

    if cached_data then
        self.xray_data = cached_data
        self.book_data = cached_data
        self.characters = cached_data.characters or {}
        self.locations = cached_data.locations or {}
        self.themes = cached_data.themes or {}
        self.summary = cached_data.summary
        self.timeline = cached_data.timeline or {}
        self._chapter_page_cache = nil  -- invalidate xref page cache for new book
        self.historical_figures = cached_data.historical_figures or {}
        if cached_data.author_info then
            self.author_info = cached_data.author_info
        else
            -- Eğer yapı düz ise (author_bio varsa)
            self.author_info = {
                name = cached_data.author,
                description = cached_data.author_bio,
                birthDate = cached_data.author_birth,
                deathDate = cached_data.author_death
            }
        end
        local cache_age = cached_data.cached_at and math.floor((os.time() - cached_data.cached_at) / 86400) or 0

        logger.info("XRayPlugin: Auto-loaded from cache -", #self.characters, "characters,",
                    cache_age, "days old")

    else
        logger.info("XRayPlugin: No cache found for auto-load")
        return nil
    end
end


-- Handle long-press/text selection for X-Ray entity detection
function XRayPlugin:onHoldWord(word, _word_box, _ges_pos)
    logger.info("=== XRayPlugin: onHoldWord CALLED ===")
    logger.info("XRayPlugin: word=", word)
    logger.info("XRayPlugin: characters count=", self.characters and #self.characters or "nil")
    logger.info("XRayPlugin: locations count=", self.locations and #self.locations or "nil")
    logger.info("XRayPlugin: themes count=", self.themes and #self.themes or "nil")

    if not word or word == "" then
        logger.info("XRayPlugin: onHoldWord - NO WORD, propagating")
        return false
    end

    logger.info("XRayPlugin: Checking word against X-Ray entities:", word)

    -- Try to match against all X-Ray entities
    local matched_entity, entity_type = self:matchXRayEntity(word)
    if matched_entity then
        logger.info("XRayPlugin: MATCHED entity:", matched_entity.name or matched_entity.term, "type:", entity_type)
        self:showXRayPopup(matched_entity, entity_type)
        return true  -- Consume the event (don't show dictionary)
    end

    logger.info("XRayPlugin: ✗ NO X-RAY MATCH for word:", word, "- propagating to other handlers")
    return false  -- No match, allow dictionary/highlight to work
end

-- Match selected text against all X-Ray entities
function XRayPlugin:matchXRayEntity(selected_text)
    if not selected_text or selected_text == "" then
        logger.info("XRayPlugin: matchXRayEntity - empty text")
        return nil, nil
    end

    local normalized = selected_text:lower():gsub("^%s*(.-)%s*$", "%1")
    if normalized == "" then return nil, nil end
    local progress = self:getReaderProgress()
    local allow_aliases = self:isAnalysisVisible(progress)
    local function match(items)
        for _, item in ipairs(items or {}) do
            local entity = type(item) == "string" and { name = item } or item
            if self:matchesEntity(normalized, entity.term or entity.name, allow_aliases and entity.aliases)
                    and self:isEntityVisible(entity, progress) then
                return entity
            end
        end
    end
    local character = match(self.characters)
    if character then return character, "character" end
    local location = match(self.locations)
    if location then return location, "location" end
    local theme = match(self.themes)
    if theme then return theme, "theme" end
    -- Never consult later partial caches during a selection.
    return nil, nil
end

-- Get the visible text of the current page
function XRayPlugin:getCurrentPageText()
    if not self.ui or not self.ui.document then return "" end
    local doc = self.ui.document

    -- EPUB / CRE (rolling): extract text between current-page and next-page xpointers
    if self.ui.rolling then
        local ok1, xp_start = pcall(function() return doc:getXPointer() end)
        if not ok1 or not xp_start then return "" end
        local current_page = doc:getCurrentPage()
        local ok2, xp_end = pcall(function() return doc:getPageXPointer(current_page + 1) end)
        if not ok2 or not xp_end then return "" end
        local ok3, text = pcall(function() return doc:getTextFromXPointers(xp_start, xp_end) end)
        if ok3 and type(text) == "string" then return text end
        return ""
    end

    -- Paged docs (PDF, DjVu): use generic getPageText
    if self.ui.paging then
        local current_page = doc:getCurrentPage()
        local ok, text = pcall(function() return doc:getPageText(current_page) end)
        if ok and type(text) == "string" then return text end
        if ok and type(text) == "table" then
            local parts = {}
            for _, box in ipairs(text) do
                if type(box) == "table" and box.word then
                    table.insert(parts, box.word)
                elseif type(box) == "string" then
                    table.insert(parts, box)
                end
            end
            return table.concat(parts, " ")
        end
        return ""
    end

    return ""
end

-- Check whether an entity's name or any alias appears in page_text
function XRayPlugin:isEntityOnPage(entity, page_text, progress)
    if not page_text or page_text == "" or not entity then return false end
    local text_lower = page_text:lower()
    local name = (entity.name or entity.term or ""):lower()
    if name ~= "" and text_lower:find(name, 1, true) then return true end
    if entity.aliases and self:isAnalysisVisible(progress) then
        for _, alias in ipairs(entity.aliases) do
            local a = (alias or ""):lower()
            if a ~= "" and text_lower:find(a, 1, true) then return true end
        end
    end
    return false
end

-- Helper to check if text matches an entity name
function XRayPlugin.matchesEntity(_, normalized_text, entity_name, aliases)
    if not entity_name then return false end

    local name_lower = entity_name:lower()

    -- Exact match
    if name_lower == normalized_text then
        return true
    end

    -- Only match if selected text is a substring of entity name
    -- This prevents "保" (from "保护") matching "保拉"
    if name_lower:find(normalized_text, 1, true) then
        return true
    end

    -- Check aliases if provided
    if aliases then
        for _, alias in ipairs(aliases) do
            local alias_lower = alias:lower()
            if alias_lower == normalized_text or alias_lower:find(normalized_text, 1, true) then
                return true
            end
        end
    end

    return false
end

-- Show X-Ray entity details with consistent UI for all types
function XRayPlugin:showXRayPopup(entity, entity_type)
    logger.info("XRayPlugin: showXRayPopup - entity_type:", entity_type)

    if entity_type == "character" then
        self:showCharacterDetails(entity)
    elseif entity_type == "location" then
        self:showLocationDetails(entity)
    elseif entity_type == "theme" then
        self:showThemeDetails(entity)
    else
        logger.warn("XRayPlugin: Unknown entity type:", entity_type)
    end
end

function XRayPlugin:getMenuCounts()
    local progress = self:getReaderProgress()

    local function count_filtered(list)
        if not list then return 0 end
        local count = 0
        for _, item in ipairs(list) do
            if self:isEntityVisible(item, progress) then
                count = count + 1
            end
        end
        return count
    end

    return {
        characters = count_filtered(self.characters),
        locations = count_filtered(self.locations),
        themes = count_filtered(self.themes),
        timeline = count_filtered(self.timeline),
        historical_figures = count_filtered(self.historical_figures),
    }
end

-- Safely get current book path
function XRayPlugin:getBookPath()
    if self.ui and self.ui.document and self.ui.document.file then
        return self.ui.document.file
    end
    logger.warn("XRayPlugin: Could not get book path - ui or document missing")
    return nil
end

-- Get current reading progress (works for EPUB, PDF, MOBI, etc.)
function XRayPlugin:getReadingProgress()
    -- Default values
    local current_page = 0
    local total_pages = 0
    local progress = 0

    if not self.ui or not self.ui.document then
        logger.warn("XRayPlugin: No document or UI available")
        return current_page, total_pages, progress
    end

    local doc = self.ui.document

    -- Get total pages
    local success_pages, pages = pcall(function() return doc:getPageCount() end)
    if success_pages and pages and pages > 0 then
        total_pages = pages
    else
        logger.warn("XRayPlugin: Could not get page count")
        return current_page, total_pages, progress
    end

    -- Try multiple methods to get current page
    local methods = {
        -- Method 1: Paging (for PDF, DjVu)
        function()
            if self.ui.paging and type(self.ui.paging.getCurrentPage) == "function" then
                return self.ui.paging:getCurrentPage()
            end
        end,
        -- Method 2: Rolling (for EPUB, MOBI)
        function()
            if self.ui.rolling and type(self.ui.rolling.getCurrentPage) == "function" then
                return self.ui.rolling:getCurrentPage()
            end
        end,
        -- Method 3: Document direct
        function()
            if type(doc.getCurrentPage) == "function" then
                return doc:getCurrentPage()
            end
        end,
        -- Method 4: View state
        function()
            if self.view and self.view.state and self.view.state.page then
                return self.view.state.page
            end
        end,
        -- Method 5: Document settings
        function()
            if self.ui.doc_settings then
                local settings = self.ui.doc_settings
                return settings:readSetting("last_page") or settings:readSetting("page")
            end
        end,
    }

    -- Try each method
    for i, method in ipairs(methods) do
        local success_method, page = pcall(method)
        if success_method then
            local page_num
            if type(page) == "number" then
                page_num = page
            elseif type(page) == "string" then
                page_num = tonumber(page)
            end

            if page_num then
                current_page = math.floor(page_num)
                logger.info("XRayPlugin: Got current page using method", i, ":", current_page)
                break
            end
        end
    end

    -- If still no page, try one more fallback
    if current_page == 0 and self.ui.document then
        local success_fallback, fallback_page = pcall(function()
            -- Try to get from bookmark or last position
            if self.ui.bookmark and self.ui.bookmark.getCurrentPageNumber then
                return self.ui.bookmark:getCurrentPageNumber()
            end
        end)

        if success_fallback and fallback_page then
            current_page = math.floor(tonumber(fallback_page) or 0)
            logger.info("XRayPlugin: Got current page from fallback:", current_page)
        end
    end

    -- Calculate progress
    if total_pages > 0 and current_page > 0 then
        progress = math.floor((current_page / total_pages) * 100)
    end

    logger.info("XRayPlugin: Reading progress -", current_page, "/", total_pages, "=", progress .. "%")

    return current_page, total_pages, progress
end


function XRayPlugin:getXRaySubMenuItems()
    local counts = self:getMenuCounts()
    local items = {}

    if self.xray_data then
        if self.settings.show_characters then
            table.insert(items, {
                text = string.format(
                    "%s%s",
                    self.loc:t("menu_characters"),
                    counts.characters > 0 and (" (" .. counts.characters .. ")") or ""
                ),
                callback = function()
                    self:showCharacters(true)
                end,
            })
        end

        if self.settings.show_chapter_characters then
            table.insert(items, {
                text = self.loc:t("menu_chapter_characters"),
                callback = function()
                    self:showChapterCharacters()
                end,
            })
        end

        if self.settings.show_character_notes then
            table.insert(items, {
                text = self.loc:t("menu_character_notes"),
                callback = function()
                    self:showCharacterNotes()
                end,
            })
        end

        if self.settings.show_timeline then
            table.insert(items, {
                text = self.loc:t("menu_timeline") .. (counts.timeline > 0 and " (" .. counts.timeline .. ")" or ""),
                callback = function()
                    self:showTimeline(true)
                end,
            })
        end

        if self.settings.show_historical_figures then
            table.insert(items, {
                text = string.format(
                    "%s%s",
                    self.loc:t("menu_historical_figures"),
                    counts.historical_figures > 0 and (" (" .. counts.historical_figures .. ")") or ""
                ),
                callback = function()
                    self:showHistoricalFigures(true)
                end,
            })
        end

        if self.settings.show_locations then
            table.insert(items, {
                text = self.loc:t("menu_locations") .. (counts.locations > 0 and " (" .. counts.locations .. ")" or ""),
                callback = function()
                    self:showLocations(true)
                end,
            })
        end

        if self.settings.show_author_info then
            table.insert(items, {
                text = self.loc:t("menu_author_info"),
                callback = function()
                    self:showAuthorInfo()
                end,
            })
        end

        if self.settings.show_summary then
            table.insert(items, {
                text = self.loc:t("menu_summary"),
                callback = function()
                    self:showSummary()
                end,
            })
        end

        if self.settings.show_themes then
            table.insert(items, {
                text = self.loc:t("menu_themes") .. (counts.themes > 0 and " (" .. counts.themes .. ")" or ""),
                callback = function()
                    self:showThemes(true)
                end,
            })
        end
    end

    -- Separator attached to last item
    if #items > 0 then
        items[#items].separator = true
    end


    if self.xray_data then
        table.insert(items, {
            text = self.loc:t("menu_view_options"),
            keep_menu_open = true,
            callback = function()
                self:showViewOptions()
            end,
        })

        table.insert(items, {
            text = self.loc:t("menu_full_analysis"),
            checked_func = function() return self.settings.show_spoilers end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_spoilers = not self.settings.show_spoilers
                G_reader_settings:saveSetting("xray_show_spoilers", self.settings.show_spoilers)
                -- Force sync immediately so user sees effect
                self:syncCacheFromPartials()
            end,
        })
    end

    table.insert(items, {
        text = self.loc:t("menu_cloud_sync"),
        keep_menu_open = true,
        sub_item_table = {
            {
                text = self.loc:t("menu_manage_server"),
                keep_menu_open = true,
                callback = function(touchmenu_instance)
                     self:manageSyncServer(touchmenu_instance)
                end,
            },
            {
                text_func = function()
                    local book_path = self:getBookPath()
                    local override = book_path and self:getRemoteSubdirOverride(book_path)
                    if override then
                        return self.loc:t("menu_match_remote_active")
                    end
                    return self.loc:t("menu_match_remote")
                end,
                enabled_func = function() return self.settings.sync_server ~= nil end,
                keep_menu_open = true,
                callback = function()
                    self:showRemoteMatchPicker()
                end,
            },
            {
               text = self.loc:t("menu_upload_xray"),
               enabled_func = function() return self.settings.sync_server ~= nil end,
               callback = function()
                   self:uploadXRayData()
               end,
            },
            {
               text = self.loc:t("menu_download_xray"),
               enabled_func = function() return self.settings.sync_server ~= nil end,
               callback = function()
                   self:downloadXRayData(true)
               end,
            },
            {
                text = self.loc:t("menu_clear_xray"),
                keep_menu_open = true,
                callback = function()
                    self:clearCache()
                end,
            },
        }
    })

    table.insert(items, {
        text_func = function()
            if self._xray_receiver and self._xray_receiver:isRunning() then
                local addr = self._xray_receiver._display_addr or "?"
                return self.loc:t("menu_receive_from_pc") .. " [" .. addr .. "]"
            end
            return self.loc:t("menu_receive_from_pc")
        end,
        keep_menu_open = true,
        checked_func = function()
            return self._xray_receiver ~= nil and self._xray_receiver:isRunning()
        end,
        callback = function()
            self:togglePCReceiver()
        end,
    })

    return items
end

function XRayPlugin:addToMainMenu(menu_items)
    logger.info("XRayPlugin: addToMainMenu called")

    -- Load settings
    if not self.settings then self.settings = {} end
    local saved_server = G_reader_settings:readSetting("xray_sync_server")
    if saved_server then
        self.settings.sync_server = saved_server
    end


    self.ui:registerKeyEvents({
        ShowXRayMenu = {
            { "Alt", "X" },
            event = "ShowXRayMenu",
        },
        XRayUploadSync = {
            event = "XRayUploadSync",
        },
        XRayDownloadSync = {
            event = "XRayDownloadSync",
        },
    })

    -- Load visibility settings
    local function load_bool_setting(key, default)
        local val = G_reader_settings:readSetting(key)
        if val == nil then return default end
        return val
    end

    self.settings.show_characters = load_bool_setting("xray_show_characters", true)
    self.settings.show_chapter_characters = load_bool_setting("xray_show_chapter_characters", false)
    self.settings.show_character_notes = load_bool_setting("xray_show_character_notes", false)
    self.settings.show_timeline = load_bool_setting("xray_show_timeline", true)
    self.settings.show_historical_figures = load_bool_setting("xray_show_historical_figures", false)
    self.settings.show_locations = load_bool_setting("xray_show_locations", true)
    self.settings.show_themes = load_bool_setting("xray_show_themes", false)
    self.settings.show_summary = load_bool_setting("xray_show_summary", false)
    self.settings.show_author_info = load_bool_setting("xray_show_author_info", false)

    -- Use sub_item_table_func for lazy evaluation (sync on open) and native styling
    menu_items.xray = {
        text_func = function()
            -- Show current reader progress (what filtering uses)
            local reader_pct = self:getReaderProgress()
            return self.loc:t("menu_xray") .. " (" .. reader_pct .. "%)"
        end,
        sorting_hint = "tools",
        sub_item_table_func = function()
            self:syncCacheFromPartials()
            return self:getXRaySubMenuItems()
        end,
    }

    logger.info("XRayPlugin: Menu item 'xray' added successfully with Gemini Model option")

    self:registerActions()
end

function XRayPlugin:registerActions()
    Dispatcher:registerAction("xray_upload_sync", {
        category = "none",
        event = "XRayUploadSync",
        title = self.loc:t("menu_upload_xray"),
        reader = true,
    })
    Dispatcher:registerAction("xray_download_sync", {
        category = "arg",
        event = "XRayDownloadSync",
        title = self.loc:t("menu_download_xray"),
        reader = true,
    })
end

function XRayPlugin:showLanguageSelection()
    local ButtonDialog = require("ui/widget/buttondialog")
    local function changeLang(lang_code)
        UIManager:close(self.ldlg)

        if self.loc then
            self.loc:setLanguage(lang_code)
        end

        UIManager:show(InfoMessage:new{
            text = self.loc:t("language_changed") .. "\n\n" .. self.loc:t("please_restart"),
            timeout = 4
        })
    end

    local buttons = {
        {
            {
                text = "简体中文 " .. (self.loc:getLanguage() == "zh" and "*" or ""),
                callback = function() changeLang("zh") end
            }
        },
    }

    self.ldlg = ButtonDialog:new{title = "语言", buttons = buttons}
    UIManager:show(self.ldlg)
end

function XRayPlugin:closeAllMenus()
    local function close_widget(w)
        if w then UIManager:close(w) end
    end

    close_widget(self.characters_menu)
    self.characters_menu = nil

    close_widget(self.chapter_characters_menu)
    self.chapter_characters_menu = nil

    close_widget(self.timeline_menu)
    self.timeline_menu = nil

    close_widget(self.historical_menu)
    self.historical_menu = nil

    close_widget(self.location_menu)
    self.location_menu = nil

    close_widget(self.theme_menu)
    self.theme_menu = nil

    close_widget(self.notes_menu)
    self.notes_menu = nil

    close_widget(self.events_menu)
    self.events_menu = nil

    if self.native_dialog then
        UIManager:close(self.native_dialog)
        self.native_dialog = nil
        UIManager:setDirty(nil, "full")
    end
end

function XRayPlugin:showCharacters(filter_to_page)
    if not self.characters or #self.characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_character_data"),
            timeout = 3,
        })
        return
    end

    local page_text = filter_to_page and self:getCurrentPageText() or nil
    local items = {}

    -- Page filter toggle
    table.insert(items, {
        text = self.loc:t(filter_to_page and "filter_current_page_on" or "filter_current_page_off"),
        callback = function()
            if self.characters_menu then
                UIManager:close(self.characters_menu)
                self.characters_menu = nil
            end
            self:showCharacters(not filter_to_page)
        end,
    })

    -- Add search option
    table.insert(items, {
        text = self.loc:t("search_character"),
        callback = function()
            self:showCharacterSearch()
        end
    })

    -- Add characters
    local progress = self:getReaderProgress()
    local total_count = 0

    for i, char in ipairs(self.characters) do
        if self:isEntityVisible(char, progress) then
            if char and type(char) == "table" then
                local name = char.name
                if type(name) ~= "string" or name == "" then
                    name = self.loc:t("unknown_character")
                end
                local text = name
                if text and type(text) == "string" and #text > 0 then
                    total_count = total_count + 1
                    if not filter_to_page or self:isEntityOnPage(char, page_text, progress) then
                        table.insert(items, {
                            text = text,
                            callback = function()
                                self:showCharacterDetails(char)
                            end
                        })
                    end
                else
                    logger.warn("XRayPlugin: Skipping character with invalid text at index", i)
                end
            else
                logger.warn("XRayPlugin: Skipping invalid character at index", i)
            end
        end
    end

    -- items[1] = filter toggle, items[2] = search; need at least one character entry
    if #items < 3 then
        UIManager:show(InfoMessage:new{
            text = filter_to_page and self.loc:t("no_entities_on_page") or self.loc:t("no_character_data"),
            timeout = 3,
        })
        return
    end

    local filtered_count = #items - 2
    local count_str = filter_to_page
        and " (" .. filtered_count .. "/" .. total_count .. ")"
        or  " (" .. total_count .. ")"
    self.characters_menu = Menu:new{
        title = self.loc:t("menu_characters") .. count_str,
        item_table = items,
        -- is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }

    UIManager:show(self.characters_menu)
end

-- showCharacterDetails consolidated to implementation at line 2022

function XRayPlugin:manageSyncServer(touchmenu_instance)
    local cs = get_cloud_sync(self.ui)
    if not cs then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("cloud_sync_unavailable"),
            timeout = 3,
        })
        return
    end
    local server = self.settings.sync_server
    local edit_cb = function()
        cs:onShowCloudStorageList(function(sv)
            self.settings.sync_server = sv
            G_reader_settings:saveSetting("xray_sync_server", sv)
            if touchmenu_instance then touchmenu_instance:updateItems() end
            UIManager:show(InfoMessage:new{
                text = self.loc:t("server_saved"),
                timeout = 2
            })
        end)
    end

    if not server then
        edit_cb()
        return
    end

    -- If server exists, ask to edit or delete
    local ButtonDialog = require("ui/widget/buttondialog")
    local type = server.type == "dropbox" and " (DropBox)" or " (WebDAV)"

    local dialogue
    dialogue = ButtonDialog:new{
        title = (self.loc:t("cloud_storage")) .. ":\n" .. server.name .. type,
        buttons = {
            {
                {
                    text = self.loc:t("delete"),
                    callback = function()
                        UIManager:close(dialogue)
                        self.settings.sync_server = nil
                        G_reader_settings:delSetting("xray_sync_server")
                        if touchmenu_instance then touchmenu_instance:updateItems() end
                    end
                },
                {
                    text = self.loc:t("edit"),
                    callback = function()
                        UIManager:close(dialogue)
                        edit_cb()
                    end
                },
                {
                    text = self.loc:t("close"),
                    callback = function()
                        UIManager:close(dialogue)
                    end
                }
            }
        }
    }
    UIManager:show(dialogue)
end



function XRayPlugin:showViewOptions()
    local TouchMenu = require("ui/widget/touchmenu")
    local items = {
        icon = "appbar.settings",
        text = self.loc:t("menu_view_options"),
        {
            text = self.loc:t("menu_characters"),
            checked_func = function() return self.settings.show_characters end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_characters = not self.settings.show_characters
                G_reader_settings:saveSetting("xray_show_characters", self.settings.show_characters)
            end,
        },
        {
            text = self.loc:t("menu_chapter_characters"),
            checked_func = function() return self.settings.show_chapter_characters end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_chapter_characters = not self.settings.show_chapter_characters
                G_reader_settings:saveSetting("xray_show_chapter_characters", self.settings.show_chapter_characters)
            end,
        },
        {
            text = self.loc:t("menu_character_notes"),
            checked_func = function() return self.settings.show_character_notes end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_character_notes = not self.settings.show_character_notes
                G_reader_settings:saveSetting("xray_show_character_notes", self.settings.show_character_notes)
            end,
        },
        {
            text = self.loc:t("menu_timeline"),
            checked_func = function() return self.settings.show_timeline end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_timeline = not self.settings.show_timeline
                G_reader_settings:saveSetting("xray_show_timeline", self.settings.show_timeline)
            end,
        },
        {
            text = self.loc:t("menu_historical_figures"),
            checked_func = function() return self.settings.show_historical_figures end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_historical_figures = not self.settings.show_historical_figures
                G_reader_settings:saveSetting("xray_show_historical_figures", self.settings.show_historical_figures)
            end,
        },
        {
            text = self.loc:t("menu_locations"),
            checked_func = function() return self.settings.show_locations end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_locations = not self.settings.show_locations
                G_reader_settings:saveSetting("xray_show_locations", self.settings.show_locations)
            end,
        },
        {
            text = self.loc:t("menu_themes"),
            checked_func = function() return self.settings.show_themes end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_themes = not self.settings.show_themes
                G_reader_settings:saveSetting("xray_show_themes", self.settings.show_themes)
            end,
        },
        {
            text = self.loc:t("menu_summary"),
            checked_func = function() return self.settings.show_summary end,
            keep_menu_open = true,
            callback = function()
                self.settings.show_summary = not self.settings.show_summary
                G_reader_settings:saveSetting("xray_show_summary", self.settings.show_summary)
            end,
        },
        {
            text = self.loc:t("menu_author_info"),
            checked_func = function() return self.settings.show_author_info end,
            keep_menu_open = true,
            separator = true,
            callback = function()
                self.settings.show_author_info = not self.settings.show_author_info
                G_reader_settings:saveSetting("xray_show_author_info", self.settings.show_author_info)
            end,
        },

    }

    local menu = TouchMenu:new{
        width = Screen:getWidth(),
        height = Screen:getHeight(),
        tab_item_table = { items },
    }
    UIManager:show(menu)
end

-- Toggle the PC receiver server on/off and show connection info to the user.
function XRayPlugin:togglePCReceiver()
    if not self._xray_receiver then
        local XRayReceiver = require("xray_receiver")
        self._xray_receiver = XRayReceiver:new{}
    end

    if self._xray_receiver:isRunning() then
        self._xray_receiver:stop()
        UIManager:show(InfoMessage:new{
            text = self.loc:t("receiver_stopped"),
            timeout = 2,
        })
    else
        local ok, result = self._xray_receiver:start(self, 8763)
        if ok then
            local ip = self._xray_receiver:getDeviceIP() or "?"
            self._xray_receiver._display_addr = ip .. ":" .. tostring(result)
            UIManager:show(InfoMessage:new{
                text = self.loc:t("receiver_waiting_fmt", result, ip),
                timeout = nil,  -- stay until tapped
            })
        else
            UIManager:show(InfoMessage:new{
                text = self.loc:t("receiver_start_failed", result or "?"),
                timeout = 4,
            })
        end
    end
end

-- Stop receiver when plugin is closed or device suspends
function XRayPlugin:onSuspend()
    if self._xray_receiver and self._xray_receiver:isRunning() then
        self._xray_receiver:stop()
    end
end

function XRayPlugin:onCloseWidget()
    if self._xray_receiver and self._xray_receiver:isRunning() then
        self._xray_receiver:stop()
    end
end

function XRayPlugin:appendSyncErrors(message, errors)
    if not errors or #errors == 0 then return message end
    local lines = { message, "", self.loc:t("sync_error_details") }
    for i = 1, math.min(#errors, 3) do
        table.insert(lines, errors[i])
    end
    if #errors > 3 then
        table.insert(lines, self.loc:t("sync_more_errors"):format(#errors - 3))
    end
    return table.concat(lines, "\n")
end

function XRayPlugin:uploadXRayData()
    if not self.settings.sync_server then return end

    local msg = InfoMessage:new{ text = self.loc:t("uploading"), timeout = nil }
    UIManager:show(msg)

    -- Ensure Cache Manager is loaded
    self:autoLoadCache() -- Ensures self.cache_manager exists

    if not self.sync then
        self.sync = newSync(self.loc)
    end

    local book_path = self:getBookPath()
    if book_path then
        self.sync:upload(self.cache_manager, self.settings.sync_server, book_path, function(success, fail, errors)
            UIManager:close(msg)

            local result_msg = string.format(self.loc:t("upload_complete"), success, fail)

            result_msg = self:appendSyncErrors(result_msg, errors)

            UIManager:show(InfoMessage:new{
                text = result_msg,
                timeout = 10 -- Longer timeout to read errors
            })
        end)
    else
        UIManager:close(msg)
    end
end

-- Retrieve any manually set remote .sdr folder for this book
function XRayPlugin.getRemoteSubdirOverride(_, book_path)
    if not book_path then return nil end
    local mapping = G_reader_settings:readSetting("xray_remote_mapping") or {}
    return mapping[book_path]
end

-- Persist a manual remote .sdr folder mapping for this book
function XRayPlugin.setRemoteSubdirOverride(_, book_path, sdr_name)
    if not book_path then return end
    local mapping = G_reader_settings:readSetting("xray_remote_mapping") or {}
    mapping[book_path] = sdr_name
    G_reader_settings:saveSetting("xray_remote_mapping", mapping)
end

-- Show a picker that lists remote .sdr folders ranked by filename similarity
function XRayPlugin:showRemoteMatchPicker()
    if not self.settings.sync_server then return end

    local book_path = self:getBookPath()
    if not book_path then
        UIManager:show(InfoMessage:new{ text = self.loc:t("error_no_book_open"), timeout = 3 })
        return
    end

    local msg = InfoMessage:new{ text = self.loc:t("matching_remote"), timeout = nil }
    UIManager:show(msg)
    UIManager:forceRePaint()

    if not self.sync then self.sync = newSync(self.loc) end

    local server = self.settings.sync_server
    local api = self.sync:getApi(server)
    local folders = self.sync:listRemoteSdrFolders(api, server, server.url)

    UIManager:close(msg)

    if not folders or #folders == 0 then
        local text = folders and self.loc:t("remote_match_no_folders") or self.loc:t("sync_listing_failed")
        UIManager:show(InfoMessage:new{ text = text, timeout = 4 })
        return
    end

    local local_filename = book_path:match("([^/\\]+)$") or ""
    local current_override = self:getRemoteSubdirOverride(book_path)

    -- Score and sort: best match first
    local scored = {}
    for _, name in ipairs(folders) do
        table.insert(scored, { name = name, score = self.sync:scoreMatch(name, local_filename) })
    end
    table.sort(scored, function(a, b) return a.score > b.score end)

    local menu_items = {}
    for _, entry in ipairs(scored) do
        local label = string.format("[%d] %s", entry.score, entry.name)
        if entry.name == current_override then
            label = label .. " ✓"
        end
        table.insert(menu_items, {
            text = label,
            callback = function()
                UIManager:close(self._remote_match_menu)
                self._remote_match_menu = nil
                self:setRemoteSubdirOverride(book_path, entry.name)
                UIManager:show(InfoMessage:new{
                    text = string.format(self.loc:t("remote_match_set"), entry.name),
                    timeout = 3,
                })
            end,
        })
    end

    self._remote_match_menu = Menu:new{
        title = self.loc:t("remote_match_title"),
        item_table = menu_items,
        is_borderless = true,
        is_popout = false,
        width = Screen:getWidth(),
        height = Screen:getHeight(),
        onMenuHold = function() end,
        close_callback = function()
            UIManager:close(self._remote_match_menu)
            self._remote_match_menu = nil
        end,
    }
    UIManager:show(self._remote_match_menu)
end

function XRayPlugin:downloadXRayData(force_download)
    -- force_download: if true, it means triggered from menu, so we want to potentially overwrite/clear
    -- if nil/false, it means triggered by gesture/auto, so we want to be safe (skip if exists)

    if not self.settings.sync_server then return end

    local function do_download(force)
        local msg = InfoMessage:new{ text = self.loc:t("listing_files"), timeout = nil }
        UIManager:show(msg)
        UIManager:forceRePaint()

        -- Ensure Cache Manager is loaded
        self:autoLoadCache()

        if not self.sync then
            self.sync = newSync(self.loc)
        end

        local pd = nil

        local book_path = self:getBookPath()
        if book_path then
            local override = self:getRemoteSubdirOverride(book_path)
            self.sync:download(
                self.cache_manager,
                self.settings.sync_server,
                book_path,
                function(success, fail, errors, skipped)
                if pd then
                    pd:close()
                end
                if msg then UIManager:close(msg) end

                -- Reload cache
                self:autoLoadCache()

                skipped = skipped or 0
                local result_msg = string.format(self.loc:t("download_complete"), success, fail, skipped)

                result_msg = self:appendSyncErrors(result_msg, errors)

                UIManager:show(InfoMessage:new{
                    text = result_msg,
                    timeout = 10 -- Longer timeout to read errors
                })
                end,
                force,
                function(current, total, _filename)
                -- Progress callback
                if msg then
                    UIManager:close(msg)
                    msg = nil
                end

                if not pd then
                    pd = ProgressbarDialog:new{
                        title = self.loc:t("downloading"),
                        progress_max = total,
                    }
                    UIManager:show(pd)
                    UIManager:forceRePaint()
                else
                    pd:reportProgress(current)
                end
                end,
                override
            )
        else
            UIManager:close(msg)
        end
    end
    if force_download then
        do_download(true) -- Force enabled (always override)
    else
        do_download(false) -- Force disabled (safe mode)
    end
end

function XRayPlugin:showLocations(filter_to_page)
    -- Filter by reader progress
    local progress = self:getReaderProgress()

    if not self.locations or #self.locations == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_location_data"),
            timeout = 3,
        })
        return
    end

    local page_text = filter_to_page and self:getCurrentPageText() or nil
    local items = {}

    -- Page filter toggle
    table.insert(items, {
        text = self.loc:t(filter_to_page and "filter_current_page_on" or "filter_current_page_off"),
        callback = function()
            if self.location_menu then
                UIManager:close(self.location_menu)
                self.location_menu = nil
            end
            self:showLocations(not filter_to_page)
        end,
    })

    local total_count = 0
    for _, loc in ipairs(self.locations) do
        if self:isEntityVisible(loc, progress) then
            total_count = total_count + 1
            if not filter_to_page or self:isEntityOnPage(loc, page_text, progress) then
                local text = loc.name or "Unknown Location"
                table.insert(items, {
                    text = text,
                    callback = function()
                        self:showLocationDetails(loc)
                    end,
                })
            end
        end
    end

    -- items[1] = filter toggle; need at least one location entry
    if #items < 2 then
        UIManager:show(InfoMessage:new{
            text = filter_to_page and self.loc:t("no_entities_on_page") or self.loc:t("no_location_data"),
            timeout = 3,
        })
        return
    end

    local count_str = filter_to_page
        and " (" .. (#items - 1) .. "/" .. total_count .. ")"
        or  " (" .. total_count .. ")"
    self.location_menu = Menu:new{
        title = self.loc:t("menu_locations") .. count_str,
        item_table = items,
        -- is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }

    UIManager:show(self.location_menu)
end

-- Early events reveal an entity, not its untimed description or role.
function XRayPlugin:getVisibleDescription(entity, progress)
    if entity.descriptions and #entity.descriptions > 0 then
        local text = self.cache_manager:getDescriptionForProgress(entity.descriptions, progress)
        if text ~= "" then return text end
    elseif entity.description and self:isAnalysisVisible(progress) then
        return entity.description
    end
    if not self:isAnalysisVisible(progress) then return self.loc:t("unread_material") end
    return ""
end

function XRayPlugin:showLocationDetails(location)
    if not location then return end

    local name = location.name or "Unknown"

    local progress = self:getReaderProgress()
    local description = self:getVisibleDescription(location, progress)
    local metadata = {}

    if location.importance and self:isAnalysisVisible(progress) then
        table.insert(metadata, (self.loc:t("importance")) .. ": " .. location.importance)
    end

    if location.count then
        table.insert(metadata, self.loc:t("mention_count"):format(location.count))
    elseif location.pages and #location.pages > 0 then
        table.insert(metadata, self.loc:t("mention_count"):format(#location.pages))
    end

    self:showNativeDetails(name, description, metadata)
end

function XRayPlugin:showAuthorInfo()
    if not self.author_info or not self.author_info.description or #self.author_info.description == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_author_data"),
            timeout = 3,
        })
        return
    end

    local title = self.author_info.name or self.loc:t("menu_author_info")
    local description = self.author_info.description or ""
    local metadata = {}

    if self.author_info.birthDate and #self.author_info.birthDate > 0 then
        table.insert(metadata, self.loc:t("author_birth") .. ": " .. self.author_info.birthDate)
    end
    if self.author_info.deathDate and #self.author_info.deathDate > 0 then
        table.insert(metadata, self.loc:t("author_death") .. ": " .. self.author_info.deathDate)
    end

    self:showNativeDetails(title, description, metadata)
end

function XRayPlugin:showAbout()
    local TextViewer = require("ui/widget/textviewer")

    local about_viewer = TextViewer:new{
        title = self.loc:t("about_title"),
        text = self.loc:t("about_text"),
        justified = false,
    }

    UIManager:show(about_viewer)
end

function XRayPlugin:clearCache()
    if not self.cache_manager then
        local CacheManager = require("cachemanager")
        self.cache_manager = CacheManager:new()
    end

    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = self.loc:t("cache_clear_confirm"),
        ok_text = self.loc:t("yes_clear"),
        cancel_text = self.loc:t("cancel"),
        ok_callback = function()
            local book_path = self:getBookPath()
            if not book_path then return end

            local success = self.cache_manager:clearCache(book_path)

            if success then
                self.book_data = nil
                self.characters = {}
                self.locations = {}
                self.themes = {}
                self.summary = nil
                self.author_info = nil
                self.timeline = {}
                self.historical_figures = {}

                UIManager:show(InfoMessage:new{
                    text = self.loc:t("cache_cleared"),
                    timeout = 5,
                })
            else
                UIManager:show(InfoMessage:new{
                    text = self.loc:t("cache_not_found"),
                    timeout = 3,
                })
            end
        end,
    })
end

function XRayPlugin:toggleXRayMode()
    if not self.characters or #self.characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("xray_mode_no_data"),
            timeout = 5,
        })
        return
    end

    self.xray_mode_enabled = not self.xray_mode_enabled

    if self.xray_mode_enabled then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("xray_mode_enabled"),
            timeout = 7,
        })
    else
        UIManager:show(InfoMessage:new{
            text = self.loc:t("xray_mode_disabled"),
            timeout = 3,
        })
    end

    logger.info("XRayPlugin: X-Ray mode:", self.xray_mode_enabled and "enabled" or "disabled")
end

function XRayPlugin:findCharacterByName(word)
    if not self.characters or not word then
        return nil
    end

    local word_lower = string.lower(word)

    for _, char in ipairs(self:getVisibleCharacters()) do
        local name_lower = string.lower(char.name or "")

        if name_lower == word_lower then
            return char
        end

        if string.find(name_lower, word_lower, 1, true) or
           string.find(word_lower, name_lower, 1, true) then
            return char
        end

        local first_name = string.match(name_lower, "^(%S+)")
        if first_name and first_name == word_lower then
            return char
        end
    end

    return nil
end

function XRayPlugin:showCharacterInfo(char)
    self:showCharacterDetails(char)
end

function XRayPlugin:showCharacterDetails(character)
    if not character then return end

    local name = character.name or "Unknown"

    local progress = self:getReaderProgress()
    local description = self:getVisibleDescription(character, progress)
    local metadata = {}

    if character.role and self:isAnalysisVisible(progress) then
        table.insert(metadata, (self.loc:t("role")) .. ": " .. character.role)
    end

    if character.count then
        table.insert(metadata, self.loc:t("mention_count"):format(character.count))
    elseif character.pages and #character.pages > 0 then
        table.insert(metadata, self.loc:t("mention_count"):format(#character.pages))
    end

    local extra_buttons = {}

    local filtered_events = {}
    for _, event in ipairs(character.events or {}) do
        if self:isEntityVisible(event, progress) then
            table.insert(filtered_events, event)
        end
    end

    if #filtered_events > 0 then
        table.insert(extra_buttons, {
            text = (self.loc:t("view_events")) .. " (" .. #filtered_events .. ")",
            callback = function()
                self:showCharacterEventsList(character, filtered_events)
            end
        })
    end

    self:showNativeDetails(name, description, metadata, extra_buttons)
end

-- Both event views navigate using the same validated bounds as the visibility check.
function XRayPlugin:goToEventReference(event)
    local target, chapter_start, next_chapter = self:getPageForXref(event.xref)
    if not target then return false end
    local doc = self.ui.document
    local limit = self.settings.show_spoilers and doc:getPageCount() or doc:getCurrentPage()
    if target > limit then return false end
    self:closeAllMenus()
    self.ui.link:addCurrentLocationToStack()
    if event.anchor and event.anchor ~= "" then
        -- CRE searches from the current cursor, so seed it after saving the return location.
        doc:gotoPage(chapter_start)
        local hits = doc:findText(event.anchor, 0, 0, true, chapter_start, false, 1, 0x0000)
        local xp = hits and hits[1] and hits[1].start
        local hit_page = xp and doc:getPageFromXPointer(xp)
        if hit_page and hit_page >= chapter_start and hit_page < next_chapter and hit_page <= limit then
            self.ui:handleEvent(Event:new("GotoXPointer", xp))
            return true
        end
    end
    self.ui:handleEvent(Event:new("GotoPage", target))
    return true
end

function XRayPlugin:showCharacterEventsList(character, events)
    if not events or #events == 0 then return end

    -- self.events_menu -- We track this in self now
    local items = {}

    for _, event in ipairs(events) do
        local text = event.event or "Event"

        table.insert(items, {
            text = text,
            callback = function()
                if self:goToEventReference(event) then return true end
                if event.percent then
                    self:closeAllMenus()
                    self.ui.link:addCurrentLocationToStack()
                    self.ui:handleEvent(Event:new("GotoPercent", event.percent))
                end
            end,
        })
    end

    self.events_menu = Menu:new{
        title = (character.name or "Character") .. " - " .. (self.loc:t("events")),
        item_table = items,
        is_popout = false,
        title_bar_fm_style = true,
        width = Screen:getWidth(),
        height = Screen:getHeight(),
    }

    UIManager:show(self.events_menu)
end

function XRayPlugin:showSummary()
    if not self.summary or #self.summary == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_summary_data"),
            timeout = 3,
        })
        return
    end

    if not self:isAnalysisVisible(self:getReaderProgress()) then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("unread_material"),
            timeout = 5,
        })
        return
    end
    self:showNativeDetails(self.loc:t("summary_title"), self.summary, {})
end

function XRayPlugin:showThemes(filter_to_page)
    if not self.themes or #self.themes == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_theme_data"),
            timeout = 3,
        })
        return
    end

    -- Filter by reader progress
    local progress = self:getReaderProgress()
    local page_text = filter_to_page and self:getCurrentPageText() or nil

    local items = {}

    -- Page filter toggle
    table.insert(items, {
        text = self.loc:t(filter_to_page and "filter_current_page_on" or "filter_current_page_off"),
        callback = function()
            if self.theme_menu then
                UIManager:close(self.theme_menu)
                self.theme_menu = nil
            end
            self:showThemes(not filter_to_page)
        end,
    })

    local total_count = 0
    for _, theme in ipairs(self.themes) do
        local theme_name = type(theme) == "table" and (theme.term or theme.name) or theme
        local theme_obj = type(theme) == "table" and theme or {name = theme}

        if self:isEntityVisible(theme_obj, progress) then
            total_count = total_count + 1
            if not filter_to_page or self:isEntityOnPage(theme_obj, page_text, progress) then
                table.insert(items, {
                    text = theme_name,
                    callback = function()
                        self:showThemeDetails(theme_obj)
                    end,
                })
            end
        end
    end

    -- items[1] = filter toggle; need at least one theme entry
    if #items < 2 then
        UIManager:show(InfoMessage:new{
            text = total_count == 0 and self.loc:t("unread_material") or self.loc:t("no_entities_on_page"),
            timeout = 3,
        })
        return
    end

    local count_str = filter_to_page
        and " (" .. (#items - 1) .. "/" .. total_count .. ")"
        or  " (" .. total_count .. ")"
    self.theme_menu = Menu:new{
        title = self.loc:t("menu_themes") .. count_str,
        item_table = items,
        is_popout = false,
        title_bar_fm_style = true,
    }

    UIManager:show(self.theme_menu)
end

function XRayPlugin:showThemeDetails(theme)
    if not theme then return end

    local name = theme.term or theme.name or "Unknown"
    local description = self:getVisibleDescription(theme, self:getReaderProgress())
    local metadata = {}

    if theme.count then
        table.insert(metadata, self.loc:t("mention_count"):format(theme.count))
    elseif theme.pages and #theme.pages > 0 then
        table.insert(metadata, self.loc:t("mention_count"):format(#theme.pages))
    end

    self:showNativeDetails(name, description, metadata)
end


function XRayPlugin:showTimeline(filter_to_page)
    if not self.timeline or #self.timeline == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_timeline_data"),
            timeout = 5,
        })
        return
    end

    local page_text = filter_to_page and self:getCurrentPageText() or nil
    local items = {}

    local progress = self:getReaderProgress()
    local total_count = 0

    -- Page filter toggle
    table.insert(items, {
        text = self.loc:t(filter_to_page and "filter_current_page_on" or "filter_current_page_off"),
        callback = function()
            if self.timeline_menu then
                UIManager:close(self.timeline_menu)
                self.timeline_menu = nil
            end
            self:showTimeline(not filter_to_page)
        end,
    })

    for i, event in ipairs(self.timeline) do
        if self:isEntityVisible(event, progress) then
            total_count = total_count + 1
            -- When page filter is active, check if any involved character appears on page
            local on_page = true
            if filter_to_page and page_text then
                on_page = false
                local text_lower = page_text:lower()
                local char = event.character or ""
                if char ~= "" and text_lower:find(char:lower(), 1, true) then
                    on_page = true
                end
                if not on_page and event.characters then
                    for _, cn in ipairs(event.characters) do
                        local c = (cn or ""):lower()
                        if c ~= "" and text_lower:find(c, 1, true) then
                            on_page = true
                            break
                        end
                    end
                end
            end

            if on_page then
                local event_text = event.event or "Event"
                -- Strip legacy duplicate-name prefix: old data was built as
                -- char_name..event_text so the name appears twice in a row.
                local char = event.character or ""
                if char ~= "" and event_text:sub(1, #char) == char then
                    event_text = event_text:sub(#char + 1)
                end
                local text = char ~= "" and (char .. " · " .. event_text) or event_text
                if event.chapter then
                    text = text .. " (" .. self.loc:t("chapter") .. " " .. event.chapter .. ")"
                end

                table.insert(items, {
                text = text,
                callback = function()
                    if self:goToEventReference(event) then return true end
                    -- No xref or lookup failed — show event details
                    local title = string.format(self.loc:t("timeline_event"), i)
                    local description = event.event or ""
                    local metadata = {}

                    if event.chapter then
                        table.insert(metadata, self.loc:t("chapter") .. ": " .. event.chapter)
                    end

                    if event.importance then
                        table.insert(metadata, (self.loc:t("importance")) .. ": " .. event.importance)
                    end

                    if event.characters and #event.characters > 0 then
                        local chars_str = table.concat(event.characters, ", ")
                        table.insert(metadata, self.loc:t("characters_involved") .. ": " .. chars_str)
                    end

                    self:showNativeDetails(title, description, metadata)
                end,
            })
            end -- on_page check
        end -- isEntityVisible check
    end

    -- items[1] = filter toggle; need at least one event entry
    if #items < 2 then
        UIManager:show(InfoMessage:new{
            text = filter_to_page and self.loc:t("no_entities_on_page") or self.loc:t("no_timeline_data"),
            timeout = 3,
        })
        return
    end

    local count_str = filter_to_page
        and " (" .. (#items - 1) .. "/" .. total_count .. ")"
        or  " (" .. total_count .. ")"
    self.timeline_menu = Menu:new{
        title = self.loc:t("menu_timeline") .. count_str,
        item_table = items,
        -- is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }

    UIManager:show(self.timeline_menu)
end

function XRayPlugin:showHistoricalFigures(filter_to_page)
    if not self.historical_figures or #self.historical_figures == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_historical_data"),
            timeout = 5,
        })
        return
    end

    -- Filter by reader progress
    local progress = self:getReaderProgress()
    local page_text = filter_to_page and self:getCurrentPageText() or nil

    local items = {}
    local total_count = 0

    -- Page filter toggle
    table.insert(items, {
        text = self.loc:t(filter_to_page and "filter_current_page_on" or "filter_current_page_off"),
        callback = function()
            if self.historical_menu then
                UIManager:close(self.historical_menu)
                self.historical_menu = nil
            end
            self:showHistoricalFigures(not filter_to_page)
        end,
    })

    for _, figure in ipairs(self.historical_figures) do
        if self:isEntityVisible(figure, progress) then
            total_count = total_count + 1
            if not filter_to_page or self:isEntityOnPage(figure, page_text, progress) then
                local text = figure.name or "Unknown"
                if figure.role and self:isAnalysisVisible(progress) then
                    text = text .. " (" .. figure.role .. ")"
                end
                table.insert(items, {
                    text = text,
                    callback = function()
                        self:showHistoricalFigureDetails(figure)
                    end,
                })
            end
        end
    end

    -- items[1] = filter toggle; need at least one figure entry
    if #items < 2 then
        UIManager:show(InfoMessage:new{
            text = filter_to_page and self.loc:t("no_entities_on_page") or self.loc:t("no_historical_data"),
            timeout = 3,
        })
        return
    end

    local count_str = filter_to_page
        and " (" .. (#items - 1) .. "/" .. total_count .. ")"
        or  " (" .. total_count .. ")"
    self.historical_menu = Menu:new{
        title = self.loc:t("menu_historical_figures") .. count_str,
        item_table = items,
        -- is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }

    UIManager:show(self.historical_menu)
end

function XRayPlugin:showHistoricalFigureDetails(figure)
    local name = figure.name or "Unknown"
    if not self:isAnalysisVisible(self:getReaderProgress()) then
        self:showNativeDetails(name, self.loc:t("unread_material"), {})
        return
    end
    local description = figure.biography or ""
    local metadata = {}

    -- Life span
    if figure.birth_year or figure.death_year then
        local life = ""
        if figure.birth_year then life = life .. figure.birth_year end
        if figure.death_year then
            life = life .. " - " .. figure.death_year
        elseif figure.birth_year then
            life = life .. " - ?"
        end
        table.insert(metadata, life)
    end

    if figure.role then
        table.insert(metadata, (self.loc:t("role")) .. ": " .. figure.role)
    end

    if figure.importance_in_book then
        table.insert(metadata, (self.loc:t("hist_importance")) .. ":\n" .. figure.importance_in_book)
    end

    if figure.context_in_book then
        table.insert(metadata, (self.loc:t("hist_context")) .. ":\n" .. figure.context_in_book)
    end

    self:showNativeDetails(name, description, metadata)
end

function XRayPlugin:showChapterCharacters()
    if not self.characters or #self.characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_char_data_fetch"),
            timeout = 3,
        })
        return
    end

    if not self.chapter_analyzer then
        local ChapterAnalyzer = require("chapteranalyzer")
        self.chapter_analyzer = ChapterAnalyzer:new()
    end

    UIManager:show(InfoMessage:new{
        text = self.loc:t("analyzing_chapter"),
        timeout = 1,
    })

    local chapter_text, chapter_title = self.chapter_analyzer:getCurrentChapterText(self.ui)

    if not chapter_text or #chapter_text == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("chapter_text_error"),
            timeout = 3,
        })
        return
    end

    local found_chars = self.chapter_analyzer:findCharactersInText(chapter_text, self:getVisibleCharacters())

    if #found_chars == 0 then
        UIManager:show(InfoMessage:new{
            text = string.format(self.loc:t("no_characters_in_chapter"), chapter_title or self.loc:t("this_chapter")),
            timeout = 5,
        })
        return
    end

    local items = {}
    for _, char_info in ipairs(found_chars) do
        local char = char_info.character
        local count = char_info.count

        table.insert(items, {
            text = string.format("%s (%dx)", char.name, count),
            callback = function()
                self:showCharacterInfo(char)
            end,
        })
    end

    self.chapter_characters_menu = Menu:new{
        title = string.format("%s\n%d %s",
                             chapter_title or self.loc:t("this_chapter"),
                             #found_chars,
                             self.loc:t("chapter_chars_title")),
        item_table = items,
        -- is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }

    UIManager:show(self.chapter_characters_menu)

    logger.info("XRayPlugin: Showed chapter characters -", #found_chars, "found")
end

function XRayPlugin:showCharacterNotes()
    if not self.characters or #self.characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_char_data_fetch"),
            timeout = 3,
        })
        return
    end

    if not self.notes_manager then
        local CharacterNotes = require("characternotes")
        self.notes_manager = CharacterNotes:new()
    end

    local book_path = self:getBookPath()
    if not book_path then return end

    self.character_notes = self.notes_manager:loadNotes(book_path)

    local items = {}
    local notes_count = 0
    local visible_characters = self:getVisibleCharacters()
    if #visible_characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("unread_material"),
            timeout = 5,
        })
        return
    end

    for _, char in ipairs(visible_characters) do
        local char_name = char.name or self.loc:t("unknown_character")
        local note = self.notes_manager:getNote(self.character_notes, char.name)
        if note then
            notes_count = notes_count + 1

            local note_preview = note.text or ""
            if #note_preview > 50 then
                note_preview = string.sub(note_preview, 1, 50) .. "..."
            end

            table.insert(items, {
                text = char_name .. "\n   " .. note_preview,
                callback = function()
                    self:showCharacterWithNote(char, note)
                end,
            })
        end
    end

    if notes_count > 0 then
        table.insert(items, {
            text = "---",
            separator = true,
        })
    end

    for _, char in ipairs(visible_characters) do
        local char_name = char.name or self.loc:t("unknown_character")
        local note = self.notes_manager:getNote(self.character_notes, char.name)
        if not note then
            table.insert(items, {
                text = "➕ " .. char_name .. " (" .. self.loc:t("add_note") .. ")",
                callback = function()
                    self:addCharacterNote(char)
                end,
            })
        end
    end

    self.notes_menu = Menu:new{
        title = string.format(self.loc:t("character_notes_title"), notes_count),
        item_table = items,
        is_borderless = true,
        is_popout = false,
        title_bar_fm_style = true,
        width = Screen:getWidth(),
        height = Screen:getHeight(),
    }

    UIManager:show(self.notes_menu)
end

function XRayPlugin:showCharacterWithNote(char, note)
    local InputDialog = require("ui/widget/inputdialog")

    local input_dialog
    input_dialog = InputDialog:new{
        title = char.name,
        input = note.text,
        input_hint = self.loc:t("note_hint"),
        buttons = {
            {
                {
                    text = self.loc:t("cancel"),
                    callback = function()
                        UIManager:close(input_dialog)
                    end,
                },
                {
                    text = self.loc:t("delete"),
                    callback = function()
                        self:deleteCharacterNote(char)
                        UIManager:close(input_dialog)
                    end,
                },
                {
                    text = self.loc:t("save"),
                    is_enter_default = true,
                    callback = function()
                        local new_note = input_dialog:getInputText()
                        self:updateCharacterNote(char, new_note)
                        UIManager:close(input_dialog)
                    end,
                },
            },
        },
    }

    UIManager:show(input_dialog)
    input_dialog:onShowKeyboard()
end

function XRayPlugin:addCharacterNote(char)
    local InputDialog = require("ui/widget/inputdialog")

    local input_dialog
    input_dialog = InputDialog:new{
        title = string.format(self.loc:t("add_note_title"), char.name),
        input = "",
        input_hint = self.loc:t("note_hint"),
        buttons = {
            {
                {
                    text = self.loc:t("cancel"),
                    callback = function()
                        UIManager:close(input_dialog)
                    end,
                },
                {
                    text = self.loc:t("save"),
                    is_enter_default = true,
                    callback = function()
                        local note_text = input_dialog:getInputText()
                        if note_text and #note_text > 0 then
                            self:updateCharacterNote(char, note_text)
                        end
                        UIManager:close(input_dialog)
                    end,
                },
            },
        },
    }

    UIManager:show(input_dialog)
    input_dialog:onShowKeyboard()
end

function XRayPlugin:updateCharacterNote(char, note_text)
    if not self.notes_manager then
        return
    end

    self.notes_manager:setNote(self.character_notes, char.name, note_text)

    local book_path = self:getBookPath()
    if not book_path then return end

    self.notes_manager:saveNotes(book_path, self.character_notes)

    UIManager:show(InfoMessage:new{
        text = string.format(self.loc:t("note_saved"), char.name),
        timeout = 2,
    })
end

function XRayPlugin:deleteCharacterNote(char)
    if not self.notes_manager then
        return
    end

    self.notes_manager:deleteNote(self.character_notes, char.name)

    local book_path = self:getBookPath()
    if not book_path then return end

    self.notes_manager:saveNotes(book_path, self.character_notes)

    UIManager:show(InfoMessage:new{
        text = string.format(self.loc:t("note_deleted"), char.name),
        timeout = 2,
    })

    self:showCharacterNotes()
end

function XRayPlugin:showQuickXRayMenu()
    self:syncCacheFromPartials()
    logger.info("XRayPlugin: showQuickXRayMenu called")

    local ButtonDialog = require("ui/widget/buttondialog")

    local buttons = {}

    if self.xray_data then
        if self.settings.show_characters then
            table.insert(buttons, {
                {
                    text = self.loc:t("menu_characters"),
                    callback = function()
                        UIManager:close(self.quick_dialog)
                        self:showCharacters(true)
                    end,
                },
            })
        end

        if self.settings.show_chapter_characters then
            table.insert(buttons, {
                {
                    text = self.loc:t("menu_chapter_characters"),
                    callback = function()
                        UIManager:close(self.quick_dialog)
                        self:showChapterCharacters()
                    end,
                },
            })
        end

        if self.settings.show_timeline then
            table.insert(buttons, {
                {
                    text = self.loc:t("menu_timeline"),
                    callback = function()
                        UIManager:close(self.quick_dialog)
                        self:showTimeline(true)
                    end,
                },
            })
        end

        if self.settings.show_historical_figures then
            table.insert(buttons, {
                {
                    text = self.loc:t("menu_historical_figures"),
                    callback = function()
                        UIManager:close(self.quick_dialog)
                        self:showHistoricalFigures(true)
                    end,
                },
            })
        end

        if self.settings.show_character_notes then
            table.insert(buttons, {
                {
                    text = self.loc:t("menu_character_notes"),
                    callback = function()
                        UIManager:close(self.quick_dialog)
                        self:showCharacterNotes()
                    end,
                },
            })
        end
    end

    -- Show reader progress in title (this is what filtering uses)
    local reader_pct = self:getReaderProgress()
    self.quick_dialog = ButtonDialog:new{
        title = self.loc:t("quick_menu_title") .. " (" .. reader_pct .. "%)",
        buttons = buttons,
    }

    UIManager:show(self.quick_dialog)
end

function XRayPlugin:showCharacterSearch()
    if not self.characters or #self.characters == 0 then
        UIManager:show(InfoMessage:new{
            text = self.loc:t("no_character_data"),
            timeout = 3,
        })
        return
    end

    local InputDialog = require("ui/widget/inputdialog")
    local plugin = self

    local input_dialog
    input_dialog = InputDialog:new{
        title = self.loc:t("search_character_title"),
        input = "",
        input_hint = self.loc:t("search_hint"),
        buttons = {
            {
                {
                    text = self.loc:t("cancel"),
                    callback = function()
                        UIManager:close(input_dialog)
                    end,
                },
                {
                    text = self.loc:t("search_button"),
                    is_enter_default = true,
                    callback = function()
                        local search_text = input_dialog:getInputText()
                        UIManager:close(input_dialog)

                        if search_text and #search_text > 0 then
                            local found_char = plugin:findCharacterByName(search_text)
                            if found_char then
                                plugin:showCharacterInfo(found_char)
                            else
                                UIManager:show(InfoMessage:new{
                                    text = string.format(self.loc:t("character_not_found"), search_text),
                                    timeout = 3,
                                })
                            end
                        end
                    end,
                },
            },
        },
    }

    UIManager:show(input_dialog)
    input_dialog:onShowKeyboard()
end

function XRayPlugin:syncCacheFromPartials()
    if not self.cache_manager then
        local CacheManager = require("cachemanager")
        self.cache_manager = CacheManager:new()
    end

    local book_path = self:getBookPath()
    if not book_path then return end

    -- ========================================
    -- NEW: Try xray_data.json first (unified format)
    -- This file contains all descriptions with progress info
    -- ========================================
    local xray_data = self.cache_manager:getXRayData(book_path)
    if xray_data then
        -- Already have data loaded with same source? Skip reload
        if self.xray_data and self.xray_data._source == "xray_data.json" then
            return
        end

        logger.info("XRayPlugin: Loaded xray_data.json successfully")
        xray_data._source = "xray_data.json"

        self.xray_data = xray_data
        self.book_data = xray_data
        self.characters = xray_data.characters or {}
        self.locations = xray_data.locations or {}
        self.themes = xray_data.themes or {}
        self.summary = xray_data.summary
        self.timeline = xray_data.timeline or {}
        self.historical_figures = xray_data.historical_figures or {}
        self.author_info = xray_data.author_info
        return
    end

    -- ========================================
    -- LEGACY: Fall back to X%.json partial cache system
    -- ========================================
    local progress = self:getReaderProgress()

    -- Find nearest partial cache <= progress
    local partial = self.cache_manager:getNearestPartialCache(book_path, progress)

    if partial then
        -- OPTIMIZATION: If we are already running this version, do nothing
        if self.xray_data and self.xray_data.analysis_progress == partial.percent then
             return
        end

        local main_cache = self.cache_manager:getCachePath(book_path)
    require("libs/libkoreader-lfs").attributes(main_cache)

        logger.info("XRayPlugin: Syncing cache. Current:", progress, "%, Found partial:", partial.percent, "%")

        -- Parse content to ensure valid JSON before saving
        local json = require("json")
        local success, data = pcall(json.decode, partial.content)

        if success and data then
             -- Force analysis_progress to match the partial we found
             data.analysis_progress = partial.percent

             -- Save as main cache (Rewind/Contextualize)
             if self.cache_manager:saveCache(book_path, data) then
                 -- Reload
                 self:autoLoadCache()
             end
        end
    end
end

function XRayPlugin:onShowXRayMenu()
    self:syncCacheFromPartials()
    self:showQuickXRayMenu()
    return true
end

function XRayPlugin:onXRayUploadSync()
    self:uploadXRayData()
    return true
end

function XRayPlugin:onXRayDownloadSync(arg)
    local is_gesture = type(arg) == "table" and arg.ges
    if is_gesture then
        logger.info("XRayPlugin: Download triggered by gesture:", arg.ges)
    end
    self:downloadXRayData()
    return true
end

function XRayPlugin:showFullXRayMenu()
    self:syncCacheFromPartials()

    local sub_items = self:getXRaySubMenuItems()

    self.full_menu = Menu:new{
        title = self.loc:t("menu_xray"),
        item_table = sub_items,
        -- Remove explicit fullscreen dimensions to let it behave like a standard submenu
        -- is_borderless = true, -- Usually for full screen readers
        -- width = Screen:getWidth(),
        -- height = Screen:getHeight(),
    }
    UIManager:show(self.full_menu)
end

return XRayPlugin

