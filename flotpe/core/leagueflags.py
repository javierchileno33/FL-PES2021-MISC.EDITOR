"""Country flag next to NEW leagues in FL 2027's *Select Team* list (shared core, doc 02 / doc 10).

Why this module exists: the flag shown next to a league in *Select Team* is NOT read from
Competition.bin (`area`, byte +3).  FL_2027.exe answers it from `0x140c950d0(slot)`, which
builds 23 hard-coded {slot, country} pairs and returns 0xFFFF (= no flag) for any other slot,
so a league created on one of the free native regulation ids (11, 60, 61, ...) never gets a
flag, whatever `area` says.

The fix is a tiny Sider Lua module (`flflags.lua`) that hooks that function with our own
{slot -> country} table: the hook idea and stub are Stagnant09's, as published in
Matozanato's FootballLife-new-leagues (`fl26comptab.lua`, MIT).  This module writes the Lua
file from the database (league -> regulation id -> country) and registers it in sider.ini.

The country id IS the flag id: `common/render/symbol/flag/flag_<id>.png`, the same id
Country.bin stores in bits 10..18 of its first dword.
"""

from __future__ import annotations

import os
import re
import struct

from . import backup
from .pesdb import COMP_AREAS, NATIVE_SELECTABLE_REG_IDS

MODULE_NAME = "flflags.lua"
NO_FLAG = 0xFFFF

# FL_2027.exe's own {area/region -> country} answers (Matozanato, tools/mkflags.py).  Used only
# when the country cannot be found by name in Country.bin.
EXE_AREA_COUNTRY = {
    2: 204, 3: 208, 4: 236, 5: 215, 6: 228, 7: 224, 8: 197, 9: 230, 12: 203, 15: 232,
    16: 146, 17: 144, 18: 147, 19: 148, 21: 7, 27: 190,
}
# Areas that are not a country (international, World Cup, custom).
_NO_COUNTRY_AREAS = {0, 1, 25, 26}
# COMP_AREAS labels that Country.bin spells differently.
_AREA_ALIASES = {
    "United States": ("USA", "United States", "U.S.A."),
    "Saudi Arabia": ("Saudi Arabia", "KSA"),
    "Netherlands": ("Netherlands", "Holland"),
    "Turkey": ("Turkey", "Türkiye", "Turkiye"),
}

_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s*=\s*(\d+),\s*--\s*comp=(\d+)\s+(auto|manual)\b")


def league_reg_id(db, comp_id: int) -> int | None:
    """Regulation id (+2, u16) of the league record (reg_type 4) of `comp_id`."""
    r = db._find_league_reg(comp_id)
    if r is None:
        return None
    return struct.unpack_from("<H", r, 2)[0]


def needs_hook(db, comp_id: int) -> bool:
    """True for leagues on a free native regulation id: the exe has no flag for their slot."""
    rid = league_reg_id(db, comp_id)
    return rid is not None and rid in NATIVE_SELECTABLE_REG_IDS


def country_for_area(db, area: int) -> int | None:
    """Flag/country id for a Competition.bin `area`, or None (no country)."""
    if area in _NO_COUNTRY_AREAS:
        return None
    label = dict(COMP_AREAS).get(area)
    if label and db.countries:
        wanted = {s.strip().upper() for s in _AREA_ALIASES.get(label, (label,))}
        hits = [cid for cid, names in db.countries.items()
                if any(n and n.strip().upper() in wanted for n in names)]
        if len(hits) == 1:
            return hits[0]
        if EXE_AREA_COUNTRY.get(area) in hits:
            return EXE_AREA_COUNTRY[area]
    return EXE_AREA_COUNTRY.get(area)


def country_label(db, country: int) -> str:
    """English name of a country (Country.bin language column 2), else the first name found."""
    names = db.countries.get(country) or []
    if len(names) > 2 and names[2]:
        return names[2]
    return next((n for n in names if n), "")


def flag_country(db, comp_id: int) -> tuple[int | None, str]:
    """(country id or None, 'manual' | 'auto') shown for `comp_id` in Select Team."""
    manual = db.league_flags.get(comp_id)
    if manual is not None:
        return (None if manual == NO_FLAG else manual), "manual"
    comp = db.competitions.get(comp_id)
    if comp is None:
        return None, "auto"
    return country_for_area(db, comp.area), "auto"


def module_path(sider_dir: str) -> str:
    return os.path.join(sider_dir, "modules", MODULE_NAME)


def load_overrides(db, sider_dir: str) -> dict[int, int]:
    """Read the manual choices saved in flflags.lua back into `db.league_flags` ({comp_id: country})."""
    path = module_path(sider_dir) if sider_dir else ""
    found: dict[int, int] = {}
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _LINE_RE.match(line)
                if m and m.group(4) == "manual":
                    found[int(m.group(3))] = int(m.group(2))
    db.league_flags.update({cid: c for cid, c in found.items() if cid in db.competitions})
    return found


def plan(db) -> list[tuple[int, int, int, str, str]]:
    """[(reg_id, comp_id, country, league name, 'auto'|'manual')] for every league that needs the hook."""
    out = []
    seen: set[int] = set()
    for cid in sorted(db.competitions):
        comp = db.competitions[cid]
        if not comp.is_league:
            continue
        rid = league_reg_id(db, cid)
        if rid is None or rid not in NATIVE_SELECTABLE_REG_IDS or rid in seen:
            continue
        country, how = flag_country(db, cid)
        if how == "manual" and db.league_flags.get(cid) == NO_FLAG:
            out.append((rid, cid, NO_FLAG, comp.name_en or comp.name, how))
        elif country is not None:
            out.append((rid, cid, country, comp.name_en or comp.name, how))
        seen.add(rid)
    return out


def _clean(s: str) -> str:
    return re.sub(r"[\r\n\]\[]", " ", s or "")[:60]


def render_lua(entries, country_name=lambda c: "") -> str:
    rows = []
    for rid, cid, country, name, how in entries:
        cn = "no flag" if country == NO_FLAG else _clean(country_name(country)) or f"country {country}"
        rows.append(f"  [{rid}] = {country}, -- comp={cid} {how} {_clean(name)} ({cn})")
    return _LUA_TEMPLATE.replace("--@ENTRIES@", "\n".join(rows))


def _ensure_ini(sider_dir: str, backup_root: str | None) -> bool:
    ini = os.path.join(sider_dir, "sider.ini")
    if not os.path.isfile(ini):
        return False
    with open(ini, encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    active = [ln.strip().lower() for ln in lines if not ln.strip().startswith(";")]
    has_mod = any(MODULE_NAME in s and s.startswith("lua.module") for s in active)
    has_ffi = any(re.match(r"luajit\.ext\.enabled\s*=\s*1", s) for s in active)
    has_lua = any(re.match(r"lua\.enabled\s*=\s*1", s) for s in active)
    if has_mod and has_ffi and has_lua:
        return False
    backup.make_backup(ini, backup_root)
    new = [ln for ln in lines if MODULE_NAME not in ln.lower()]
    if not has_lua:
        new.append("\tlua.enabled = 1\n")
    if not has_ffi:
        idx = next((i for i, ln in enumerate(new) if ln.strip().lower().startswith("lua.enabled")), None)
        line = "\tluajit.ext.enabled = 1\n"
        new.insert(idx + 1, line) if idx is not None else new.append(line)
    # after the last FL 2027 engine module (fl26*), else after luajit.ext.enabled
    idx = None
    for i, ln in enumerate(new):
        s = ln.strip().lower()
        if s.startswith("lua.module") and "fl26" in s:
            idx = i
    if idx is None:
        idx = next((i for i, ln in enumerate(new) if ln.strip().lower().startswith("luajit.ext.enabled")), None)
    line = f'\tlua.module = "{MODULE_NAME}"\n'
    if idx is None:
        new.append(line)
    else:
        new.insert(idx + 1, line)
    with open(ini, "w", encoding="utf-8") as fh:
        fh.writelines(new)
    return True


def install(db, sider_dir: str, backup_root: str | None = None) -> str | None:
    """Write `modules/flflags.lua` for the current database and register it in sider.ini.

    Does nothing (returns None) when no league needs the hook and the module is not installed.
    Returns the module path when it was written or already up to date.
    """
    if not sider_dir or not os.path.isdir(sider_dir):
        return None
    entries = plan(db)
    path = module_path(sider_dir)
    if not entries and not os.path.isfile(path):
        return None
    text = render_lua(entries, lambda c: country_label(db, c))
    old = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            old = fh.read()
    if old != text:
        if old is not None:
            backup.make_backup(path, backup_root)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    _ensure_ini(sider_dir, backup_root)
    return path


_LUA_TEMPLATE = r'''--[[
flflags -- country flag next to NEW leagues in FL 2027's Select Team list.

Written by FL: OTPE / FL-PES 2021 MEGA EDITOR (core/leagueflags.py). Do not edit by hand:
the tools rewrite this file on every save; choose the flag in the editor instead.

The flag next to a league in Select Team comes from 0x140c950d0(slot): 23 hard-coded
{slot, country} pairs, 0xffff (no flag) for any other slot -- so a league on a free native
regulation id (11, 60, 61, ...) shows no flag whatever Competition.bin says. This module
looks up each league's slot in the exe's competition table and hooks that function with a
table of its own; slots it does not list keep the game's answer.

Hook and stub: Stagnant09, as published in Matozanato's FootballLife-new-leagues
(sider/experimental/fl26comptab.lua, MIT License). Works alongside fl26comptab: whichever
loads second chains to the other.

Needs sider.ini: lua.enabled = 1 and luajit.ext.enabled = 1.
--]]

local m = {}

-- {regulation id = country (flag) id}
local ID_COUNTRY = {
--@ENTRIES@
}

local LEA_BY_ID = 0x1414fdbda           -- lea r12,[table]   (4c 8d 25 disp32), lookup by id
local COUNT_GETTER = 0x1414fe1e0        -- mov eax, <rows>   (b8 imm32)
local DEFAULT_BASE, DEFAULT_ROWS = 0x1434fdf00, 165
local STRIDE, OFF_ID, OFF_SLOT = 0x108, 0x00, 0x04
local SLOT_FN = 0x140c950d0
local SLOT_FN_PROLOGUE = "48895c240855488d6c24a94881ecd0000000"   -- 18 bytes
local SLOT_FN_RESUME = 0x12
local NSLOTS = 1024
local STUB_AT = { 0x15e300000, 0x15f300000, 0x161300000, 0x171300000, 0x15e400000 }

local function u32le(v)
  return string.char(v % 256, math.floor(v / 256) % 256, math.floor(v / 65536) % 256, math.floor(v / 16777216) % 256)
end
local function rd32(s, i)
  local a, b, c, d = s:byte(i, i + 3)
  return a + b * 256 + c * 65536 + d * 16777216
end
local function bin2hex(s) return (s:gsub(".", function(c) return string.format("%02x", c:byte()) end)) end
local function hex2bin(h) return (h:gsub("%x%x", function(b) return string.char(tonumber(b, 16)) end)) end
local function rel32(from_next, to)
  local d = to - from_next
  if d >= 0x80000000 or d < -0x80000000 then return nil end
  if d < 0 then d = d + 0x100000000 end
  return u32le(d)
end

local function table_base()
  local s = memory.read(LEA_BY_ID, 7)
  local base, rows = DEFAULT_BASE, DEFAULT_ROWS
  if s and #s == 7 and bin2hex(s:sub(1, 3)) == "4c8d25" then
    local d = rd32(s, 4)
    if d >= 0x80000000 then d = d - 0x100000000 end
    base = LEA_BY_ID + 7 + d
  end
  local c = memory.read(COUNT_GETTER, 5)
  if c and #c == 5 and c:byte(1) == 0xb8 then
    local n = rd32(c, 2)
    if n > 0 and n <= 4096 then rows = n end
  end
  return base, rows
end

local function install(slot_country, named)
  local got = bin2hex(memory.read(SLOT_FN, #SLOT_FN_PROLOGUE / 2))
  local theirs
  if got:sub(1, 2) == "e9" and got:sub(11) == SLOT_FN_PROLOGUE:sub(11) then
    local r = rd32(memory.read(SLOT_FN + 1, 4), 1)
    if r >= 0x80000000 then r = r - 0x100000000 end
    theirs = SLOT_FN + 5 + r
  end
  if got ~= SLOT_FN_PROLOGUE and not theirs then
    log(string.format("flflags: bytes at 0x%x are %s, expected %s -- no flags", SLOT_FN, got, SLOT_FN_PROLOGUE))
    return
  end
  local size = 0x3b + 2 * NSLOTS
  local stub
  for _, pref in ipairs(STUB_AT) do
    local p = ffi.C.flflags_VirtualAlloc(ffi.cast("void*", pref), size, 0x3000, 0x40)  -- PAGE_EXECUTE_READWRITE
    if p ~= nil then stub = tonumber(ffi.cast("uint64_t", p)); break end
  end
  if not stub then log("flflags: VirtualAlloc for the stub failed -- no flags"); return end
  local back
  if theirs then back = rel32(stub + 0x24 + 5, theirs) else back = rel32(stub + 0x3b, SLOT_FN + SLOT_FN_RESUME) end
  local into = rel32(SLOT_FN + 5, stub)
  if not (back and into) then log("flflags: stub out of jump range -- no flags"); return end
  -- 0x00 cmp ecx,NSLOTS-1 ; ja 0x24 ; mov eax,ecx ; lea rdx,[tbl] ; movzx eax,word [rdx+rax*2]
  -- 0x19 cmp ax,-1 ; je 0x24 ; ret ; 0x24 original prologue (or jmp to the other hook) ; 0x3b table
  local code = "\129\249" .. u32le(NSLOTS - 1) .. "\15\135\24\0\0\0" .. "\137\200" .. "\72\141\21\38\0\0\0"
            .. "\15\183\4\66" .. "\102\61\255\255" .. "\15\132\1\0\0\0" .. "\195"
  if theirs then
    code = code .. "\233" .. back .. string.rep("\144", 0x3b - 0x24 - 5)
  else
    code = code .. hex2bin(SLOT_FN_PROLOGUE) .. "\233" .. back
  end
  if #code ~= 0x3b then log("flflags: stub size " .. #code .. ", expected 59 -- no flags"); return end
  local tbl = {}
  for sl = 0, NSLOTS - 1 do
    local c = slot_country[sl] or 0xffff
    tbl[#tbl + 1] = string.char(c % 256, math.floor(c / 256) % 256)
  end
  ffi.copy(ffi.cast("void*", stub), code .. table.concat(tbl))
  memory.write(SLOT_FN, "\233" .. into)
  log(string.format("flflags: stub at 0x%x, %d league slots carry a flag%s", stub, named,
                    theirs and string.format(" (chained to the hook at 0x%x)", theirs) or ""))
end

function m.init(ctx)
  -- Sider's Lua sandbox has no next() or pcall() (and no assert() is relied on): only pairs/ipairs/string/math/table
  local count = 0
  for _ in pairs(ID_COUNTRY) do count = count + 1 end
  if count == 0 then log("flflags: no leagues to flag"); return end
  if ffi == nil then log("flflags: global ffi is nil -- set luajit.ext.enabled = 1 in sider.ini"); return end
  -- own name, so a VirtualAlloc already declared by fl26comptab or another module does not clash
  ffi.cdef([[ void* flflags_VirtualAlloc(void*, size_t, uint32_t, uint32_t) asm("VirtualAlloc"); ]])
  local base, rows = table_base()
  local slot_of = {}
  for i = 0, rows - 1 do
    local r = memory.read(base + i * STRIDE, 8)
    if r and #r == 8 then
      local id = rd32(r, OFF_ID + 1)
      if slot_of[id] == nil then slot_of[id] = rd32(r, OFF_SLOT + 1) end
    end
  end
  local slot_country, named = {}, 0
  for id, c in pairs(ID_COUNTRY) do
    local sl = slot_of[id]
    if not sl or sl == 123 or sl >= NSLOTS then
      log(string.format("flflags: regulation %d has no slot in Select Team -- no flag for it", id))
    elseif slot_country[sl] == nil then
      slot_country[sl] = c
      if c ~= 0xffff then named = named + 1 end
      log(string.format("flflags: regulation %d -> slot %d -> country %d", id, sl, c))
    end
  end
  if named > 0 then install(slot_country, named) end
end

return m
'''
