# Comp Build Lab for Volibear

The Volibear (top lane) version of [Comp Build Lab](https://github.com/reWr4th/comp-build-lab),
made from the [Azir version](https://github.com/reWr4th/comp-build-lab-azir): runes, summoner
spells, starter, boots and a full item build **for Volibear in top lane against a specific
enemy composition**, built only from Platinum+ ranked games **with Volibear in top**, from
every server (EUW, KR, NA, ...). During the game, the "threat tower" lets you (or the live
game data) move enemies up as they get fed, and the build updates.

- Personal research project, not a public product.
- Only aggregate statistics; no individual players are profiled or shown.
- Data is stored locally and never shared or sold.

How it works in detail: [DESIGN.md](DESIGN.md).

## Why a separate version

Volibear is in about 4% of Plat+ games, so a crawler that downloads random games finds about
one Volibear game in 25. Riot's match history can't be filtered by champion, and every game
costs 2 requests (the match, to see who played, then the timeline with the item purchases).
So the ceiling is **50 Volibear games per 2 minutes (~1,500/hour) per world region**
(Europe, Americas, Asia, SEA: each has its own request budget), reached only if almost every
match requested has Volibear in top. To get close, this version:

1. **Finds real Volibear players.** A checker looks up the top 10 champions (by mastery) of
   players and keeps the ones with Volibear in it. It checks the top laners seen in
   downloaded games first, then Plat+ ladder players. This uses each server's own request
   budget (`euw1`, `kr`...), which is separate from the match budget, so it doesn't slow down
   match downloads.
2. **Pinpoints before downloading a history.** Mastery says when the player last played
   Volibear, so the crawler first asks only for that player's ranked games around that time
   (1-3 matches). If one has Volibear in top, the player is confirmed.
3. **Downloads histories only of confirmed players** (up to 300 games each), processes the
   queue best players first, and drops a player's queue if fewer than 15% of their checked
   games had Volibear in top.
4. Volibear players met in any downloaded game are added too (after checking they're Plat+).
5. **Never sits idle:** when there's no Volibear player to follow, it checks recent games of
   random Plat+ players; every Volibear game found there confirms another Volibear player.

The status line shows the **hit rate** (share of downloaded matches that had Volibear in top)
and the games per hour. It starts slower for the first minutes, while the first Volibear
players are found and confirmed.

---

## Setup (once)

You need **Python 3.10 or newer**. Download this repository (green **Code** button, then
**Download ZIP**, then extract it; or `git clone https://github.com/reWr4th/comp-build-lab-volibear`),
open a terminal in the folder and run:

```
pip install -r requirements.txt
```

Create your settings file and put your Riot API key in it (see **API keys** below):

```
Copy-Item .env.example .env
notepad .env
```

> On Windows, if `python` doesn't work, use `py` instead (e.g. `py -m cbl demo`). If `pip`
> doesn't work, use `py -m pip install -r requirements.txt`.

### API keys

Use a key of your own, from [developer.riotgames.com](https://developer.riotgames.com) (sign
in with your Riot account):

- The **development key** on the dashboard works right away, but stops working 24 hours after
  you create it: when the crawler stops with a key error, regenerate it, paste it into `.env`
  and start again.
- A **personal key** never expires. Ask for one with **Register Product** > *Personal API
  Key*: describe this as a personal tool for yourself that collects ranked games with Volibear
  in top and shows aggregate build statistics, nothing public. Once it's approved, the key is
  on your app's page.

Each key has its own request budget, so two people with their own keys can crawl at the same
time without slowing each other down.

## Try the interface first (made-up data)

```
python -m cbl demo
python -m cbl serve --demo
```

## Collect Volibear games

```
python -m cbl crawl
```

At first it prints `waiting for the player checker...` while it checks ladder players; then
the Volibear games start coming in. Stop it any time with **Ctrl+C** and run it again to
continue. Check progress with:

```
python -m cbl status
```

It shows how many games with Volibear you have, per role and per server, and how many
Volibear players were found.

### Only top games

The crawler keeps only games with Volibear in top (`FOCUS_ROLE=top` in `.env`; `jungle`,
`mid`, `bot`, `support` or `all` also work). Riot's match lists can't be filtered by champion
or role, so it still downloads a game's summary to see who played what. When Volibear isn't
in top there (jungle Volibear, for example), it stops before the timeline (the other half of
the cost), so such a game costs 1 request instead of 2 and isn't stored. These games don't
count as hits for the player they came from, so players who play Volibear in other roles are
dropped like players who rarely play him. Games already stored without Volibear in top are
removed when the crawler starts, or right away with `python -m cbl prune` (see Disk space).

### Game limit

The crawler stops at 65,536 Volibear top games (2^16) in the 2 newest patches, the ones
the build uses: about what the recommendations need against any comp (`MAX_GAMES` in `.env`;
`0` for no limit). Games of the 3rd newest patch are still collected and kept, for
`build --patches 3` early in a new patch, but they don't count. The `All servers` line shows
how far along it is (`18,950 of 65,536 in patches 16.22 and 16.23 (28.9%)`), and
`python -m cbl status` shows the count too. The regions reserve a slot before downloading a
game, so together they stop at exactly the limit.

Once it's full, the crawler says so and stops, and starting it again does nothing until a
new patch is out. Then start it again: it asks Data Dragon which patch is out now, so the
limit counts the new patch and the one before it right away, even before any game of the
new patch is stored, and there's room again. A run that is going when the patch comes out
moves to it by itself within half an hour.

### Servers

The crawler collects games on all 15 servers at once: one crawler per world region (Europe,
Americas, Asia, SEA), each with its own match budget, and one player checker per server, each
with its own budget too. One server alone runs out: in the Azir version, after ~18,000 games
on EUW alone the hit rate fell to single digits and only 50-90 new games came in per hour.
With every server there are several times as many games to find and four match budgets
instead of one. The crawler spends each budget where the hit rate is best.

The first minutes on new servers are slower, while their checkers find the first Volibear
players. Each region prints its own line every minute, plus one line for all of them, for
example:

```
[22:41:03] Asia: stored 120 new (1,310 total) | last 10 min ~150/h (since start ~140/h) | hit rate 20% | ...
[22:41:05] All servers: stored 450 new, 18,950 of 65,536 in total (28.9%) | last 10 min ~520/h (since start ~480/h)
```

Lines that start with `[KR]`, `[NA]`... come from that server's player checker. Every 15
minutes there is also `Volibear top games by server (last 28 days): EUW 9,812, KR 2,140, ...`.

To crawl only some servers, set `PLATFORMS` in `.env`, with server names (`EUW, KR, NA`) or
world regions (`europe, asia`); `PLATFORMS=EUW` crawls only EUW. A server that refuses your
key is left out of the run with a message, and the others carry on.

Items, runes and patches are the same on every server, and only Plat+ games are used, so the
extra games go into the same stats as the EUW ones. Players on different servers play a bit
differently, but for matchups against less common champions the number of games is what
limits the recommendations.

### Ranks

The player checker and the crawler split their picks between tiers: Platinum 42%, Emerald
36%, Diamond 16%, Master+ 6%, so every Plat+ tier is covered instead of the big apex lists
taking over (Diamond and Master+ get a bit more than their share of Plat+ players, about 11%
and 2% in late 2026). Master, Grandmaster and Challenger are each one list, downloaded whole
when the crawler starts (every 3 days), so during a run you only see `ladder ... page N`
lines for Platinum, Emerald and Diamond, and fewer for Diamond because it is smaller.

### Pool status

Every 15 minutes the crawler prints a pool status, for example:

```
Pool status (EUW): 2.41% of the total matches pool have already been analyzed (80,300 of ~3,330,000 Plat+ ranked games from the last 28 days, 12,400 of them with Volibear in top; likely 2.19% to 2.69%)
  Volibear top games by rank (EUW): Plat 41%, Emerald 37%, Diamond 17%, Master+ 5% | all Plat+ games: Plat 47%, Emerald 37%, Diamond 13%, Master+ 3%
```

The pool is every Plat+ EUW ranked game of the last 28 days (only EUW is measured, so the
other servers don't take any extra requests for it). "Analyzed" means the crawler
downloaded the game and checked it for Volibear; games without him in top are skipped. The
percentage stays small on purpose, because the crawler only opens games that are likely to
have Volibear. Riot can't count games by rank, so the size of the pool is estimated from two
measurements:

- **players per rank**: the player checker counts every Plat+ ladder (it looks for the last
  page of each division);
- **games per day**: it reads the wins + losses of a random sample of ladder players, and
  again a day later.

It never uses the match requests, and the player checker only spends time on it while
Volibear players it found are already waiting for the crawler, so it doesn't slow the
crawler down. The first number appears after about a day (the second reading of the
sample); until then the line says what is still being measured. `python -m cbl status`
shows it too.

What share of *all* Volibear games you have can't be measured this way: the crawler skips
games it already has, so the games it downloads contain fewer Volibear games than average.
Only random games would show the true share, and those cost match requests.

### Leaving it running overnight

The crawler handles the usual night-time problems by itself:

- A download that arrives cut off or garbled is downloaded again (up to 5 times); if it
  still fails, only that game is skipped.
- If the internet drops (Wi-Fi, router restart), it waits and carries on when the connection
  is back. Riot server errors are retried for about 6 minutes.
- Anything unexpected is written to `data/crawler_errors.log` and the crawl carries on.
- On Windows it tells the PC not to fall asleep while it runs (like a video player does
  during a film). The screen still turns off after its usual time, which is fine: the
  crawler keeps going. When the crawler stops, sleep works as before. `KEEP_AWAKE=0` in
  `.env` turns this off.

What it can't prevent is something switching the PC off. Before you go to bed:

1. **Key:** a personal key needs nothing. With the dashboard's development key, create a new
   one and put it in `.env` (the crawler also warns you when the key might run out tonight).
2. **Laptop:** plug the charger in, and leave the lid open (or set *Control Panel > Power
   Options > Choose what closing the lid does* to *Do nothing* when plugged in).
3. **Windows Update:** if an update is waiting to restart the PC, Windows may do it at
   night. Install it and restart before you start, or use *Settings > Windows Update >
   Pause updates*.
4. Start `python -m cbl crawl` and check that it says `Keeping this PC from going to sleep`.
5. Leave the window open: minimizing it is fine, closing it stops the crawler. Don't choose
   *Sleep* or *Shut down*; you can turn the monitor off.

In the morning, if the status lines are still coming, it ran all night. Stop it with
**Ctrl+C**. If you see `unexpected error` lines, the details are in `data/crawler_errors.log`.

### Disk space

A game takes about 5 KB in the database, plus about 3 KB of build tables while it's in the
two patches the build uses: the 65,536 games of the limit are roughly 0.5 GB, and the 3rd
patch, kept without counting, up to about as much again. The rest of a big
database is mostly bookkeeping (players found and checked, games checked without Volibear)
and space that SQLite keeps after rows are deleted. `python -m cbl status` shows the size and
roughly what takes it.

The build only uses the newest patches, so the crawler removes games of older patches on
its own: it keeps the 3 newest patches in the database (the 2 the build uses, plus the 3rd for
`build --patches 3` early in a new patch) and removes games 4 or more patches old, as soon as
the first games of a new patch are in. It also removes games without Volibear in top
(`FOCUS_ROLE`). A removed game leaves only
its ID, so it's never downloaded again, and the pool status still counts it. Set
`KEEP_PATCHES` in `.env` to keep more patches, or `0` to keep them all.

SQLite reuses the space of removed games instead of shrinking the file, so the file stops
growing but doesn't get smaller. To make it smaller, stop the crawler and run:

```
python -m cbl prune
```

It removes games without Volibear in top and games 4 or more patches old right away (the 3
newest patches in the database stay; `--keep 2` would also remove the 3rd), clears IDs of
checked games older than the crawl window, and rewrites the file without the empty space. That takes a minute or two and needs
some free disk space while it runs. Run `python -m cbl build` afterwards so the stats match.

## Build the stats and open the app

```
python -m cbl build
python -m cbl serve
```

`build` trains the win-probability model and writes the Volibear stats (each role needs at
least 150 games; change it with `--min-games`). The build only starts to change with the
enemy team at around **15,000 Volibear top games**; before that the app tells you it's
showing the general Volibear build (see DESIGN.md for why). Run it again after collecting
more games, then refresh the page. You can keep the crawler running in another terminal
while you do this.

The app opens at http://localhost:8000 with Volibear already selected and top lane picked:
choose the 5 enemies and press **Optimize my build and runes for this game**.

- **On your phone (same Wi-Fi):** `python -m cbl serve --lan`, then open the address it prints.
- **Live updates:** during a game, turn on "Live updates from the game". The app reads the
  scoreboard from the game client on your PC (no key needed) and orders the threat tower itself.

## Commands

| Command | What it does |
|---|---|
| `python -m cbl crawl` | Collect Plat+ ranked games with Volibear in top on every server (`--hours 8`, `--max-matches 5000`) |
| `python -m cbl status` | Games stored, games with Volibear per role and per server, Volibear players found, pool status, disk space |
| `python -m cbl prune` | Remove games without Volibear in top and of old patches now, and shrink the database file (`--keep 3`; stop the crawler first) |
| `python -m cbl build` | Train the model and compute the Volibear stats (`--patches 2`, `--min-games 150`) |
| `python -m cbl serve` | Start the app (`--lan` for your phone, `--port 8000`) |
| `python -m cbl demo` | Create made-up Volibear games to try the interface |

Tests: `python -m unittest discover -s tests -t .`

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `RIOT_API_KEY` | | Your key from developer.riotgames.com |
| `FOCUS_CHAMPION` | 106 (Volibear) | Champion id to collect games for; `0` = all games, like the original |
| `FOCUS_ROLE` | top | Keep only games with that champion in this role: `top`, `jungle`, `mid`, `bot`, `support`, or `all` |
| `MAX_GAMES` | 65536 | Stop collecting at this many games with that champion (in that role) in the patches the build uses (`STATS_PATCHES`); `0` = no limit |
| `CRAWL_DAYS` | 28 | Only collect games from the last N days (about 2 patches) |
| `STATS_PATCHES` | 2 | Build stats from the N most recent patches |
| `KEEP_PATCHES` | 3 | Patches kept in the database; older ones are removed to save space (`0` = keep everything; never fewer than `STATS_PATCHES`) |
| `MIN_GAMES` | 150 | Games needed before a role gets stats |
| `PLATFORMS` | all | Servers to crawl: `all`, or names like `EUW, KR, NA` or regions like `europe, asia` |
| `PLATFORM` | `euw1` | Home server: the one the pool status measures |
| `LIVE_INSECURE_LOCALHOST` | 0 | Set to 1 only if the live connection to the game fails with a certificate error |

---

Comp Build Lab isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

Fonts: Big Shoulders Display and Atkinson Hyperlegible, SIL Open Font License (see `web/fonts/`).
