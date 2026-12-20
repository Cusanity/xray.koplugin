-- Run from a clean checkout with luajit tests/transfer.lua.
local function noop() end
for _, mod in ipairs({"ffi/util", "util", "socket", "socket.http", "socketutil",
        "ltn12", "ui/uimanager", "ui/widget/infomessage", "device"}) do
    package.loaded[mod] = {}
end
package.loaded.logger = { info = noop, warn = noop, dbg = noop }
local path = os.tmpname()
os.remove(path)
-- Simulate one existing analysis using a temporary file prefix.

local filename = "xray_data.json"
local directory = path .. ".dir/xray_analysis"
local sep = package.config:sub(1,1)
local sidecar = path .. ".dir"
assert(os.execute('mkdir "' .. sidecar .. '"') == 0)
assert(os.execute('mkdir "' .. directory:gsub("/", sep) .. '"') == 0)
local dest = directory .. "/" .. filename
package.loaded["libs/libkoreader-lfs"] = {
    mkdir = noop, attributes = function() return true end,
    dir = function() return coroutine.wrap(function() coroutine.yield(filename) end) end,
}
local good = '{"characters":[]}'
package.loaded.json = { decode = function(body)
    assert(body == good)
    return { characters = {} }
end }
local cache = {
    ensureDirectory = noop, getCachePath = noop,
    getAnalysisCacheDir = function() return directory end,
}
local function put(file, body)
    local f = assert(io.open(file, "wb"))
    assert(f:write(body))
    assert(f:close())
end
local function check(expected)
    local f = assert(io.open(dest, "rb"))
    local content = f:read("*a")
    f:close()
    assert(content == expected, "existing analysis lost")
end
local sync = require("sync"):new{ loc = { t = function(_, key) return key end } }
local api = require("webdavapi")
api.getJoinedPath = function() return "/book" end
sync.listFolderAll = function() return {{display_name = filename, url = filename}} end
local function download(code, body, successes, failures)
    api.downloadFile = function(_, _, _, _, target)
        put(target, body)
        return code
    end
    local called
    sync:download(cache, {type="webdav", url="/"}, "book.epub", function(s, f)
        called = true
        assert(s == successes and f == failures)
    end, true)
    assert(called)
end
put(dest, "original")
download(503, "partial", 0, 1)
check("original")
download(200, "partial", 0, 1)
check("original")
if sep == "\\" then
    -- Windows CRT rename cannot replace files. Exercise that failure too.
    download(200, good, 0, 1)
    check("original")
    os.remove(dest)
end
download(200, good, 1, 0)
check(good)
sync.listFolderAll = noop
download(0, "", 0, 1)
check(good)
package.loaded.docsettings = { getSidecarDir = function() return sidecar end }
local receiver = require("xray_receiver"):new{
    _plugin = { getBookPath = function() return "book.epub" end },
}
assert(not receiver:_writeResult("partial"))
check(good)
os.remove(dest)
assert(receiver:_writeResult(good))
check(good)
os.remove(dest)
assert(os.execute('rmdir "' .. directory:gsub("/", sep) .. '"') == 0)
assert(os.execute('rmdir "' .. sidecar .. '"') == 0)
print("Transfer checks passed")
