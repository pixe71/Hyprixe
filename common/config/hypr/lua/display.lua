-- Keep the host's Lua monitor options when an IPC rule needs a new, exact
-- connector selector. Hyprland merges only rules with the same selector.
local monitor = hl.monitor
local rules, order = {}, {}

function hl.monitor(rule)
  monitor(rule)
  local output = tostring(rule.output or "")
  local merged = rules[output] or {}
  for field, value in pairs(rule) do merged[field] = value end
  for i, name in ipairs(order) do
    if name == output then table.remove(order, i); break end
  end
  rules[output] = merged
  order[#order + 1] = output
end

local function host_rule(output, description)
  for i = #order, 1, -1 do
    local selector = order[i]
    if selector == output then return rules[selector] end
    if selector:sub(1, 5) == "desc:" then
      local prefix = selector:sub(6):match("^%s*(.-)%s*$")
      if description:sub(1, #prefix) == prefix then return rules[selector] end
    end
  end
  return rules[""] or {}
end

function hyprixe_display_apply(changes)
  for _, change in ipairs(changes) do
    local rule = {}
    for field, value in pairs(host_rule(change.output, change.description)) do
      rule[field] = value
    end
    for field, value in pairs(change) do
      if field ~= "description" then rule[field] = value end
    end
    monitor(rule)
  end
end
