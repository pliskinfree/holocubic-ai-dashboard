local previous = rawget(_G, "AI_DASHBOARD_APP")
if previous and previous.stop then
  pcall(function()
    previous.stop("reload")
  end)
end

local APP = {
  VERSION = "2026-07-13-ai-dashboard-v3.9.0",
  APP_DIR = "/sd/apps/ai_dashboard",
  CONFIG_PATH = "/sd/apps/ai_dashboard/config.json",
  DEFAULT_SERVICE_URL = "http://your-mac.local:8788",
  SCREEN_W = 320,
  SCREEN_H = 240,
  PAGE_COUNT = 4,
}
_G.AI_DASHBOARD_APP = APP

local MAIN_PART = rawget(_G, "LV_PART_MAIN") or 0
local DEFAULT_STATE = rawget(_G, "LV_STATE_DEFAULT") or 0
local MAIN_STYLE = MAIN_PART | DEFAULT_STATE
local PART_INDICATOR = rawget(_G, "LV_PART_INDICATOR") or MAIN_PART
local FLAG_SCROLLABLE = rawget(_G, "LV_OBJ_FLAG_SCROLLABLE")
local FLAG_HIDDEN = rawget(_G, "LV_OBJ_FLAG_HIDDEN")
local LABEL_LONG_CLIP = rawget(_G, "LV_LABEL_LONG_CLIP")
local TEXT_ALIGN_CENTER = rawget(_G, "LV_TEXT_ALIGN_CENTER") or 1
local TEXT_ALIGN_RIGHT = rawget(_G, "LV_TEXT_ALIGN_RIGHT") or 2
local ANIM_OFF = rawget(_G, "LV_ANIM_OFF") or 0

local FONT = {
  tiny = rawget(_G, "LV_FONT_MONTSERRAT_10") or 10,
  small = rawget(_G, "LV_FONT_MONTSERRAT_12") or 12,
  body = rawget(_G, "LV_FONT_MONTSERRAT_14") or rawget(_G, "LV_FONT_MONTSERRAT_12") or 14,
  title = rawget(_G, "LV_FONT_MONTSERRAT_16") or 16,
  large = rawget(_G, "LV_FONT_MONTSERRAT_22") or rawget(_G, "LV_FONT_MONTSERRAT_20") or 22,
  hero = rawget(_G, "LV_FONT_MONTSERRAT_30") or rawget(_G, "LV_FONT_MONTSERRAT_22") or 30,
}

local C = {
  bg = 0x0D0F12,
  header = 0x16191E,
  card = 0x101E31,
  card_alt = 0x14253A,
  line = 0x213752,
  text = 0xF3F7FC,
  muted = 0x8FA2BA,
  dim = 0x61758F,
  blue = 0x63A8FF,
  cyan = 0x54D7E5,
  violet = 0xB18CFF,
  claude = 0xD46C4D,
  claude_secondary = 0xE4B9A5,
  claude_card = 0x211815,
  claude_line = 0x673727,
  claude_track = 0x4A2C24,
  codex = 0x0AA37F,
  codex_secondary = 0xA9DED2,
  codex_card = 0x0A211C,
  codex_line = 0x17604D,
  codex_track = 0x16483C,
  green = 0x4DD697,
  yellow = 0xF0B85A,
  red = 0xFF6B78,
  track = 0x26384D,
}

local math_floor = math.floor
local math_max = math.max
local math_min = math.min
local string_format = string.format
local tostring_fn = tostring
local tonumber_fn = tonumber
local pcall_fn = pcall

APP.running = true
APP.timers = {}
APP.ui = {
  pages = {},
  providers = {},
}
APP.config = {
  service_url = APP.DEFAULT_SERVICE_URL,
  access_token = "",
  poll_seconds = 5,
  activity_poll_ms = 1000,
}
APP.state = {
  page = 1,
  online = false,
  request_inflight = false,
  failures = 0,
  last_error = "waiting",
  last_http_code = nil,
  last_success_ms = nil,
  snapshot = nil,
  schema_version = nil,
  activity_inflight = false,
  activity_available = false,
  activity_last_success_ms = nil,
  activity = {
    state = "idle",
    source = "codex",
    event = "idle",
  },
  activity_frame = 0,
}

local function call(fn, ...)
  if not fn then
    return false
  end
  return pcall_fn(fn, ...)
end

local function now_ms()
  if millis then
    local ok, value = pcall_fn(millis)
    if ok and type(value) == "number" then
      return value
    end
  end
  return 0
end

local function clamp(value, low, high)
  local n = tonumber_fn(value)
  if not n then
    return low
  end
  return math_max(low, math_min(high, n))
end

local function text_or(value, fallback)
  local value_type = type(value)
  if value == nil
    or (value_type ~= "string" and value_type ~= "number" and value_type ~= "boolean") then
    return fallback or ""
  end
  local text = tostring_fn(value)
  if text == "" then
    return fallback or ""
  end
  return text
end

local function set_text(id, value)
  if id and lv_label_set_text then
    call(lv_label_set_text, id, text_or(value, ""))
  end
end

local function disable_scroll(id)
  if id and FLAG_SCROLLABLE and lv_obj_clear_flag then
    call(lv_obj_clear_flag, id, FLAG_SCROLLABLE)
  end
end

local function reset_obj(id)
  if id and lv_obj_remove_style_all then
    call(lv_obj_remove_style_all, id)
  end
  disable_scroll(id)
end

local function style_panel(id, color, radius, border)
  if not id then return end
  call(lv_obj_set_style_bg_color, id, color or C.card, MAIN_STYLE)
  call(lv_obj_set_style_bg_opa, id, 255, MAIN_STYLE)
  call(lv_obj_set_style_border_width, id, border and 1 or 0, MAIN_STYLE)
  if border then
    call(lv_obj_set_style_border_color, id, border, MAIN_STYLE)
    call(lv_obj_set_style_border_opa, id, 255, MAIN_STYLE)
  end
  call(lv_obj_set_style_radius, id, radius or 10, MAIN_STYLE)
  call(lv_obj_set_style_pad_all, id, 0, MAIN_STYLE)
end

local function style_text(id, font, color, align)
  if not id then return end
  call(lv_obj_set_style_text_font, id, font or FONT.body, MAIN_STYLE)
  call(lv_obj_set_style_text_color, id, color or C.text, MAIN_STYLE)
  call(lv_obj_set_style_text_opa, id, 255, MAIN_STYLE)
  if align and lv_obj_set_style_text_align then
    call(lv_obj_set_style_text_align, id, align, MAIN_STYLE)
  end
end

local function create_label(parent, text, font, color, x, y, width, align)
  local id = lv_label_create(parent)
  reset_obj(id)
  set_text(id, text)
  if width then
    call(lv_obj_set_width, id, width)
  end
  if LABEL_LONG_CLIP and lv_label_set_long_mode then
    call(lv_label_set_long_mode, id, LABEL_LONG_CLIP)
  end
  style_text(id, font, color, align)
  call(lv_obj_set_pos, id, x or 0, y or 0)
  return id
end

local function create_panel(parent, x, y, width, height, color, radius, border)
  local id = lv_obj_create(parent)
  reset_obj(id)
  call(lv_obj_set_pos, id, x, y)
  call(lv_obj_set_size, id, width, height)
  style_panel(id, color, radius, border)
  return id
end

local function set_visible(id, visible)
  if not id then return end
  if FLAG_HIDDEN and lv_obj_add_flag and lv_obj_clear_flag then
    if visible then
      call(lv_obj_clear_flag, id, FLAG_HIDDEN)
    else
      call(lv_obj_add_flag, id, FLAG_HIDDEN)
    end
  else
    call(lv_obj_set_style_opa, id, visible and 255 or 0, MAIN_STYLE)
  end
end

local function file_exists(path)
  if not file or not file.exists then return false end
  local ok, exists = pcall_fn(file.exists, path)
  return ok and exists and true or false
end

local function pet_sd_path(name, state)
  return APP.APP_DIR .. "/pets/" .. name .. "/" .. state .. ".gif"
end

local function pet_lvgl_path(name, state)
  return "/apps/ai_dashboard/pets/" .. name .. "/" .. state .. ".gif"
end

local function quota_color(value, status, accent)
  if status == "error" or status == "waiting" then
    return C.dim
  end
  if status == "stale" then
    return C.yellow
  end
  local pct = tonumber_fn(value)
  if not pct then
    return C.dim
  end
  if pct < 20 then return C.red end
  if pct < 50 then return C.yellow end
  return accent or C.green
end

local function create_progress(parent, x, y, width, height, accent, track_color)
  local progress = { width = width, height = height, native = false }
  local track = track_color or C.track
  if lv_bar_create and lv_bar_set_range and lv_bar_set_value then
    local id = lv_bar_create(parent)
    reset_obj(id)
    call(lv_obj_set_pos, id, x, y)
    call(lv_obj_set_size, id, width, height)
    call(lv_bar_set_range, id, 0, 100)
    call(lv_obj_set_style_bg_color, id, track, MAIN_STYLE)
    call(lv_obj_set_style_bg_opa, id, 255, MAIN_STYLE)
    call(lv_obj_set_style_border_width, id, 0, MAIN_STYLE)
    call(lv_obj_set_style_radius, id, height, MAIN_STYLE)
    call(lv_obj_set_style_bg_color, id, accent or C.green, PART_INDICATOR)
    call(lv_obj_set_style_bg_opa, id, 255, PART_INDICATOR)
    call(lv_obj_set_style_border_width, id, 0, PART_INDICATOR)
    call(lv_obj_set_style_radius, id, height, PART_INDICATOR)
    call(lv_bar_set_value, id, 0, ANIM_OFF)
    progress.obj = id
    progress.native = true
    return progress
  end

  progress.obj = create_panel(parent, x, y, width, height, track, height, nil)
  progress.fill = create_panel(progress.obj, 0, 0, 1, height, accent or C.green, height, nil)
  return progress
end

local function set_progress(progress, value, color)
  if not progress then return end
  local pct = math_floor(clamp(value, 0, 100) + 0.5)
  if progress.native then
    call(lv_obj_set_style_bg_color, progress.obj, color or C.green, PART_INDICATOR)
    call(lv_bar_set_value, progress.obj, pct, ANIM_OFF)
  elseif progress.fill then
    call(lv_obj_set_style_bg_color, progress.fill, color or C.green, MAIN_STYLE)
    call(lv_obj_set_width, progress.fill, math_max(1, math_floor(progress.width * pct / 100)))
  end
end

local function decode_json(raw)
  if type(raw) ~= "string" or raw == "" or not sjson or not sjson.decode then
    return nil
  end
  local ok, result = pcall_fn(sjson.decode, raw)
  if ok and type(result) == "table" then
    return result
  end
  return nil
end

local function load_config()
  if not file or not file.getcontents then
    return
  end
  local ok, raw = pcall_fn(file.getcontents, APP.CONFIG_PATH)
  if not ok or type(raw) ~= "string" then
    return
  end
  local cfg = decode_json(raw)
  if not cfg then
    return
  end

  local service_url = cfg.service_url or cfg.bridge_url
  if type(service_url) == "string" and service_url:match("^https?://") then
    APP.config.service_url = service_url:gsub("/+$", "")
  end
  if type(cfg.access_token) == "string" then
    APP.config.access_token = cfg.access_token
  end
  APP.config.poll_seconds = math_floor(clamp(cfg.poll_seconds or 5, 2, 60))
  APP.config.activity_poll_ms = math_floor(clamp(cfg.activity_poll_ms or 1000, 500, 5000))
end

local function api_url(path)
  return (APP.config.service_url or APP.DEFAULT_SERVICE_URL):gsub("/+$", "") .. path
end

local function host_text()
  local value = text_or(APP.config.service_url, APP.DEFAULT_SERVICE_URL)
  value = value:gsub("^https?://", "")
  return value
end

local function time_text(value, with_seconds)
  local text = text_or(value, "")
  local pattern = with_seconds and "T(%d%d:%d%d:%d%d)" or "T(%d%d:%d%d)"
  return text:match(pattern) or "--"
end

local function iso_time_parts(value)
  local text = text_or(value, "")
  local year, month, day, hour, minute, second = text:match(
    "^(%d%d%d%d)%-(%d%d)%-(%d%d)T(%d%d):(%d%d):?(%d*)"
  )
  if not year then return nil end
  local offset_sign, offset_hour, offset_minute = text:match("([+-])(%d%d):(%d%d)$")
  local offset_seconds = 0
  if offset_sign then
    offset_seconds = ((tonumber_fn(offset_hour) or 0) * 60 + (tonumber_fn(offset_minute) or 0)) * 60
    if offset_sign == "-" then offset_seconds = -offset_seconds end
  end
  return {
    year = tonumber_fn(year),
    month = tonumber_fn(month),
    day = tonumber_fn(day),
    hour = tonumber_fn(hour),
    min = tonumber_fn(minute),
    sec = tonumber_fn(second) or 0,
    offset_seconds = offset_seconds,
  }
end

local function normalize_time_parts(t)
  if type(t) ~= "table" then return nil end
  local year = tonumber_fn(t.year)
  local month = tonumber_fn(t.month or t.mon)
  local day = tonumber_fn(t.day)
  local hour = tonumber_fn(t.hour) or 0
  local minute = tonumber_fn(t.min) or 0
  local second = tonumber_fn(t.sec) or 0
  if not year or year < 2024 or not month or month < 1 or month > 12
    or not day or day < 1 or day > 31 then
    return nil
  end
  return {
    year = year,
    month = month,
    day = day,
    hour = hour,
    min = minute,
    sec = second,
  }
end

local function current_time_parts(offset_seconds)
  local time_mod = rawget(_G, "time")
  if time_mod and time_mod.getlocal then
    local ok, t = pcall_fn(time_mod.getlocal)
    if ok then
      local normalized = normalize_time_parts(t)
      if normalized then return normalized end
    end
  end

  if os and os.date then
    local ok, t = pcall_fn(os.date, "*t")
    if ok then
      local normalized = normalize_time_parts(t)
      if normalized then return normalized end
    end
  end

  local rtc = rawget(_G, "rtctime")
  if rtc and rtc.get and rtc.epoch2cal then
    local ok_get, epoch = pcall_fn(rtc.get)
    if ok_get and type(epoch) == "number" and epoch > 0 then
      local ok_cal, year, month, day, hour, minute, second = pcall_fn(
        rtc.epoch2cal,
        epoch + (tonumber_fn(offset_seconds) or 0)
      )
      if ok_cal then
        return normalize_time_parts({
          year = year,
          month = month,
          day = day,
          hour = hour,
          min = minute,
          sec = second,
        })
      end
    end
  end
  return nil
end

local MONTH_DAYS_BEFORE = { 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334 }

local function is_leap_year(year)
  return year % 4 == 0 and (year % 100 ~= 0 or year % 400 == 0)
end

local function civil_seconds(parts)
  if not parts then return nil end
  local previous_year = parts.year - 1
  local days = previous_year * 365
    + math_floor(previous_year / 4)
    - math_floor(previous_year / 100)
    + math_floor(previous_year / 400)
    + (MONTH_DAYS_BEFORE[parts.month] or 0)
    + parts.day - 1
  if parts.month > 2 and is_leap_year(parts.year) then
    days = days + 1
  end
  return days * 86400 + parts.hour * 3600 + parts.min * 60 + parts.sec
end

local function reset_countdown_text(value)
  local parts = iso_time_parts(value)
  if not parts then return "--" end
  local now_parts = current_time_parts(parts.offset_seconds)
  local now = civil_seconds(now_parts)
  local target = civil_seconds(parts)
  if not now or not target then
    return string_format("@%02d:%02d", parts.hour, parts.min)
  end
  local remaining_seconds = target - now
  if remaining_seconds <= 0 then return "due" end
  local minutes = math_floor((remaining_seconds + 59) / 60)
  local hours = math_floor(minutes / 60)
  local remain = minutes % 60
  if hours > 99 then return ">99h" end
  return string_format("%dh %02dm", hours, remain)
end

local function reset_date_text(value)
  local parts = iso_time_parts(value)
  if not parts then return "--" end
  return string_format("%02d-%02d %02d:%02d", parts.month, parts.day, parts.hour, parts.min)
end

local function percent_text(value)
  local n = tonumber_fn(value)
  if not n then
    return "--"
  end
  return string_format("%d%%", math_floor(clamp(n, 0, 100) + 0.5))
end

local function money_text(currency, value)
  local n = tonumber_fn(value)
  if not n then
    return "--"
  end
  return text_or(currency, "") .. " " .. string_format("%.2f", n)
end

local function provider_status_text(provider)
  if type(provider) ~= "table" then
    return "WAIT"
  end
  local status = text_or(provider.status, "waiting")
  if status == "ok" then
    local plan = type(provider.plan_type) == "string" and provider.plan_type or "LIVE"
    if plan == "" then plan = "LIVE" end
    return plan:upper()
  end
  if status == "stale" then return "STALE" end
  if status == "error" then return "OFF" end
  return "WAIT"
end

local function provider_status_color(provider, accent)
  local status = type(provider) == "table" and provider.status or "waiting"
  if status == "ok" then return accent or C.green end
  if status == "stale" then return C.yellow end
  if status == "error" then return C.red end
  return C.dim
end

local function build_header(root)
  local header = create_panel(root, 0, 0, 320, 34, C.header, 0, nil)
  APP.ui.header = header
  APP.ui.title = create_label(header, "AI Dashboard", FONT.title, C.text, 10, 8, 176)
  APP.ui.connection = create_label(header, "WAIT", FONT.small, C.yellow, 205, 10, 68, TEXT_ALIGN_RIGHT)
  APP.ui.page_badge = create_label(header, "1/4", FONT.small, C.muted, 279, 10, 31, TEXT_ALIGN_RIGHT)
end

local function create_provider_card(
  parent,
  name,
  label,
  accent,
  secondary,
  track_color,
  card_color,
  border_color,
  y
)
  local card = create_panel(parent, 8, y, 304, 80, card_color or C.card, 12, border_color or C.line)
  local ui = {
    card = card,
    name = name,
    accent = accent,
    secondary = secondary,
  }
  ui.brand_bar = create_panel(card, 0, 0, 4, 80, accent, 2, nil)
  ui.label = create_label(card, label, FONT.title, accent, 14, 4, 120)
  ui.status = create_label(card, "WAIT", FONT.small, C.dim, 211, 6, 80, TEXT_ALIGN_RIGHT)
  ui.five_label = create_label(card, "5H", FONT.body, secondary, 10, 27, 28)
  ui.week_label = create_label(card, "7D", FONT.body, secondary, 10, 52, 28)
  ui.five_bar = create_progress(card, 42, 33, 114, 8, accent, track_color)
  ui.week_bar = create_progress(card, 42, 58, 114, 8, accent, track_color)
  ui.five_value = create_label(card, "--", FONT.title, C.dim, 162, 26, 43, TEXT_ALIGN_RIGHT)
  ui.week_value = create_label(card, "--", FONT.title, C.dim, 162, 51, 43, TEXT_ALIGN_RIGHT)
  ui.five_reset = create_label(card, "--", FONT.small, secondary, 211, 29, 81, TEXT_ALIGN_RIGHT)
  ui.week_reset = create_label(card, "--", FONT.small, secondary, 211, 54, 81, TEXT_ALIGN_RIGHT)
  APP.ui.providers[name] = ui
end

local function create_activity_robot(parent, name, label, x, theme, robot_style)
  local ui = {
    name = name,
    accent = theme.accent,
    secondary = theme.secondary,
    border = theme.border,
    robot_style = robot_style,
    body_x = 48,
    body_y = 50,
    arm_left_x = 38,
    arm_right_x = 100,
    arm_y = 67,
  }
  ui.card = create_panel(parent, x, 4, 148, 150, theme.card, 12, theme.border)
  ui.brand = create_label(ui.card, label, FONT.small, theme.accent, 10, 7, 82)
  ui.state = create_label(ui.card, "IDLE", FONT.tiny, theme.secondary, 67, 8, 70, TEXT_ALIGN_RIGHT)
  ui.detail = create_label(ui.card, "READY", FONT.tiny, theme.secondary, 8, 119, 132, TEXT_ALIGN_CENTER)

  if lv_gif_create and lv_gif_set_src and file_exists(pet_sd_path(name, "idle")) then
    ui.pet_gif = lv_gif_create(ui.card)
    if ui.pet_gif and ui.pet_gif ~= 0 then
      ui.uses_pet_gif = true
      ui.pet_state = "idle"
      disable_scroll(ui.pet_gif)
      local pet_x = name == "claude" and 24 or 28
      local pet_y = name == "claude" and 23 or 21
      call(lv_obj_set_pos, ui.pet_gif, pet_x, pet_y)
      if lv_img_set_size_mode and rawget(_G, "LV_IMG_SIZE_MODE_REAL") then
        call(lv_img_set_size_mode, ui.pet_gif, rawget(_G, "LV_IMG_SIZE_MODE_REAL"))
      end
      call(lv_gif_set_src, ui.pet_gif, pet_lvgl_path(name, "idle"))
      call(rawget(_G, "lv_obj_move_foreground"), ui.brand)
      call(rawget(_G, "lv_obj_move_foreground"), ui.state)
      call(rawget(_G, "lv_obj_move_foreground"), ui.detail)
      return ui
    end
  end

  ui.bubble = create_label(ui.card, "", FONT.title, theme.accent, 43, 25, 62, TEXT_ALIGN_CENTER)
  ui.shadow = create_panel(ui.card, 35, 105, 78, 5, 0x080B0D, 5, nil)

  local body_color = robot_style == "claude" and 0xF0D2C4 or 0xD8E8E4
  local face_color = robot_style == "claude" and 0x3A211B or 0x08231C
  local body_radius = robot_style == "claude" and 14 or 4
  ui.body = create_panel(ui.card, ui.body_x, ui.body_y, 52, 46, body_color, body_radius, theme.accent)
  ui.face = create_panel(ui.body, 7, 8, 38, 21, face_color, robot_style == "claude" and 9 or 2, nil)
  ui.eye_left = create_panel(ui.face, 7, 7, 5, 5, theme.accent, 1, nil)
  ui.eye_right = create_panel(ui.face, 26, 7, 5, 5, theme.accent, 1, nil)
  ui.chest = create_panel(ui.body, 20, 35, 12, 4, theme.accent, 2, nil)
  ui.arm_left = create_panel(ui.card, ui.arm_left_x, ui.arm_y, 10, 21, body_color, 4, theme.accent)
  ui.arm_right = create_panel(ui.card, ui.arm_right_x, ui.arm_y, 10, 21, body_color, 4, theme.accent)
  ui.leg_left = create_panel(ui.card, 57, 94, 10, 11, body_color, 3, theme.accent)
  ui.leg_right = create_panel(ui.card, 81, 94, 10, 11, body_color, 3, theme.accent)
  ui.spark_left = create_label(ui.card, "+", FONT.small, theme.accent, 15, 54, 18, TEXT_ALIGN_CENTER)
  ui.spark_right = create_label(ui.card, "+", FONT.small, theme.accent, 115, 49, 18, TEXT_ALIGN_CENTER)

  if robot_style == "claude" then
    ui.ear_left = create_panel(ui.card, 43, 46, 10, 13, body_color, 6, theme.accent)
    ui.ear_right = create_panel(ui.card, 95, 46, 10, 13, body_color, 6, theme.accent)
  end

  ui.work_pad = create_panel(ui.card, 33, 103, 82, 8, theme.border, robot_style == "claude" and 8 or 2, theme.accent)
  ui.work_key_1 = create_panel(ui.work_pad, 8, 2, 17, 2, theme.accent, 1, nil)
  ui.work_key_2 = create_panel(ui.work_pad, 31, 2, 20, 2, theme.accent, 1, nil)
  ui.work_key_3 = create_panel(ui.work_pad, 57, 2, 17, 2, theme.accent, 1, nil)
  return ui
end

local function build_activity_page(root)
  local page = create_panel(root, 0, 34, 320, 206, C.bg, 0, nil)
  APP.ui.pages[1] = page

  local ui = { agents = {} }
  APP.ui.activity = ui
  ui.agents.claude = create_activity_robot(page, "claude", "CLAUDE", 8, {
    accent = C.claude,
    secondary = C.claude_secondary,
    card = C.claude_card,
    border = C.claude_line,
  }, "claude")
  ui.agents.codex = create_activity_robot(page, "codex", "CODEX", 164, {
    accent = C.codex,
    secondary = C.codex_secondary,
    card = C.codex_card,
    border = C.codex_line,
  }, "codex")

  ui.quota_panel = create_panel(page, 8, 160, 304, 33, C.card, 9, C.line)
  ui.claude_quota = create_label(ui.quota_panel, "C  5H --  7D --", FONT.tiny, C.claude_secondary, 10, 10, 134)
  create_panel(ui.quota_panel, 151, 7, 1, 19, C.line, 0, nil)
  ui.codex_quota = create_label(ui.quota_panel, "X  5H --  7D --", FONT.tiny, C.codex_secondary, 161, 10, 133)
end

local function build_overview_page(root)
  local page = create_panel(root, 0, 34, 320, 206, C.bg, 0, nil)
  APP.ui.pages[2] = page
  create_provider_card(
    page,
    "claude",
    "Claude",
    C.claude,
    C.claude_secondary,
    C.claude_track,
    C.claude_card,
    C.claude_line,
    4
  )
  create_provider_card(
    page,
    "codex",
    "Codex",
    C.codex,
    C.codex_secondary,
    C.codex_track,
    C.codex_card,
    C.codex_line,
    88
  )
  APP.ui.overview_footer = create_label(page, "LEFT/RIGHT PAGE   UP REFRESH", FONT.tiny, C.muted, 8, 177, 304, TEXT_ALIGN_CENTER)
  APP.ui.overview_updated = create_label(page, "Updated --", FONT.tiny, C.dim, 8, 190, 304, TEXT_ALIGN_CENTER)
end

local function build_cost_page(root)
  local page = create_panel(root, 0, 34, 320, 206, C.bg, 0, nil)
  APP.ui.pages[3] = page

  local oracle = create_panel(page, 8, 4, 304, 102, C.card, 12, C.line)
  create_label(oracle, "ORACLE CLOUD", FONT.small, C.muted, 12, 9, 142)
  APP.ui.oracle_status = create_label(oracle, "WAIT", FONT.tiny, C.dim, 217, 11, 74, TEXT_ALIGN_RIGHT)
  APP.ui.oracle_mtd = create_label(oracle, "--", FONT.hero, C.green, 12, 30, 280)
  APP.ui.oracle_yesterday = create_label(oracle, "Yesterday  --", FONT.small, C.muted, 14, 77, 276)

  local weather = create_panel(page, 8, 112, 304, 59, C.card_alt, 12, C.line)
  create_label(weather, "WEATHER", FONT.tiny, C.muted, 12, 8, 74)
  APP.ui.weather_temp = create_label(weather, "--", FONT.large, C.cyan, 12, 23, 88)
  APP.ui.weather_condition = create_label(weather, "Waiting", FONT.body, C.text, 103, 12, 188)
  APP.ui.weather_location = create_label(weather, "--", FONT.tiny, C.muted, 103, 34, 188)
  APP.ui.cost_footer = create_label(page, "LEFT/RIGHT PAGE   UP REFRESH", FONT.tiny, C.muted, 8, 181, 304, TEXT_ALIGN_CENTER)
  APP.ui.cost_updated = create_label(page, "Updated --", FONT.tiny, C.dim, 8, 194, 304, TEXT_ALIGN_CENTER)
end

local function build_status_page(root)
  local page = create_panel(root, 0, 34, 320, 206, C.bg, 0, nil)
  APP.ui.pages[4] = page
  local panel = create_panel(page, 8, 4, 304, 166, C.card, 12, C.line)

  APP.ui.system_state = create_label(panel, "MAC OFFLINE", FONT.large, C.red, 12, 12, 280)
  create_label(panel, "HOST", FONT.tiny, C.muted, 12, 52, 50)
  APP.ui.system_host = create_label(panel, host_text(), FONT.small, C.text, 64, 49, 226)
  create_label(panel, "POLL", FONT.tiny, C.muted, 12, 76, 50)
  APP.ui.system_poll = create_label(panel, tostring_fn(APP.config.poll_seconds) .. " sec", FONT.small, C.text, 64, 73, 82)
  create_label(panel, "SCHEMA", FONT.tiny, C.muted, 158, 76, 56)
  APP.ui.system_schema = create_label(panel, "--", FONT.small, C.text, 220, 73, 70, TEXT_ALIGN_RIGHT)
  create_label(panel, "HTTP", FONT.tiny, C.muted, 12, 100, 50)
  APP.ui.system_http = create_label(panel, "--", FONT.small, C.text, 64, 97, 82)
  create_label(panel, "FAIL", FONT.tiny, C.muted, 158, 100, 56)
  APP.ui.system_failures = create_label(panel, "0", FONT.small, C.text, 220, 97, 70, TEXT_ALIGN_RIGHT)
  create_label(panel, "UPDATED", FONT.tiny, C.muted, 12, 124, 62)
  APP.ui.system_updated = create_label(panel, "--", FONT.small, C.text, 77, 121, 213)
  APP.ui.system_message = create_label(panel, "Waiting for Mac service", FONT.tiny, C.dim, 12, 145, 280)

  APP.ui.status_footer = create_label(page, "LEFT/RIGHT PAGE   UP REFRESH", FONT.tiny, C.muted, 8, 181, 304, TEXT_ALIGN_CENTER)
  APP.ui.status_hint = create_label(page, "HOME EXIT", FONT.tiny, C.dim, 8, 194, 304, TEXT_ALIGN_CENTER)
end

local function build_ui()
  local root = lv_scr_act()
  APP.ui.root = root
  call(lv_obj_clean, root)
  call(lv_obj_set_style_bg_color, root, C.bg, MAIN_STYLE)
  call(lv_obj_set_style_bg_opa, root, 255, MAIN_STYLE)
  disable_scroll(root)
  build_header(root)
  build_activity_page(root)
  build_overview_page(root)
  build_cost_page(root)
  build_status_page(root)
end

local function update_provider(name, provider)
  local ui = APP.ui.providers[name]
  if not ui then return end
  provider = type(provider) == "table" and provider or {}
  local status = text_or(provider.status, "waiting")
  local five = tonumber_fn(provider.five_hour_percent)
  local weekly = tonumber_fn(provider.weekly_percent)
  local five_color = quota_color(five, status, ui.accent)
  local week_color = quota_color(weekly, status, ui.accent)

  set_text(ui.status, provider_status_text(provider))
  style_text(ui.status, FONT.small, provider_status_color(provider, ui.accent), TEXT_ALIGN_RIGHT)
  set_text(ui.five_value, percent_text(five))
  set_text(ui.week_value, percent_text(weekly))
  set_text(ui.five_reset, reset_countdown_text(provider.five_hour_resets_at))
  set_text(ui.week_reset, reset_date_text(provider.weekly_resets_at))
  style_text(ui.five_value, FONT.title, five_color, TEXT_ALIGN_RIGHT)
  style_text(ui.week_value, FONT.title, week_color, TEXT_ALIGN_RIGHT)
  set_progress(ui.five_bar, five or 0, five_color)
  set_progress(ui.week_bar, weekly or 0, week_color)
end

local function activity_state_color(state, accent, secondary)
  if state == "waiting" then return C.yellow end
  if state == "complete" then return C.green end
  if state == "error" then return C.red end
  if state == "idle" then return secondary or C.muted end
  return accent or C.green
end

local function activity_detail_text(activity)
  local event = text_or(activity.event, "idle")
  local tool_kind = text_or(activity.tool_kind, "")
  if event == "prompt" then return "PROMPT RECEIVED" end
  if event == "tool_start" then return "USING " .. (tool_kind ~= "" and tool_kind:upper() or "TOOL") end
  if event == "tool_done" then return "TOOL COMPLETE" end
  if event == "permission" then return "NEEDS APPROVAL" end
  if event == "notification" then return "NEEDS ATTENTION" end
  if event == "stop" then return "TURN COMPLETE" end
  if event == "failure" then return "TURN FAILED" end
  return APP.state.activity_available and "READY" or "WAITING FOR ACTIVITY"
end

local function activity_for_source(name)
  local document = type(APP.state.activity) == "table" and APP.state.activity or {}
  local sources = type(document.sources) == "table" and document.sources or {}
  local activity = type(sources[name]) == "table" and sources[name] or nil
  if activity then return activity end
  if document.source == name then return document end
  return { state = "idle", source = name, event = "idle", active_sessions = 0 }
end

local function refresh_agent_activity(ui, activity)
  if not ui then return end
  local state = text_or(activity.state, "idle")
  local valid = {
    idle = true,
    thinking = true,
    working = true,
    waiting = true,
    complete = true,
    error = true,
  }
  if not valid[state] then state = "idle" end
  local color = activity_state_color(state, ui.accent, ui.secondary)
  local active_sessions = tonumber_fn(activity.active_sessions) or 0
  local detail = activity_detail_text(activity)
  if active_sessions > 1 then
    detail = detail .. "  +" .. tostring_fn(active_sessions - 1)
  end

  set_text(ui.state, state:upper())
  set_text(ui.detail, detail)
  style_text(ui.state, FONT.tiny, color, TEXT_ALIGN_RIGHT)
  style_text(ui.detail, FONT.tiny, state == "idle" and ui.secondary or color, TEXT_ALIGN_CENTER)
  if ui.uses_pet_gif then
    if state ~= ui.pet_state and file_exists(pet_sd_path(ui.name, state)) then
      call(lv_gif_set_src, ui.pet_gif, pet_lvgl_path(ui.name, state))
      ui.pet_state = state
    end
    return
  end
  call(lv_obj_set_style_border_color, ui.body, color, MAIN_STYLE)
  call(lv_obj_set_style_border_color, ui.arm_left, color, MAIN_STYLE)
  call(lv_obj_set_style_border_color, ui.arm_right, color, MAIN_STYLE)
  call(lv_obj_set_style_border_color, ui.work_pad, color, MAIN_STYLE)
  call(lv_obj_set_style_bg_color, ui.eye_left, color, MAIN_STYLE)
  call(lv_obj_set_style_bg_color, ui.eye_right, color, MAIN_STYLE)
  call(lv_obj_set_style_bg_color, ui.chest, color, MAIN_STYLE)
end

local function refresh_activity_ui()
  local ui = APP.ui.activity
  if not ui or not ui.agents then return end
  refresh_agent_activity(ui.agents.claude, activity_for_source("claude"))
  refresh_agent_activity(ui.agents.codex, activity_for_source("codex"))

  local snap = APP.state.snapshot or {}
  local usage = type(snap.usage) == "table" and snap.usage or {}
  local claude = type(usage.claude) == "table" and usage.claude or {}
  local codex = type(usage.codex) == "table" and usage.codex or {}
  set_text(ui.claude_quota, "C  5H " .. percent_text(claude.five_hour_percent) .. "  7D " .. percent_text(claude.weekly_percent))
  set_text(ui.codex_quota, "X  5H " .. percent_text(codex.five_hour_percent) .. "  7D " .. percent_text(codex.weekly_percent))
end

local function animate_agent_activity(ui, activity, frame)
  if not ui then return end
  if ui.uses_pet_gif then return end
  local state = text_or(activity.state, "idle")
  local color = activity_state_color(state, ui.accent, ui.secondary)
  local phase = frame % 4
  local body_y = ui.body_y
  local left_arm_y = ui.arm_y
  local right_arm_y = ui.arm_y
  local bubble = ""
  local blink = frame % 24 == 0

  if state == "thinking" then
    body_y = ui.body_y - 1 + (phase >= 2 and 1 or 0)
    bubble = string.rep(".", (frame % 3) + 1)
  elseif state == "working" then
    body_y = ui.body_y - 1
    left_arm_y = phase < 2 and ui.arm_y + 3 or ui.arm_y - 3
    right_arm_y = phase < 2 and ui.arm_y - 3 or ui.arm_y + 3
    bubble = ui.robot_style == "claude" and "*" or "_"
  elseif state == "waiting" then
    bubble = phase < 2 and "!" or ""
  elseif state == "complete" then
    body_y = phase < 2 and ui.body_y - 3 or ui.body_y
    bubble = "OK"
  elseif state == "error" then
    bubble = phase < 2 and "!" or "ERR"
  else
    body_y = frame % 16 < 8 and ui.body_y or ui.body_y + 1
  end

  call(lv_obj_set_pos, ui.body, ui.body_x, body_y)
  call(lv_obj_set_pos, ui.arm_left, ui.arm_left_x, left_arm_y)
  call(lv_obj_set_pos, ui.arm_right, ui.arm_right_x, right_arm_y)
  call(lv_obj_set_height, ui.eye_left, blink and 2 or 5)
  call(lv_obj_set_height, ui.eye_right, blink and 2 or 5)
  set_text(ui.bubble, bubble)
  style_text(ui.bubble, FONT.title, color, TEXT_ALIGN_CENTER)
  set_visible(ui.work_pad, state == "working")
  set_visible(ui.spark_left, state == "complete" and phase < 2)
  set_visible(ui.spark_right, state == "complete" and phase >= 2)

  local key_color = state == "working" and (phase < 2 and ui.accent or ui.secondary) or ui.border
  call(lv_obj_set_style_bg_color, ui.work_key_1, key_color, MAIN_STYLE)
  call(lv_obj_set_style_bg_color, ui.work_key_2, key_color, MAIN_STYLE)
  call(lv_obj_set_style_bg_color, ui.work_key_3, key_color, MAIN_STYLE)
end

local function animate_activity()
  local ui = APP.ui.activity
  if not ui or not ui.agents then return end
  APP.state.activity_frame = ((APP.state.activity_frame or 0) + 1) % 240
  local frame = APP.state.activity_frame
  animate_agent_activity(ui.agents.claude, activity_for_source("claude"), frame)
  animate_agent_activity(ui.agents.codex, activity_for_source("codex"), frame + 2)
end

local function refresh_page_visibility()
  for index = 1, APP.PAGE_COUNT do
    set_visible(APP.ui.pages[index], index == APP.state.page)
  end
  local titles = { "AI Activity", "AI Usage", "Cost & Weather", "Connection" }
  set_text(APP.ui.title, titles[APP.state.page] or "AI Dashboard")
  set_text(APP.ui.page_badge, tostring_fn(APP.state.page) .. "/" .. tostring_fn(APP.PAGE_COUNT))
end

local function refresh_header()
  local label = "OFFLINE"
  local color = C.red
  if APP.state.request_inflight and not APP.state.online then
    label = "LINKING"
    color = C.yellow
  elseif APP.state.online then
    local age = 0
    if APP.state.last_success_ms then
      age = math_max(0, math_floor((now_ms() - APP.state.last_success_ms) / 1000))
    end
    if age <= APP.config.poll_seconds * 2 then
      label = "LIVE"
      color = C.green
    else
      label = tostring_fn(age) .. "s"
      color = C.yellow
    end
  end
  set_text(APP.ui.connection, label)
  style_text(APP.ui.connection, FONT.small, color, TEXT_ALIGN_RIGHT)
end

local function refresh_ui()
  if not APP.running then return end
  local snap = APP.state.snapshot or {}
  local usage = type(snap.usage) == "table" and snap.usage or {}
  update_provider("claude", usage.claude)
  update_provider("codex", usage.codex)
  refresh_activity_ui()

  local oracle = type(snap.oracle_cost) == "table" and snap.oracle_cost or {}
  local oracle_status = text_or(oracle.status, "waiting")
  local oracle_color = provider_status_color(oracle)
  set_text(APP.ui.oracle_status, oracle_status:upper())
  style_text(APP.ui.oracle_status, FONT.tiny, oracle_color, TEXT_ALIGN_RIGHT)
  set_text(APP.ui.oracle_mtd, money_text(oracle.currency, oracle.month_to_date_amount))
  style_text(APP.ui.oracle_mtd, FONT.hero, oracle_color, nil)
  set_text(APP.ui.oracle_yesterday, "Yesterday  " .. money_text(oracle.currency, oracle.yesterday_amount))

  local weather = type(snap.weather) == "table" and snap.weather or {}
  local temp = tonumber_fn(weather.temperature_c)
  set_text(APP.ui.weather_temp, temp and string_format("%.1f C", temp) or "--")
  set_text(APP.ui.weather_condition, text_or(weather.condition, "Waiting"))
  set_text(APP.ui.weather_location, text_or(weather.location, "--"))

  local updated = time_text(snap.updated_at, true)
  set_text(APP.ui.overview_updated, "Updated " .. updated .. "   Remaining quota")
  set_text(APP.ui.cost_updated, "Updated " .. updated)

  local online = APP.state.online
  set_text(APP.ui.system_state, online and "MAC ONLINE" or "MAC OFFLINE")
  style_text(APP.ui.system_state, FONT.large, online and C.green or C.red, nil)
  set_text(APP.ui.system_host, host_text())
  set_text(APP.ui.system_poll, tostring_fn(APP.config.poll_seconds) .. " sec")
  set_text(APP.ui.system_schema, APP.state.schema_version and ("v" .. tostring_fn(APP.state.schema_version)) or "--")
  set_text(APP.ui.system_http, APP.state.last_http_code and tostring_fn(APP.state.last_http_code) or "--")
  set_text(APP.ui.system_failures, tostring_fn(APP.state.failures or 0))
  set_text(APP.ui.system_updated, updated)
  set_text(APP.ui.system_message, online and "Mac service is reachable" or text_or(APP.state.last_error, "waiting"))

  refresh_page_visibility()
  refresh_header()
end

local function handle_snapshot(doc)
  if type(doc) ~= "table" or doc.ok ~= true or tonumber_fn(doc.schema_version) ~= 1 then
    return false, "invalid schema"
  end
  APP.state.snapshot = doc
  APP.state.schema_version = doc.schema_version
  APP.state.online = true
  APP.state.failures = 0
  APP.state.last_error = nil
  APP.state.last_success_ms = now_ms()
  return true
end

local function handle_activity(doc)
  if type(doc) ~= "table" or doc.ok ~= true or tonumber_fn(doc.schema_version) ~= 1 then
    return false
  end
  local valid = {
    idle = true,
    thinking = true,
    working = true,
    waiting = true,
    complete = true,
    error = true,
  }
  if not valid[doc.state] then return false end
  APP.state.activity = doc
  APP.state.activity_available = true
  APP.state.activity_last_success_ms = now_ms()
  return true
end

local function fetch_activity()
  if not APP.running or APP.state.activity_inflight then return end
  if not http or not http.get then return end
  APP.state.activity_inflight = true

  local headers = { ["Accept"] = "application/json" }
  if APP.config.access_token and APP.config.access_token ~= "" then
    headers["Authorization"] = "Bearer " .. APP.config.access_token
  end
  local options = {
    headers = headers,
    timeout = 2500,
    max_redirects = 1,
  }

  http.get(api_url("/v1/activity"), options, function(code, body)
    if not APP.running then return end
    APP.state.activity_inflight = false
    if code == 200 and type(body) == "string" then
      handle_activity(decode_json(body))
    end
    refresh_activity_ui()
  end)
end

local function fetch_status(force)
  if not APP.running or APP.state.request_inflight then
    return
  end
  if not http or not http.get then
    APP.state.online = false
    APP.state.last_error = "HTTP module unavailable"
    refresh_ui()
    return
  end

  APP.state.request_inflight = true
  if force then
    APP.state.last_error = "refreshing"
  end
  refresh_header()

  local headers = { ["Accept"] = "application/json" }
  if APP.config.access_token and APP.config.access_token ~= "" then
    headers["Authorization"] = "Bearer " .. APP.config.access_token
  end

  local options = {
    headers = headers,
    timeout = 4000,
    max_redirects = 1,
  }

  http.get(api_url("/v1/status"), options, function(code, body)
    if not APP.running then return end
    APP.state.request_inflight = false
    APP.state.last_http_code = code
    local ok = false
    local reason = nil

    if code == 200 and type(body) == "string" then
      local doc = decode_json(body)
      ok, reason = handle_snapshot(doc)
    elseif code == 401 then
      reason = "authentication failed"
    elseif code == 503 then
      reason = "status unavailable"
    else
      reason = "HTTP " .. tostring_fn(code or "error")
    end

    if not ok then
      APP.state.failures = (APP.state.failures or 0) + 1
      APP.state.last_error = reason or "request failed"
      if APP.state.failures >= 3 or not APP.state.last_success_ms then
        APP.state.online = false
      end
    end
    refresh_ui()
  end)
end

local function switch_page(delta)
  local page = APP.state.page + delta
  if page < 1 then page = APP.PAGE_COUNT end
  if page > APP.PAGE_COUNT then page = 1 end
  APP.state.page = page
  refresh_ui()
end

local function is_short(evt_type)
  if key and key.SHORT then
    return evt_type == key.SHORT
  end
  local fallback = rawget(_G, "KEY_EVENT_SHORT")
  return fallback and evt_type == fallback
end

local function handle_key(code, evt_type)
  if not is_short(evt_type) then return end
  local left = (key and key.LEFT) or rawget(_G, "KEY_LEFT")
  local right = (key and key.RIGHT) or rawget(_G, "KEY_RIGHT")
  local up = (key and key.UP) or rawget(_G, "KEY_UP")
  local down = (key and key.DOWN) or rawget(_G, "KEY_DOWN")
  local home = (key and key.HOME) or rawget(_G, "KEY_HOME")

  if code == left then
    switch_page(-1)
  elseif code == right or code == down then
    switch_page(1)
  elseif code == up then
    fetch_status(true)
  elseif code == home and app and app.exit then
    call(app.exit)
  end
end

local function bind_keys()
  if key and key.on and key.off then
    key.on(function(code, evt_type)
      handle_key(code, evt_type)
    end)
    APP.input_mode = "key"
    return
  end
  if app and app.on then
    app.on("key", function(_, evt_type, code)
      handle_key(code, evt_type)
    end)
    APP.input_mode = "app"
  end
end

local function start_timers()
  if not tmr or not tmr.create then
    APP.state.last_error = "timer module unavailable"
    refresh_ui()
    return
  end

  local poll = tmr.create()
  APP.timers.poll = poll
  poll:alarm(APP.config.poll_seconds * 1000, tmr.ALARM_AUTO, function()
    if APP.running then
      fetch_status(false)
    end
  end)

  local activity_poll = tmr.create()
  APP.timers.activity_poll = activity_poll
  activity_poll:alarm(APP.config.activity_poll_ms, tmr.ALARM_AUTO, function()
    if APP.running then
      fetch_activity()
    end
  end)

  local activity_animation = tmr.create()
  APP.timers.activity_animation = activity_animation
  activity_animation:alarm(250, tmr.ALARM_AUTO, function()
    if APP.running then
      animate_activity()
    end
  end)

  local tick = tmr.create()
  APP.timers.tick = tick
  tick:alarm(1000, tmr.ALARM_AUTO, function()
    if not APP.running then return end
    if APP.state.online and APP.state.last_success_ms then
      local age = now_ms() - APP.state.last_success_ms
      if age > math_max(15000, APP.config.poll_seconds * 4000) then
        APP.state.online = false
        APP.state.last_error = "connection stale"
      end
    end
    if APP.state.activity_available and APP.state.activity_last_success_ms then
      local activity_age = now_ms() - APP.state.activity_last_success_ms
      if activity_age > math_max(10000, APP.config.activity_poll_ms * 8) then
        APP.state.activity_available = false
        APP.state.activity = { state = "idle", source = "codex", event = "idle" }
        refresh_activity_ui()
      end
    end
    refresh_header()
  end)
end

function APP.stop(reason)
  if not APP.running then return end
  APP.running = false

  for _, timer in pairs(APP.timers or {}) do
    if timer then
      pcall_fn(function() timer:stop() end)
      pcall_fn(function() timer:unregister() end)
    end
  end
  APP.timers = {}

  if APP.input_mode == "key" and key and key.off then
    call(key.off)
  elseif APP.input_mode == "app" and app and app.on then
    call(app.on, "key", nil)
  end

  if APP.ui.root and lv_obj_clean then
    call(lv_obj_clean, APP.ui.root)
  end
  if rawget(_G, "AI_DASHBOARD_APP") == APP then
    _G.AI_DASHBOARD_APP = nil
  end
end

APP.shutdown = APP.stop

load_config()
build_ui()
bind_keys()
start_timers()
refresh_ui()
fetch_status(true)
fetch_activity()
