#!/usr/bin/env bash
# window.sh — single source of truth for the three daily check windows.
#
# The window times used to live in three places (bot-poll.yml dispatch
# case, check-feeds.yml crons, poll-watchdog.yml recovery) and drifted:
# on 8 Dec 2026 the 08:30 branch was missing from bot-poll.yml while
# the cron existed, so the 10:30 Cairo check never ran. Every workflow
# sources this file instead of re-implementing the mapping.
#
# Windows (UTC): 06:00-06:14 -> -06, 08:30-08:44 -> -08, 18:00-18:14 -> -18.
# Window key format: YYYY-MM-DD-06 | YYYY-MM-DD-08 | YYYY-MM-DD-18.
# The key is a plain string; lexicographic comparison orders windows
# chronologically, so "marker >= key" means "this window (or a later
# one) already completed".
#
# Source-only library: sourcing it defines functions and has no side
# effects. It is safe to source twice (guard below).
[ -n "${WINDOW_SH_LOADED:-}" ] && return 0
WINDOW_SH_LOADED=1
# Window keys sort chronologically as plain strings only under a
# fixed locale — pin it so `>`/`==` comparisons never depend on the
# runner's locale.
export LC_ALL=C

# valid_window_key KEY — exit 0 iff KEY matches YYYY-MM-DD-(06|08|18)
# with a plausible calendar date (month 01-12, day 01-31). Pure bash,
# no `date -d`, so it behaves the same on every runner.
valid_window_key() {
  [[ "${1:-}" =~ ^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])-(06|08|18)$ ]]
}

# marker_ge MARKER KEY — exit 0 iff MARKER is a valid window key and
# MARKER >= KEY. An absent or malformed marker is never >= anything:
# callers treat that as "not completed" (fail open — a missed check is
# retried, never silently skipped).
marker_ge() {
  local marker="${1:-}" key="${2:-}"
  valid_window_key "$marker" || return 1
  valid_window_key "$key" || return 1
  [[ "$marker" > "$key" || "$marker" == "$key" ]]
}

# _today_utc — the run's UTC date (YYYY-MM-DD).
_today_utc() {
  date -u +%Y-%m-%d
}

# window_key_from_hm HH:MM — key for a clock time, or empty outside windows.
window_key_from_hm() {
  local hm="${1:-}" suffix=""
  case "$hm" in
    06:0[0-9] | 06:1[0-4]) suffix="-06" ;;
    08:3[0-9] | 08:4[0-4]) suffix="-08" ;;
    18:0[0-9] | 18:1[0-4]) suffix="-18" ;;
    *) return 0 ;;
  esac
  printf '%s%s\n' "$(_today_utc)" "$suffix"
}

# window_key_now — key for the current UTC time, or empty outside windows.
window_key_now() {
  window_key_from_hm "$(date -u +%H:%M)"
}

# window_key_from_cron CRON — key for a check-feeds cron trigger.
# Accepts "0 6", "30 8", "0 18" and the full forms "0 6 * * *",
# "30 8 * * *", "0 18 * * *", using the run's UTC date. Anything else
# prints nothing (caller runs ungated — a late cron must still run as
# a backup, never be dropped for an unrecognised schedule string).
window_key_from_cron() {
  local cron="${1:-}" suffix=""
  case "$cron" in
    "0 6" | "0 6 * * *") suffix="-06" ;;
    "30 8" | "30 8 * * *") suffix="-08" ;;
    "0 18" | "0 18 * * *") suffix="-18" ;;
    *) return 0 ;;
  esac
  printf '%s%s\n' "$(_today_utc)" "$suffix"
}

# most_recent_window — the latest window whose start is <= now.
# Prints one line: "KEY START_EPOCH START_ISO" where START_ISO is
# UTC "YYYY-MM-DDTHH:MM:SSZ". Before 06:00 UTC the most recent window
# is yesterday's 18:00. Used by the watchdog recovery (A2).
most_recent_window() {
  local now start suffix
  now="$(date -u +%s)"
  local day_start=$((now - now % 86400))
  # Candidate starts today, latest first.
  for candidate in $((day_start + 18 * 3600)) \
                   $((day_start + 30600)) \
                   $((day_start + 6 * 3600)); do
    if [ "$candidate" -le "$now" ]; then
      start="$candidate"
      break
    fi
  done
  if [ -z "${start:-}" ]; then
    # Before 06:00: yesterday's 18:00 window.
    start=$((day_start - 6 * 3600))
  fi
  case "$start" in
    $((day_start + 6 * 3600))) suffix="-06" ;;
    $((day_start + 30600))) suffix="-08" ;;
    *) suffix="-18" ;;
  esac
  # NOTE: the case above only matches today's candidates; yesterday's
  # 18:00 falls through to the default "-18", which is correct.
  local day
  day="$(date -u -d "@$start" +%Y-%m-%d)"
  local iso
  iso="$(date -u -d "@$start" +%Y-%m-%dT%H:%M:%SZ)"
  printf '%s%s %s %s\n' "$day" "$suffix" "$start" "$iso"
}
