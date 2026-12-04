#!/usr/bin/env python3
"""Undervisited Radar -- spot next month's Roblox breakouts early.

The job: given a weekly snapshot of games that are still small (fewer than
25,000 lifetime visits), guess which of them will reach 100,000 visits
within the next 30 days, and rank the most likely candidates.

Method, in four steps:

1.  Spike-proofing.  A single viral day can make a dead game look hot, so
    each game's daily visit counts are winsorised: nothing may exceed
    3.0x the median of that game's own nonzero days.  Zeros stay zero.

2.  Level + growth.  A game's current level blends the median of its last
    3 (capped) days with the mean of its last 7, so one odd day cannot
    dominate either way.  Its growth rate is the least-squares slope of
    log(daily visits) against day index, shrunk toward zero by
    obs/(obs + 3.0) -- a trend seen on few days is trusted less.  The rate
    is then adjusted for staying power: players who favourite a game or
    sit in long sessions signal a title that keeps its audience.  The
    favourite ratio (centred on 0.05) and the average session length
    (centred on 13 minutes) each carry weight 0.3, and the combined
    multiplier is clamped to [0.3, 2.0] so it can dampen but never invent
    a trend.  Finally the whole platform's mood is added: the median
    log-slope of established games (>= 25,000 visits), weighted 2.0,
    because in a rising week everything floats a little higher.

3.  Decaying projection.  Growth rarely stays exponential, so the rate is
    projected 30 days forward with a daily decay of 0.94 applied inside
    the cumulative exponent: day d contributes rate * 0.94**d to the
    running log-growth, and the projected audience is level * exp(cum).
    The final rate is clamped to [-0.05, 0.25] before projecting.  A game
    is picked when its projected 30-day total reaches 0.65 of the
    100,000-visit breakout line; at most 10 picks, best projection first.

4.  Quiet weeks.  If the platform slope falls below -0.017, the whole
    catalogue is sliding and experience says nothing breaks out that
    week -- the correct answer is an empty list, not a hopeful guess.

All constants (decay 0.94, pick threshold 0.65, empty-week threshold
-0.017, winsor cap 3x, shrinkage 3, rate cap 0.25, favourite/session
weights 0.3, platform weight 2.0) were fitted on the contest kit's 12
practice snapshots.  The program is deterministic: standard library
only, no network, no clock, no randomness.
"""

import json
import math
import os
import statistics
import sys

# --- Fitted constants (see module docstring) -------------------------------
ELIGIBLE_BELOW = 25000        # games must still be "undervisited"
BREAKOUT_LINE = 100000        # visits a breakout must reach
WINSOR_FACTOR = 3.0           # cap daily counts at 3x the game's median
SHRINK = 3.0                  # slope shrinkage: rate *= obs / (obs + 3)
RATE_MIN, RATE_MAX = -0.05, 0.25
DECAY = 0.94                  # daily decay of the growth rate
HORIZON_DAYS = 30
PICK_FRACTION = 0.65          # projected total must reach 65% of the line
MAX_PICKS = 10
QUIET_WEEK_SLOPE = -0.017     # below this platform slope: pick nothing
PLATFORM_WEIGHT = 2.0
FAV_WEIGHT = 0.3
SESSION_WEIGHT = 0.3
FAV_CENTER, FAV_SCALE = 0.05, 10.0
SESSION_CENTER, SESSION_SCALE = 13.0, 10.0
STAY_MIN, STAY_MAX = 0.3, 2.0


def log_slope(series):
    """Least-squares slope of log(value) versus day index.

    Only days with a positive value take part (log of zero is undefined);
    with fewer than three such days there is no trustworthy trend and the
    slope is reported as 0.
    """
    points = [(day, math.log(value))
              for day, value in enumerate(series) if value > 0]
    if len(points) < 3:
        return 0.0
    n = len(points)
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mean_x) ** 2 for p in points)
    if sxx == 0:
        return 0.0
    sxy = sum((p[0] - mean_x) * (p[1] - mean_y) for p in points)
    return sxy / sxx


def clamp(value, low, high):
    return max(low, min(high, value))


def platform_slope(games):
    """Median log-slope across established games; 0 when there are none."""
    slopes = [log_slope(game.get("daily_visits") or [])
              for game in games
              if (game.get("visits") or 0) >= ELIGIBLE_BELOW]
    return statistics.median(slopes) if slopes else 0.0


def capped_series(daily):
    """Winsorise one game's daily counts; also return its positive count.

    The cap is WINSOR_FACTOR times the median of the nonzero days.  A game
    with no nonzero day at all yields an empty series.
    """
    nonzero = [v for v in daily if v > 0]
    if not nonzero:
        return [], 0
    cap = WINSOR_FACTOR * statistics.median(nonzero)
    return [min(v, cap) if v > 0 else 0 for v in daily], len(nonzero)


def project_total(game, plat_slope):
    """Projected visit total 30 days out, or None if the game is unusable."""
    daily = game.get("daily_visits") or []
    capped, observed = capped_series(daily)
    if not capped:
        return None

    recent3 = capped[-3:]
    recent7 = capped[-7:]
    level = (0.5 * statistics.median(recent3)
             + 0.5 * (sum(recent7) / len(recent7)))
    if level <= 0:
        return None

    rate = log_slope(capped)
    rate *= observed / (observed + SHRINK)

    visits = game.get("visits") or 0
    fav_ratio = (game.get("favorites") or 0) / visits if visits else 0.0
    staying = (FAV_WEIGHT * (fav_ratio - FAV_CENTER) * FAV_SCALE
               + SESSION_WEIGHT
               * ((game.get("avg_session_min") or 0) - SESSION_CENTER)
               / SESSION_SCALE)
    rate *= clamp(1.0 + staying, STAY_MIN, STAY_MAX)

    rate += PLATFORM_WEIGHT * plat_slope
    rate = clamp(rate, RATE_MIN, RATE_MAX)

    # The growth rate itself fades over time: each future day adds a
    # decayed slice of `rate` to the cumulative log-growth, and that day's
    # audience is the current level scaled by exp(cumulative).
    cumulative = 0.0
    future = 0.0
    for day in range(HORIZON_DAYS):
        cumulative += rate * DECAY ** day
        future += level * math.exp(cumulative)
    return visits + future


def rank_snapshot(snapshot):
    """Return the ranked list of predicted breakout game ids."""
    games = snapshot.get("games") or []
    plat = platform_slope(games)
    if plat < QUIET_WEEK_SLOPE:
        return []  # a sliding week: nothing breaks out, pick nothing

    threshold = PICK_FRACTION * BREAKOUT_LINE
    scored = []
    for game in games:
        if (game.get("visits") or 0) >= ELIGIBLE_BELOW:
            continue  # already visited enough; not this contest's quarry
        total = project_total(game, plat)
        if total is not None and total >= threshold:
            scored.append((game.get("id"), total))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [game_id for game_id, _ in scored[:MAX_PICKS]]


def rank_file(path):
    """Rank one snapshot file; any failure means an empty ranking."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        if not isinstance(snapshot, dict):
            return []
        return rank_snapshot(snapshot)
    except Exception:
        return []


def main():
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(output_dir, exist_ok=True)
    try:
        names = sorted(os.listdir(input_dir))
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".in"):
            continue
        ranked = rank_file(os.path.join(input_dir, name))
        out_path = os.path.join(output_dir, name[:-3] + ".out")
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"ranked": ranked}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
