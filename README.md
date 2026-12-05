# Undervisited Radar

A make.fun contest entry that reads a weekly snapshot of small Roblox
games and predicts which of them will break out — reaching 100,000
lifetime visits within the next 30 days. Only games still under 25,000
visits are candidates; the program ranks up to ten of them, most likely
breakout first.

## How it works

1. **Spike-proofing.** One freak day (a streamer mention, a bot surge)
   can make a flat game look explosive. Before anything else, each
   game's daily visit counts are capped at three times the median of
   that game's own nonzero days, so a single spike can lift the numbers
   a little but never carry the whole verdict. Days with zero visits
   stay zero.

2. **Level and growth, with staying power.** A game's current level
   blends two views of its recent (capped) traffic: the calendar view
   (the median of the last 3 days and the mean of the last 7) counts
   for about a third (~1/3), and the observed-days view — the same
   statistics over the days the game actually existed, ignoring its
   pre-release zeros — counts for about two thirds (~2/3), because a
   three-day-old game is not half as strong as its zero-padded calendar
   week suggests. Its growth rate is the least-squares slope of log
   daily visits over time (with a small admixture of the last-7-days
   slope), shrunk toward zero by obs/(obs + shrink): the slope
   shrinkage is 5.65, and much stronger at 10.69 for games with fewer
   than 7 observed days, because a launch week's slope is mostly
   noise. Then comes staying power: games that players favourite
   often, and games where sessions run long, tend to keep the audience
   they win, so the favourite-to-visits ratio (weight 0.94, centred on
   0.05) and the average session length (weight 0.05, centred on 13
   minutes) form a multiplier clamped to [0.3, 2.0]. Games observed
   for at most 3 days also get a small launch allowance of 0.0088
   (times the staying-power multiplier): a brand-new title with real
   staying power can accelerate from a standing start. The mood of the
   whole platform — the median growth slope of already-established
   games, weighted 0.92 — is folded in too, since rising weeks lift
   small games along with big ones.

3. **Slow-decay projection.** Real growth cools off, so the projection
   does not simply compound today's rate for a month. The final rate
   is clamped to [-0.041, 0.201], and over a 30-day horizon the daily
   growth contribution decays by a factor of 0.9912, applied inside
   the cumulative exponent, with the projected audience accumulating
   day by day. A game makes the list only if its projected total
   reaches the full breakout line — factor 1.003 × 100,000 visits —
   stricter than v1's 0.65, because every wrong pick dilutes the
   right ones.

4. **Quiet-week detection.** When the platform slope falls below
   -0.0057 the week is quiet: the pick bar relaxes slightly (×0.953)
   but at most 3 games may be named, since quiet weeks hide only a
   handful of breakouts. And when the platform-wide growth slope
   drops below -0.017, the whole catalogue is sliding, the honest
   forecast is that nothing breaks out, and the program returns an
   empty list rather than dressing up the least-bad games as picks.

Every constant in the model (the 3× cap, the 0.9912 decay, the 1.003
pick factor, the -0.0057 quiet band and -0.017 empty-week line, and
the rest) was fitted on the 12 practice snapshots shipped in the
contest kit.

## Running it

```sh
python3 main.py
```

The program reads every `*.in` file (a JSON snapshot) from `/input`
and writes a matching `<id>.out` file containing `{"ranked": [...]}`
to `/output`. Both locations can be overridden:

```sh
MAKEFUN_INPUT_DIR=/path/to/inputs MAKEFUN_OUTPUT_DIR=/path/to/outputs \
    python3 main.py
```

It uses only the Python 3 standard library, is fully deterministic,
and never crashes on a malformed snapshot — a file it cannot parse
simply produces an empty ranking. Snapshots with shorter daily histories
or missing optional fields are handled gracefully.
