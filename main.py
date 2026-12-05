#!/usr/bin/env python3
"""Undervisited Radar -- spot next month's Roblox breakouts early.

The job: given a weekly snapshot of games that are still small (fewer than
25,000 lifetime visits), guess which of them will reach 100,000 visits
within the next 30 days, and rank the most likely candidates.

Method, in four steps:

1.  Spike-proofing.  A single viral day can make a dead game look hot, so
    each game's daily visit counts are winsorised: nothing may exceed
    3.0x the median of that game's own nonzero days.  Zeros stay zero.

2.  Level + growth.  A game's current level blends two views of its
    recent (capped) traffic: the calendar view (median of the last 3
    days, mean of the last 7) counts for about a third, and the
    observed-days view -- the same statistics over the days the game
    actually existed, ignoring the pre-release zeros -- counts for about
    two thirds, because a three-day-old game is not half as strong as
    its zero-padded calendar week suggests.  Its growth rate is the
    least-squares slope of log(daily visits) against day index (with a
    small admixture of the last-7-days slope), shrunk toward zero by
    obs/(obs + shrink): the shrinkage is much stronger for games with
    fewer than 7 observed days (shrink 10.7 instead of 5.7), because a
    launch week's slope is mostly noise -- v1 trusted a 4-day-old game's
    steep slope, projected it past 140,000, and it stalled near 52,000.
    The rate is then adjusted for staying power: the favourite ratio
    (weight 0.94, centred on 0.05) and the average session length
    (weight 0.05, centred on 13 minutes) form a multiplier clamped to
    [0.3, 2.0].  Games observed for at most 3 days get a tiny launch
    allowance (0.0088 times the staying multiplier): a brand-new title
    with real staying power can accelerate from a standing start.
    Finally the platform's mood is added: the median log-slope of
    established games (>= 25,000 visits), weighted 0.92.

3.  Slow-decay projection.  The rate is projected 30 days forward with
    a gentle daily decay of 0.9912 inside the cumulative exponent: day d
    contributes rate * 0.9912**d to the running log-growth, and the
    projected audience is level * exp(cumulative).  The final rate is
    clamped to [-0.041, 0.201] before projecting.  A game is picked only
    when its projected 30-day total reaches the full 100,000-visit
    breakout line (factor 1.003) -- v2 is stricter than v1's 0.65,
    because in quiet weeks every wrong pick dilutes the few right ones.

4.  Quiet weeks.  When the platform slope is below -0.0057 the week is
    quiet: the pick bar relaxes slightly (x0.953) but at most 3 games
    may be named, since quiet weeks hide only a handful of breakouts.
    If the platform slope falls below -0.017, the whole catalogue is
    sliding and nothing breaks out -- the answer is an empty list.

All constants were fitted on the contest kit's 12 practice snapshots
(coordinate + random search against the exact contest score, with the
weakest snapshot's margin maximised).  The program is deterministic:
standard library only, no network, no clock, no randomness.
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
SHRINK = 5.65                 # slope shrinkage for established games
SHRINK_YOUNG = 10.69          # much stronger shrinkage under 7 observed days
YOUNG_OBS = 7
RATE_MIN, RATE_MAX = -0.041, 0.201
DECAY = 0.9912                # daily decay of the growth rate
HORIZON_DAYS = 30
PICK_FRACTION = 1.003         # projected total must reach the breakout line
MAX_PICKS = 10
QUIET_BAND = -0.0057          # below this platform slope the week is quiet
QUIET_FRACTION = 0.953        # quiet-week pick bar multiplier
QUIET_CAP = 3                 # quiet weeks: name at most 3 games
QUIET_WEEK_SLOPE = -0.017     # below this platform slope: pick nothing
PLATFORM_WEIGHT = 0.92
FAV_WEIGHT = 0.94
SESSION_WEIGHT = 0.05
FAV_CENTER, FAV_SCALE = 0.05, 10.0
SESSION_CENTER, SESSION_SCALE = 13.0, 10.0
STAY_MIN, STAY_MAX = 0.3, 2.0
LEVEL_OBSERVED_MIX = 0.684    # weight of the observed-days level view
SLOPE_RECENT_MIX = 0.025      # weight of the last-7-days slope
LAUNCH_OBS = 3                # games seen at most this many days ...
LAUNCH_ADD = 0.0088           # ... get this small launch allowance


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

    # Calendar view of the level: median of the last 3 days blended with
    # the mean of the last 7 days (zero-padded for pre-release days).
    recent3 = capped[-3:]
    recent7 = capped[-7:]
    level_calendar = (0.5 * statistics.median(recent3)
                      + 0.5 * (sum(recent7) / len(recent7)))
    # Observed-days view: same statistics over the days that exist, so a
    # young game's pre-release zeros do not halve its apparent strength.
    seen = [v for v in capped if v > 0]
    seen3 = seen[-3:]
    seen7 = seen[-7:]
    level_observed = (0.5 * statistics.median(seen3)
                      + 0.5 * (sum(seen7) / len(seen7)))
    level = ((1.0 - LEVEL_OBSERVED_MIX) * level_calendar
             + LEVEL_OBSERVED_MIX * level_observed)
    if level <= 0:
        return None

    rate = ((1.0 - SLOPE_RECENT_MIX) * log_slope(capped)
            + SLOPE_RECENT_MIX * log_slope(capped[-7:]))
    shrink = SHRINK_YOUNG if observed < YOUNG_OBS else SHRINK
    rate *= observed / (observed + shrink)

    visits = game.get("visits") or 0
    fav_ratio = (game.get("favorites") or 0) / visits if visits else 0.0
    staying = clamp(1.0
                    + FAV_WEIGHT * (fav_ratio - FAV_CENTER) * FAV_SCALE
                    + SESSION_WEIGHT
                    * ((game.get("avg_session_min") or 0) - SESSION_CENTER)
                    / SESSION_SCALE,
                    STAY_MIN, STAY_MAX)
    rate *= staying
    if observed <= LAUNCH_OBS:
        rate += LAUNCH_ADD * staying

    rate += PLATFORM_WEIGHT * plat_slope
    rate = clamp(rate, RATE_MIN, RATE_MAX)

    # The growth rate itself fades slowly: each future day adds a decayed
    # slice of `rate` to the cumulative log-growth, and that day's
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

    fraction = PICK_FRACTION
    cap = MAX_PICKS
    if plat < QUIET_BAND:
        fraction *= QUIET_FRACTION  # quiet week: slightly softer bar ...
        cap = QUIET_CAP             # ... but only a handful of names
    threshold = fraction * BREAKOUT_LINE
    scored = []
    for game in games:
        if (game.get("visits") or 0) >= ELIGIBLE_BELOW:
            continue  # already visited enough; not this contest's quarry
        total = project_total(game, plat)
        if total is not None and total >= threshold:
            scored.append((game.get("id"), total))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [game_id for game_id, _ in scored[:cap]]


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
