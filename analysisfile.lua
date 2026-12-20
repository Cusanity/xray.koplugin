-- A complete response may still be an HTML error page or truncated JSON.
local json = require("json")
local AnalysisFile = {}

function AnalysisFile.valid(body)
    local ok, data = pcall(json.decode, body)
    if not ok or type(data) ~= "table" then return false end
    local found = false
    for _, key in ipairs({"characters", "locations", "timeline", "themes"}) do
        if data[key] ~= nil then
            if type(data[key]) ~= "table" then return false end
            found = true
        end
    end
    return found
end

function AnalysisFile.replace(path, body)
    local temp = path .. ".part"
    local file, err = io.open(temp, "wb")
    if not file then return nil, err end
    local written, write_err = file:write(body)
    local closed, close_err = file:close()
    if written and closed then
        local ok
        ok, err = os.rename(temp, path)
        if ok then return true end
    end
    os.remove(temp)
    return nil, write_err or close_err or err
end

return AnalysisFile
