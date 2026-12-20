-- The stock Envoy image has no external Lua modules. Problem details contain
-- strings, an integer status, nested objects and a non-empty list of flags.
local function encode(value)
  if type(value) == "number" then return tostring(value) end
  if type(value) == "string" then
    return '"' .. value:gsub('[%z\1-\31"\\]', function(c)
      return string.format("\\u%04x", string.byte(c))
    end) .. '"'
  end
  local parts = {}
  if value[1] then
    for i, v in ipairs(value) do parts[i] = encode(v) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  for k, v in pairs(value) do parts[#parts + 1] = encode(k) .. ":" .. encode(v) end
  return "{" .. table.concat(parts, ",") .. "}"
end

local errors = {
  [400] = {"Bad Request", "Check your request and try again."},
  [401] = {"Unauthorized", "Sign in or check your credentials, then try again."},
  [403] = {"Forbidden", "You do not have permission to access this resource."},
  [404] = {"Not Found", "Check the address and try again."},
  [408] = {"Request Timeout", "The request took too long. Please try again."},
  [413] = {"Content Too Large", "Reduce the size of your request and try again."},
  [429] = {"Too Many Requests", "Please wait before trying again."},
  [500] = {"Internal Server Error", "We could not complete your request. Please try again later."},
  [502] = {"Bad Gateway", "The service returned an invalid response. Please try again later."},
  [503] = {"Service Unavailable", "The service is temporarily unavailable. Please try again later."},
  [504] = {"Gateway Timeout", "The service took too long to respond. Please try again later."},
  [507] = {"Insufficient Storage", "The gateway could not buffer the request."},
}

local page = [[<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%d · %s</title>
<style>
  body {font: 1rem/1.6 system-ui; max-width: 36rem; margin: 0 auto; padding: 1.5rem; color: #16253a}
  small {color: #375c91; font-weight: 600; letter-spacing: .08em}
  h1 {line-height: 1.2; margin: .4em 0}
  h2 {font-size: 1.25rem; border-top: 1px solid #dae2ed; padding-top: 1rem; margin: 1.5rem 0 .75rem}
  dl {margin: 0}
  dt {font-weight: 600}
  dd {margin: 0 0 .6rem; overflow-wrap: anywhere}
</style>
<main><small>HTTP %d</small><h1>%s</h1><p>%s</p>%s%s</main>
</html>]]

local function wants_html(accept)
  local first = (accept or ""):lower():match("^%s*([^,]*)")
  if first:match("^text/html%s*$") then return true end
  local q = tonumber(first:match("^text/html%s*;%s*q=([%d.]+)%s*$"))
  return q ~= nil and q > 0 and q <= 1
end

local function request_id(request, header)
  -- Only echo bounded identifiers, including those supplied by clients.
  local id = request and request:get(header)
  if id and #id <= 128 and id:match("^[%w_.%-]+$") then return id end
end

local function diagnostics(info, details, flags, cluster)
  local fields = {}
  local function add(key, value)
    if value and value ~= "" and value ~= "-" then fields[key] = value end
  end
  add("response_code_details", details)
  -- Envoy joins short flags with commas and uses "-" when none are set.
  local codes = {}
  for flag in (flags or ""):gmatch("[^,%s]+") do
    if flag ~= "-" then codes[#codes + 1] = flag end
  end
  if #codes > 0 then fields.response_flags = codes end
  add("route", info:routeName())
  add("upstream_cluster", cluster)
  add("protocol", info:protocol())
  if next(fields) then return fields end
end

local function html_escape(value)
  return (value:gsub("&", "&amp;"):gsub("<", "&lt;"):gsub(">", "&gt;"))
end

local function row(label, value)
  if not value or value == "" then return "" end
  return string.format("<dt>%s</dt><dd><code>%s</code></dd>", label, html_escape(value))
end

local function traceparent(value)
  if not value or #value ~= 55 then return end
  local version, trace, parent = value:match("^([0-9a-f][0-9a-f])%-([0-9a-f]+)%-([0-9a-f]+)%-[0-9a-f][0-9a-f]$")
  if version and version ~= "ff" and #trace == 32 and #parent == 16
      and not trace:match("^0+$") and not parent:match("^0+$") then return value end
end

-- Error pages are often shared. Do not copy credentials from common signed URLs.
local sensitive = {
  code = true, state = true, token = true, access_token = true, id_token = true,
  refresh_token = true, client_secret = true, password = true, api_key = true,
  key = true, sig = true, signature = true, ["x-amz-signature"] = true, ["x-goog-signature"] = true,
}

local function display_path(path)
  local base, query = path:match("^([^?]*)%?(.*)$")
  if not query then return path end
  for pair in query:gmatch("[^&;]+") do
    local name = pair:match("^[^=]*"):gsub("%%(%x%x)", function(hex)
      return string.char(tonumber(hex, 16))
    end)
    if sensitive[name:lower()] then return base end
  end
  return path
end

local function html_request(request, info, id)
  if not request then return "" end
  local remote = info:downstreamRemoteAddress()
  local ip = remote:match("^%[([^%]]+)%]:%d+$") or remote:match("^([%d.]+):%d+$")
  local scheme = request:get(":scheme")
  local host = request:get("proxy-envoy-original-host") or request:get(":authority")
  local path = request:get("proxy-envoy-original-path") or request:get(":path")
  local url = scheme and host and path and scheme .. "://" .. host .. display_path(path)
  return "<h2>Request details</h2><dl>"
    .. row("Request ID", id)
    .. row("Traceparent", traceparent(request:get("traceparent")))
    .. row("Client IP", ip)
    .. row("Method", request:get(":method"))
    .. row("URL", url)
    .. "</dl>"
end

local function html_diagnostics(fields)
  if not fields then return "" end
  return "<h2>Envoy diagnostics</h2><dl>"
    .. row("Response code details", fields.response_code_details)
    .. row("Response flags", fields.response_flags and table.concat(fields.response_flags, ", "))
    .. row("Route", fields.route)
    .. row("Upstream cluster", fields.upstream_cluster)
    .. row("Protocol", fields.protocol)
    .. "</dl>"
end

function envoy_on_response(h)
  local headers = h:headers()
  local status = tonumber(headers:get(":status"))
  local details = headers:get("x-poc-error-details")
  local flags = headers:get("x-poc-error-flags")
  local cluster = headers:get("x-poc-error-cluster")
  headers:remove("x-poc-error-details")
  headers:remove("x-poc-error-flags")
  headers:remove("x-poc-error-cluster")
  -- The wildcard HTTPRoute already provides its own plain-text 404.
  if status == 404 and h:route():metadata("envoy-gateway"):get("resources") then return end
  local message = errors[status]
  if not message then return end

  local request = h:requestHeaders()
  local html = wants_html(request and request:get("accept"))
  local metadata = h:streamInfo():dynamicMetadata():get("gateway-errors")
  local internal = metadata and metadata.internal == "true"
  -- Only replace the payload. Keep authentication challenges, cookies and Retry-After.
  if request and request:get(":method") == "HEAD" then
    h:headers():remove("content-length")
  else
    local id = request_id(request, "x-request-id")
    local envoy
    if internal then envoy = diagnostics(h:streamInfo(), details, flags, cluster) end
    local body
    if html then
      local title = html_escape(message[1])
      body = page:format(status, title, status, title, html_escape(message[2]),
                         html_request(request, h:streamInfo(), id), html_diagnostics(envoy))
    else
      body = encode({
        type = "about:blank", title = message[1], status = status,
        request_id = id, client_request_id = request_id(request, "x-client-request-id"),
        envoy = envoy,
      })
    end
    -- setBytes updates Content-Length with the new byte count.
    h:body(true):setBytes(body)
  end
  headers = h:headers()
  headers:replace("content-type", html and "text/html; charset=utf-8" or "application/problem+json")
  if html then headers:replace("content-language", "en") end
  headers:add("vary", "Accept, Accept-Language")
  headers:replace("x-robots-tag", "noindex, nofollow")
  headers:replace("x-content-type-options", "nosniff")
  headers:replace("cache-control", (html or internal or status == 429) and "no-store" or "private, max-age=1")
end
