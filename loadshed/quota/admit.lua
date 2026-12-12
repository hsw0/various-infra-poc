-- Valkey fixes the clock during script execution. All replicas use its
-- second boundary, even when their local clocks disagree.
local expires = tonumber(redis.call("TIME")[1]) + 1
local counts = {}
for i, key in ipairs(KEYS) do
  local count = tonumber(redis.call("GET", key) or "0")
  local limit = tonumber(ARGV[i])
  if limit > 0 and count >= limit then return 0 end
  counts[i] = count + 1
end

-- A zero limit contributes to a shared counter without enforcing it.
for i, key in ipairs(KEYS) do
  redis.call("SET", key, counts[i], "EXAT", expires)
end
return 1
