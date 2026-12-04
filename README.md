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

2. **Level and growth, with staying power.** A game's current level is
   the average of two views of its recent (capped) traffic: the median
   of the last 3 days and the mean of the last 7. Its growth rate is the
   least-squares slope of log daily visits over time, shrunk toward
   zero when it rests on few observed days. Then comes staying power:
   games that players favourite often, and games where sessions run
   long, tend to keep the audience they win, so the favourite-to-visits
   ratio and the average session length nudge the growth rate up or
   down (within firm limits). The mood of the whole platform — the
   median growth slope of already-established games — is folded in too,
   since rising weeks lift small games along with big ones.

3. **Decaying projection.** Real growth cools off, so the projection
   does not simply compound today's rate for a month. Over a 30-day
   horizon the daily growth contribution decays by a factor of 0.94,
   applied inside the cumulative exponent, and the projected audience
   accumulates day by day. A game makes the list only if its projected
   total reaches 0.65 × 100,000 visits — close enough to the breakout
   line that the remaining gap is plausible, far enough that long shots
   stay off the list.

4. **Quiet-week detection.** Some weeks the entire catalogue is
   sliding. When the platform-wide growth slope drops below −0.017,
   the honest forecast is that nothing breaks out, and the program
   returns an empty list rather than dressing up the least-bad games
   as picks.

Every constant in the model (the 3× cap, the 0.94 decay, the 0.65 pick
threshold, the −0.017 quiet-week line, and the rest) was fitted on the
12 practice snapshots shipped in the contest kit.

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
