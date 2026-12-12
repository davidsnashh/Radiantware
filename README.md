<div align="center">

<h1><img src="assets/banner.svg" alt="Radiantware Valorant-TRN-MCP" width="100%"></h1>

An MCP server that lets an AI assistant read Valorant stats from
[tracker.gg](https://tracker.gg/valorant).

![version](https://img.shields.io/badge/version-1.1-ff5a66?style=flat-square)
![python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square)
![platform](https://img.shields.io/badge/platform-macOS-8b949e?style=flat-square)
![mcp](https://img.shields.io/badge/MCP-server-24292f?style=flat-square)

[What you can ask](#what-you-can-ask) · [What you get](#what-you-get) · [Quick start](#quick-start) · [Tools](#tools) · [How it works](#how-it-works) · [v1.1 patch notes](#v11-patch-notes) · [Reference](#reference)

</div>

> All statistics belong to **Tracker Network (TRN)**, who get full credit for them.

## What you can ask

Give your Riot ID once, then ask.

- "Which of my 5 most played teammates has the lowest KD on Split?"
- "Who has the highest ACS when I play with them on Ascent?"
- "Show me my win rate when playing with X vs without X."
- "Which of my 5 most played teammates dies first the most?"
- "Who on my team baits the most?"
- "Am I better on attack or defense on Lotus?"
- "How often do we win a round after getting the first kill?"
- "Walk me through round 12 of my last match."
- "Who have I played with the most in the last few months, and do I do better solo or in a five-stack?"
- "Is my K/D going up or down this month, and what was my best game ever?"
- "What share of players is my rank in the top of?"
- "Which agent should I pick on Bind this act?"
- "Who is better on Split this act, me or Friend#NA1?"
- "In my last match, how often was I killed by someone I wasn't facing?"
- "Go through my newest replay: which rounds did we lose after getting first blood?"
- "In that replay, in how many of my deaths did the enemy see me first?"

## What you get

- **20 tools** for your profile, agents, maps, weapons, matches, teammates,
  rank history and leaderboards, plus one for maps and four for replay files.
- **Round by round.** Every round of a match: who bought what, the plant and
  the defuse, and each kill in order.
- **Sight lines.** Who could see whom at each kill, from where everyone stood
  and looked, on each map's floor plan.
- **Replays.** Your own replay files, read round by round: kills, plants,
  ultimates, who was left alive on each side, and clutches. With vrfkit, where
  everyone stood and looked the whole match: who saw whom first, crosshair
  placement and movement.
- **Teammates.** Who you play with most, how they do, and your record with and
  without each of them.
- **Comparisons.** Who is better, on the same act and on one map if you ask,
  by weights you choose, with what every stat added to the score.
- **Rate limited.** One request at a time with a pause in between, and never
  more than 240 an hour.
- **Cached.** Results are kept on your computer. A finished match stays for 30
  days.
- **Freshness.** Every answer says whether it was fetched now or came from the
  cache, and warns when it may be out of date.
- **Local.** A small server and your own Chrome, on your own machine. No
  account and no API key.

## Quick start

From a Mac with nothing set up to asking Claude about your matches. It has
only been tested on macOS. Steps for Windows are [further down](#on-windows).

1. Install [uv](https://docs.astral.sh/uv/). It brings Python with it, and
   Claude Desktop uses it to install what the server needs:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Install [Google Chrome](https://www.google.com/chrome/) and
   [Claude Desktop](https://claude.ai/download), then open Claude Desktop and
   sign in.

3. Download the project and go into its folder:

   ```bash
   git clone https://github.com/davidsnashh/Radiantware.git
   cd Radiantware
   ```

   Without git, choose **Code**, then **Download ZIP** on the GitHub page,
   unzip it and open a terminal in the unzipped folder.

4. Pack the server into one file. Claude Desktop installs an extension from a
   single `.mcpb` file, which is a zip of the server's code plus
   `manifest.json`, the file that tells Claude Desktop how to start it. Make
   that file by running these two lines in the project folder:

   ```bash
   rm -f valorant-trn-stats.mcpb
   zip -rXD valorant-trn-stats.mcpb manifest.json pyproject.toml uv.lock README.md *.py cache scraper -x '*/__pycache__/*' '*.DS_Store'
   ```

   - The first line deletes an older `valorant-trn-stats.mcpb`, so that
     nothing stale stays in it. The first time there is nothing to delete.
   - The second line zips what the server needs: the manifest, the two files
     that list its Python packages, the code and this README. `cache` and
     `scraper` are code folders. Your settings (`.env`), the downloaded data
     (`.data`) and the tests are left out.
   - The part after `-x` skips leftover files that Python and macOS create.

   It prints one "adding" line per file. When it is done,
   `valorant-trn-stats.mcpb` is in the project folder.

5. Double-click `valorant-trn-stats.mcpb`, or run `open valorant-trn-stats.mcpb`.
   Claude Desktop shows an install screen. Click **Install** and give it a
   minute or two to fetch the Python packages.

6. Start a new chat and ask, for example: "My Riot ID is Name#TAG. What's my
   rank and K/D this act?" Allow the tool when Claude asks. The first answer
   is slower than the later ones, because Chrome has to start in the
   background.

It stays installed: from then on, open Claude Desktop and ask. After
updating or changing the code, repeat steps 4 and 5. More about the
bundle and about other MCP clients is under
[Other ways to run it](#other-ways-to-run-it).

### On Windows

These steps have not been tried on a Windows PC yet. They are the same six
steps, typed into PowerShell, with different commands for steps 1, 4 and 5.

1. Install [uv](https://docs.astral.sh/uv/):

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   Close PowerShell and open it again afterwards, so that it finds `uv`.

2. Install [Google Chrome](https://www.google.com/chrome/) and
   [Claude Desktop](https://claude.ai/download), then open Claude Desktop and
   sign in. Chrome has to be in its usual place: the search for a renamed
   copy only exists on a Mac.

3. Download the project and go into its folder:

   ```powershell
   git clone https://github.com/davidsnashh/Radiantware.git
   cd Radiantware
   ```

   Without git, choose **Code**, then **Download ZIP** on the GitHub page,
   unzip it and open PowerShell in the unzipped folder.

4. Pack the server into one file. Windows has no `zip` command, so Python
   does it, through uv:

   ```powershell
   uv run --no-project python -m zipfile -c valorant-trn-stats.mcpb manifest.json pyproject.toml uv.lock README.md (Get-ChildItem *.py -Name) cache scraper
   ```

   It writes the same `valorant-trn-stats.mcpb` into the project folder and
   replaces an older one. If the server has been run from this folder before,
   Python's leftover `__pycache__` folders go in as well, which does no harm.

5. Double-click `valorant-trn-stats.mcpb` in File Explorer, or run
   `start valorant-trn-stats.mcpb`. Claude Desktop shows an install screen.
   Click **Install** and give it a minute or two to fetch the Python packages.

6. Start a new chat and ask, as in step 6 above.

On Windows the data is kept in `.valorant-trn-mcp` in your user folder.

## Tools

| Tool | What it gives |
| --- | --- |
| **You** | |
| `get_player_overview` | Rank, peak rank, K/D, headshot %, ADR, ACS, win rate and more, for one act or all of them |
| `get_player_agents` | Stats for each agent and each role |
| `get_player_maps` | Stats for each map, split by attack and defense |
| `get_player_weapons` | Kills, deaths, headshot rate and kill distance for each weapon |
| `get_daily_stats` | Your numbers day by day |
| `get_stat_history` | One stat over about a month, and your ten best matches for it |
| **Your matches** | |
| `get_recent_matches` | Recent matches with your line and every teammate's |
| `get_match_details` | The full scoreboard of one match |
| `get_match_rounds` | One match round by round, with every kill in order |
| `get_sight_lines` | Who could see whom at each kill of a match, and each player's sight-line totals |
| `get_round_stats` | How rounds go over many matches: by side, after a plant, on pistol rounds, after the first kill, by buy |
| **Your teammates** | |
| `get_teammate_stats` | Your most played teammates, their stats, and your record with and without each |
| `get_top_teammates` | Tracker.gg's own list of who you play with most, and how you do solo or in a party |
| `get_premier_team` | A Premier team: standing, players, stages and recent matches |
| **Comparing players** | |
| `compare_players` | Who is better: two to ten players ranked on the same act, and on one map if asked, by a weighted score, with what each stat added |
| **The bigger picture** | |
| `get_rank_distribution` | How many players are in each rank, and which top percent a rank is |
| `get_leaderboard` | The ranked leaderboard of a region |
| `get_meta_insights` | Which agents and maps are strong across all tracked matches |
| `get_game_data` | Lists of agents, maps, weapons and acts |
| `get_map_info` | A map's size in meters, its sites and its callouts |
| `search_player` | Find a Riot ID from a name |
| **Replays** | |
| `list_local_replays` | The replay files in the replay folder, with each one's map, match and date |
| `analyze_replay` | One match from its replay file, round by round: kills, plants, defuses, explosions, ultimates, who was alive, clutches, sight lines, movement |
| `get_replay_sight_lines` | Each kill of a replay: sight lines, who saw whom first, where each was aiming |
| `get_utility_effectiveness` | What your abilities achieved in a match. Not built yet |

Every parameter is listed under [Using the tools](#using-the-tools). Replays
only exist on the computer of someone who played the match, and only part of
one can be read: see [Replays](#replays).

## How it works

Tracker.gg has no public Valorant API, and Riot's official API is not usable
for this. So the server drives a real browser session, reads the same
JSON the tracker.gg profile pages load, and exposes it as MCP tools with a
SQLite cache in front. The assistant combines the tools to answer your
question.

```mermaid
flowchart LR
    you(["You"]) -->|"a question"| assistant["AI assistant"]
    assistant -->|"tool calls"| server["Radiantware"]
    server --> cache[("Cache")]
    server -->|"slowly, one at a time"| chrome["Chrome on your computer"]
    chrome --> site["tracker.gg"]
```

Twenty new matches take about a minute the first time and come from the cache
after that.

## v1.1 patch notes

What changed since 1.0.0.

**New**

- `compare_players` answers "who is better?" for two to ten players. Everyone
  is compared on the same act, and on one map if you ask. The weights are ACS
  0.3, K/D 0.25, KAST 0.2, ADR 0.15 and win rate 0.1 unless you pass your own.
  The answer has a one-line summary, what each stat added to each score, who
  could not be ranked and why, and notes on small or uneven samples. See
  [Comparing players](#comparing-players).
- Three tools for replay files: `list_local_replays`, `analyze_replay` and
  `get_utility_effectiveness`. They read the `.vrf` files the game saves: the
  map, the match and the agents, then round by round every kill, plant,
  defuse, explosion and ultimate, how many were alive on each side after every
  kill, trades, multi-kills and clutches. With the match's scoreboard saved,
  every player is named. With vrfkit set up, where everyone stood and looked
  twenty times a second is read too: sight lines at every kill, who saw whom
  first, crosshair placement and how each player moved. What abilities hit
  cannot be read yet. Only files in your replay folder are used. See
  [Replays](#replays).
- `get_replay_sight_lines`: each kill of a replay with its sight lines, who saw
  whom first and where each player was aiming.
- `get_sight_lines`: who could see whom at each kill of any match, from where
  tracker.gg says everyone stood and looked, judged on the map's floor plan.
  See [Sight lines](#sight-lines).
- `get_map_info`: a map's size in meters, its floor area, sites and callouts.
- A Replay folder setting in Claude Desktop, or `TRN_REPLAY_DIR` elsewhere, and
  a vrfkit program setting, or `TRN_VRFKIT`.
- Two new dependencies, pyarrow and numpy, to read vrfkit's tables and judge
  sight lines quickly.

**Changed**

- Every answer says how fresh it is. It comes as `data` plus `meta`: fetched
  now or from the cache, when, and whether it is stale and why. A stale answer
  starts with a warning in plain words. See
  [How fresh an answer is](#how-fresh-an-answer-is).
- A "rate limited" answer from tracker.gg is no longer retried. Requests pause
  for five minutes instead, twice as long each time it happens again, up to an
  hour. Every copy of the server keeps to the pause, also after a restart.
- Copies of the server take strict turns. Claude Desktop runs two.
- Once tracker.gg turns a request down, the rest of that call comes from the
  cache, for scoreboards and for compared players.
- A request waits before it moves on to FlareSolverr, and does not move on at
  all during a rate-limit pause.
- Data more than a week past its refresh time is never served, and neither is
  data saved while the computer's clock was ahead.
- Lists of maps, agents and acts that cannot be refreshed mark the answer as
  stale.
- Paths in the settings may start with `~`.
- The server reports its version, 1.1.0.
- This README: Quick start for a clean machine, steps for Windows, and
  sections on freshness, comparisons and replays.

**Unchanged**

- The 18 tools of 1.0.0 take the same inputs. Their answers now come wrapped
  in `data` and `meta`.

**Tested**

- Over 1,300 offline tests, none of which can reach tracker.gg. The replay
  reader was also run on three real replays from patches 11.06, 12.05 and
  12.09. Version 1.1 has not been run against the live site yet, because
  tracker.gg was rate limiting the connection it was built on.

To update Claude Desktop, pack and install it again: steps 4 and 5 of
[Quick start](#quick-start).

## Reference

<a id="using-the-tools"></a>
<details>
<summary><b>Using the tools</b> &nbsp;·&nbsp; parameters, detailed answers, rounds, example calls</summary>

### Parameters and answers

| Tool | Returns |
| --- | --- |
| `get_player_overview(riot_id, playlist, season, include_career, detailed, force_refresh)` | Rank, peak rank, K/D, HS%, ADR, ACS, win rate, matches, KAST and more for one act, percentiles, and career totals |
| `get_player_agents(riot_id, playlist, season, agents, detailed, force_refresh)` | Per-agent stats with each agent's most played maps, plus totals per role |
| `get_player_maps(riot_id, playlist, season, maps, detailed, force_refresh)` | Per-map stats with attack/defense numbers and top agents |
| `get_player_weapons(riot_id, playlist, season, force_refresh)` | Per-weapon kills, deaths, headshot rate, damage and kill distance |
| `get_recent_matches(riot_id, limit, playlist, include_opponents, detailed, skip, map_name, agent, season, force_refresh)` | Match history with the player's line and every teammate's line |
| `get_match_details(match_id_or_url, detailed)` | Full scoreboard: both teams, all ten players |
| `get_match_rounds(match_id_or_url, rounds, riot_id, detailed)` | One match round by round: result, economy, plant and defuse, and every kill in order |
| `get_sight_lines(match_id_or_url, riot_id, rounds, force_refresh)` | For each kill: distance, both players' places, whether a wall stood between them, whether the victim faced the killer, and which of the victim's teammates had a line on the killer. Per player: kills on players facing them or facing away, deaths facing the killer or away, and average fight distance |
| `get_map_info(map_name)` | A map's playable size in meters, floor area, sites and callouts, or every map's size without a name |
| `get_round_stats(riot_id, map_name, agent, limit_matches, playlist)` | How rounds go for the player's team over recent matches: by side, after a plant, on pistol rounds, after the first kill, by buy |
| `get_teammate_stats(riot_id, map_name, agent, limit_matches, playlist, top, detailed)` | Teammates in the matches analysed, their stats, per-map breakdown, and your record with and without each |
| `get_top_teammates(riot_id, playlist)` | Tracker.gg's own list of the most played teammates over the last months, and the player's record by party size |
| `get_daily_stats(riot_id, playlist, days)` | Day-by-day matches, wins, K/D, ADR and placement |
| `get_stat_history(riot_id, stat, playlist)` | One stat day by day for about a month, and the ten best matches for it |
| `get_rank_distribution(region, season)` | Share of ranked players per rank, and which top percent each rank is |
| `get_leaderboard(region, season, start_rank, limit)` | The ranked leaderboard of a region |
| `get_meta_insights()` | Agent tier list, pick and win rates, and map numbers across all tracked matches |
| `get_premier_team(riot_id, roster_id, detailed)` | A Premier team: standing, players, stages and recent matches |
| `get_game_data(kind)` | Reference lists: agents, maps, weapons, acts, playlists |
| `search_player(query)` | Riot IDs matching a name |
| `compare_players(riot_ids, weights, playlist, act, map_name, min_games, force_refresh)` | A ranking by weighted score on one act, and one map if asked, with a breakdown per stat, the lead over the next player, and who could not be ranked and why |
| `list_local_replays(limit)` | Replay files in the replay folder, newest first, each with its match ID, map, length, date and game version |
| `analyze_replay(path, questions, rounds)` | A summary of the match with the map's size, each round's kills, trades, spike times and ultimates, who was alive on each side after every kill, clutches, each character's kills and deaths, sight-line totals, and with vrfkit how each player moved. Names need the match's scoreboard saved |
| `get_replay_sight_lines(path, riot_id, rounds)` | For each kill: distance, height, places, wall or smoke between them, whether the victim faced the killer, and with vrfkit how long each had the other in sight, who saw whom first and where each was aiming when the line opened. Per player totals, with crosshair placement |
| `get_utility_effectiveness(path)` | The match's summary, and what the utility analysis will answer once it is built |

Every tool returns a JSON object with the answer under `data` and a `meta`
block that says where it came from and how fresh it is (see below).
Percentages are on a 0-100 scale. `season`, and `act` in `compare_players`,
accept `current`, `all`, or an act such as `E26: A5`. The rank distribution and
the leaderboard are per act, so they take `current` or an act, not `all`.

### How fresh an answer is

Every answer carries a `meta` block:

| Field | Meaning |
| --- | --- |
| `source` | `live` when something was scraped for this answer, `cache` when all of it came from the cache, `local` for the replay tools, which read files on this computer every time |
| `cached_at`, `age_seconds` | When the oldest part of the data was scraped, and how long ago that is |
| `is_stale` | `true` when a scrape failed and older data was served in its place |
| `stale_reason` | `scrape_failed` for stale data, `within_ttl` for cached data that is still within its lifetime, `null` for live data |
| `ttl_remaining_seconds` | How long until the data is due for a refresh. `0` once it is past its lifetime |
| `warnings` | Anything that went wrong, in words. Missing when nothing did |
| `provider` | `tracker.gg`, or `this computer` for the replay tools |

Guarantees:

- A stale answer never looks like a fresh one. `is_stale` is `true`, and the
  answer starts with a warning line before the JSON, for example
  "⚠️ This data is from the cache and may be outdated (scraped 18 days ago).
  A fresh copy could not be fetched: ..." followed by the reason. The same
  line is the first entry of `warnings`. Its age is the age of the part that
  could not be refreshed, while `age_seconds` is that of the oldest part of
  the whole answer, so the two can differ.
- When the rest of an answer was fetched just now and only a part of it is
  stale, the line says "Part of this data".
- A refresh you asked for with `force_refresh` that fails is stale as well,
  even if the old copy was still within its lifetime.
- An answer put together from several pieces reports the oldest piece and the
  soonest refresh. Finished matches never change, and the lists of maps, agents
  and acts are only used to look up a name, so their age is left out of that
  as long as something else is part of the answer. When one of them could not
  be refreshed, the answer is stale all the same.
- A map, agent or act that is not on lists that could not be refreshed is
  reported with how old those lists are, since it may be new.
- Data that expired more than a week ago is never served, stale or not, and
  neither is data stored while the computer's clock was more than a minute
  ahead.
- When there is nothing in the cache to fall back on, the tool fails with the
  reason instead of answering.

### Comparing players

`compare_players` answers "who is better?" for two to ten players and shows the
working, so that it is clear why one player is above another.

- Everyone is compared on the same act: the one being played now, or the one
  named in `act` (`"E26: A4"`, or `"all"` for all acts together). With
  `map_name` only their matches on that map count. When the act being played
  has ended and tracker.gg lists no newer one yet, a note says so.
- For each weighted stat the best value among the players is worth 100 points.
  The others get their own value as a percentage of it. A stat's contribution
  is its weight times those points, and a score is the sum of the
  contributions, so 100 is the best at every weighted stat. Players with the
  same score share a rank.
- Without `weights` it uses ACS 0.3, K/D 0.25, KAST 0.2, ADR 0.15 and win rate
  0.1. The answer has the weights asked for (`weights_given`, the defaults when
  none were passed) and the weights as applied (`weights`), which add up to 1.
  Names such as `ACS`, `K/D ratio` or `Win %` are understood.
- These are refused before anything is fetched: a weight that is negative, not
  a number, or smaller than about a twenty-thousandth of the others, and
  `tracker_score` together with `map_name`, since tracker.gg keeps that score
  per act only.
- The numbers shown are the numbers used: points are rounded to two decimals
  and weights to four before anything is multiplied, so every contribution and
  score can be worked out again from the answer.
- `summary` says in a sentence or two who came first and why. Players less
  than two points apart are called too close to call.
- `ahead_of_next` splits a player's lead over the next one by stat. A negative
  number is a stat the next player is better at. The last player has none.
- Players who cannot be ranked are listed under `not_ranked` with a reason:
  `private_profile`, `not_found`, `unavailable` (tracker.gg could not be
  reached and nothing is cached), `rejected`, `no_games`, `too_few_games`
  (fewer than `min_games`, 5 unless set) or `missing_stats` (none of the
  weighted stats). The others are still compared. With fewer than two left,
  the call fails and says why for each player, and what might help.
- Once tracker.gg fails to answer for one player, the others come from the
  cache only, so that one outage does not cost a round of retries per player.
- A stat that one of the players has no value for is left out for everyone and
  listed under `left_out`, and the other weights are scaled up again.
- `notes` points out players with fewer than 20 matches, samples of very
  different size (one at least three times another that is under 50 matches),
  the players not ranked, and numbers that could not be refreshed. Each
  player's `freshness` says where their numbers came from and how old they
  are.

The points are relative to the players being compared. They say who is ahead
in this group and by how much, not how good anyone is in general.

### Headline numbers and the full sheet

Tracker.gg sends more than fits in a readable answer, so most tools
return the headline numbers by default and the full stat sheet with
`detailed=true`. Asking for detail costs no extra requests, only a longer
answer. Fields tracker.gg has no value for are left out.

| Tool | `detailed=true` adds |
| --- | --- |
| `get_player_overview`, `get_player_agents`, `get_player_maps` | The whole stat sheet: attack and defense blocks, clutches won and lost by size, multi-kills, trades, rounds survived, last deaths, entry success, plants, defuses, econ rating, ability casts, shots dealt and received by body part, flawless and thrifty rounds. Agents also get the name and casts of each ability, and every top map or top agent gets its K/D, ACS, ADR, HS% and KAST |
| `get_match_details` | Per player: attack and defense blocks, their rounds by buy type, kills per weapon, duels against each opponent and the parts of the performance score. For the match: a log of every round |
| `get_recent_matches` | The whole scoreboard line for the player and every teammate, for at most eight matches per call |
| `get_match_rounds` | Per kill: the assists, the distance, whether it was alternate fire and where both players stood on the minimap. Per plant and defuse: where it happened. Per round: the line of all ten players |
| `get_teammate_stats` | Per teammate: attack and defense blocks, rounds by buy type, kills per weapon, tracker.gg's match labels |

`get_match_details` and `get_teammate_stats` already include clutches,
multi-kills, trades, survival, economy and ability casts without it. A
detailed agent or map table is limited to the five most played unless you
name the rows you want (`agents=["Jett"]`, `maps=["Split"]`).

MCP clients reject or cut off long answers, so a list that would run
past roughly 18,000 tokens is shortened and a `note` in the answer says so
(in `list_local_replays`, an entry in `notes`).
For the match history the note gives the `skip` value that continues where
the answer stopped.

### Tracker.gg's own totals

Besides profiles and scoreboards, tracker.gg keeps totals of its own, and a
few tools read those directly. Each costs one request.

- `get_top_teammates`: the up to twenty most played teammates over tracker.gg's
  recent window (a few months, the answer says which days), with the record
  together and the teammate's own K/D and average placement in those matches,
  plus the player's record by party size. This covers hundreds of matches,
  where `get_teammate_stats` reads scoreboards one at a time but knows every
  stat. `get_teammate_stats` marks each teammate with `most_played_rank`,
  their place on this list.
- `get_daily_stats`: one line per day played.
- `get_stat_history`: one stat day by day for about the last month, and the
  ten best matches for it from any act, each with the value it reached.
  `stat="rank"` gives the rank history over about three months, which
  tracker.gg only keeps for Immortal and Radiant players. Its days are UTC
  days, while `get_daily_stats` goes by this computer's time zone, so the two
  can put an evening match on different dates.

`map_name`, `agent` and (for the history) `season` filter on tracker.gg's
side. So `get_teammate_stats(map_name="Split", limit_matches=30)` analyses the
last thirty matches on Split, not the Split matches among the last thirty.

The rest is not about one player: `get_rank_distribution` and
`get_leaderboard` per region and act, `get_meta_insights` for agents and maps
across all tracked matches, `get_premier_team` for a Premier roster, and
`get_game_data` for the reference lists.

### Round by round

Every scoreboard comes with the match's rounds, and the server keeps them:
who attacked, how the round ended, the spike plant and defuse, what each
player bought and did, and every kill with its time, weapon and position.

- `get_match_rounds` returns that for one match. Pass `riot_id` to follow one
  player through it, `rounds=[1, 13]` to look at particular rounds, and
  `detailed=true` for positions, assists and all ten players' lines.
- `get_round_stats` adds the rounds of many matches up into patterns: round
  win rate by side, with and without the spike planted and per site (on
  defense that is the retake rate), pistol rounds and the round after, rounds
  in which the team got or lost the first kill, both teams' buy, how rounds
  ended, and the player's own opening duels, fight timing and range.

A team's buy in a round is the type most of its five players were on. Kills
inside a team and suicides stay in the round log, since they happened, but
are not counted as kills anywhere else. A player who was not in the game for
a round is marked `away` in it and has no buy.

### Example tool calls

```jsonc
// Current rank, peak rank and headline stats, plus career totals
{"tool": "get_player_overview", "arguments": {"riot_id": "Player#NA1"}}

// Lifetime agent stats in unrated
{"tool": "get_player_agents", "arguments": {"riot_id": "Player#NA1", "playlist": "unrated", "season": "all"}}

// Last 20 competitive matches with teammates
{"tool": "get_recent_matches", "arguments": {"riot_id": "Player#NA1", "limit": 20}}

// One scoreboard, by URL or ID
{"tool": "get_match_details", "arguments": {"match_id_or_url": "https://tracker.gg/valorant/match/<match-id>"}}

// Most played teammates over 50 matches, with their numbers on Split
{"tool": "get_teammate_stats", "arguments": {"riot_id": "Player#NA1", "map_name": "Split", "limit_matches": 50}}

// The five most played teammates with attack/defense, buy-type and weapon breakdowns
{"tool": "get_teammate_stats", "arguments": {"riot_id": "Player#NA1", "top": 5, "detailed": true}}

// The full stat sheet for one agent, lifetime
{"tool": "get_player_agents", "arguments": {"riot_id": "Player#NA1", "season": "all", "agents": ["Jett"], "detailed": true}}

// Kills, headshot rate and kill distance per weapon
{"tool": "get_player_weapons", "arguments": {"riot_id": "Player#NA1"}}

// One match round by round, following one player
{"tool": "get_match_rounds", "arguments": {"match_id_or_url": "<match-id>", "riot_id": "Player#NA1"}}

// Rounds 1 and 13 with positions and all ten players
{"tool": "get_match_rounds", "arguments": {"match_id_or_url": "<match-id>", "rounds": [1, 13], "detailed": true}}

// Round patterns over the last 40 matches on Split
{"tool": "get_round_stats", "arguments": {"riot_id": "Player#NA1", "map_name": "Split", "limit_matches": 40}}

// The most played teammates of the last months, and the record by party size
{"tool": "get_top_teammates", "arguments": {"riot_id": "Player#NA1"}}

// Headshot rate day by day, and the ten best matches for it
{"tool": "get_stat_history", "arguments": {"riot_id": "Player#NA1", "stat": "hs_pct"}}

// The last ten matches on Jett on Ascent
{"tool": "get_recent_matches", "arguments": {"riot_id": "Player#NA1", "limit": 10, "agent": "Jett", "map_name": "Ascent"}}

// Which top percent each rank is in Europe
{"tool": "get_rank_distribution", "arguments": {"region": "eu"}}

// Find a tagline
{"tool": "search_player", "arguments": {"query": "Player"}}

// Rank three players with the default weights
{"tool": "compare_players", "arguments": {"riot_ids": ["Player#NA1", "Friend#NA1", "Rival#EUW"]}}

// The same, counting only duels and headshots
{"tool": "compare_players", "arguments": {"riot_ids": ["Player#NA1", "Friend#NA1"], "weights": {"kd": 2, "hs_pct": 1}}}

// Two players on Split over all acts, counting anyone with ten matches there
{"tool": "compare_players", "arguments": {"riot_ids": ["Player#NA1", "Friend#NA1"], "map_name": "Split", "act": "all", "min_games": 10}}
```

Riot IDs are accepted as `Name#TAG`, with stray spaces, URL-encoded
(`Name%23TAG`), or as a full tracker.gg profile URL.

For the Split question above, `get_teammate_stats` with `map_name="Split"`
analyses the most recent matches on Split, and every teammate in them carries
`most_played_rank`, their place among the player's most played teammates of
the last months. The answer is the lowest `kd` among those ranked 1 to 5.

For "who dies first the most", compare `first_death_rate`: the percentage of
rounds played together in which that teammate was the first of all ten players
to die. `team_first_death_rate` counts being the first of their own team to
die instead. Compare teammates by rates and averages rather than totals, since
they played different numbers of games with you.

</details>

<a id="stat-names"></a>
<details>
<summary><b>Stat names</b> &nbsp;·&nbsp; what every number means</summary>

The same names are used in every tool.

| Name | Meaning |
| --- | --- |
| `acs`, `adr` | Combat score and damage per round |
| `kast` | Share of rounds with a kill, assist, survival or trade |
| `damage_delta_per_round` | Damage dealt minus damage taken, per round |
| `first_kills`, `first_deaths` | Rounds in which the player got the first kill, or was the first of all ten to die |
| `team_first_deaths` | Rounds in which the player was the first of their own team to die |
| `entry_success_rate` | First kills as a share of the rounds the player opened, either way |
| `rounds`, `rounds_survived`, `last_deaths` | Rounds played, rounds survived, and rounds in which the player was the last one to die |
| `deaths_traded`, `trade_kills` | Deaths a teammate avenged, and kills that avenged a teammate |
| `clutches`, `clutches_lost`, `clutches_by_size` | Rounds won or lost as the last one alive, and wins by the number of opponents left (`1v1` to `1v5`) |
| `multi_kills` | Rounds with three or more kills |
| `double_kills`, `triple_kills`, `quadra_kills` | Rounds with exactly two, three and four kills |
| `aces` | Rounds with five kills on a scoreboard. On profile rows it is tracker.gg's own ace count, which can be lower than its five-kill rounds |
| `shots_dealt`, `shots_received` | Hits by body part (`head`, `body`, `leg`). `hs_pct` is the head share of the hits dealt |
| `econ_rating` | Damage per 1000 credits spent |
| `avg_loadout_value`, `credits_spent` | Average worth of the loadout per round, and credits spent in the match |
| `ability_casts` | Ability uses by slot: `c`, `q`, `e` and `x` |
| `tracker_score` | Tracker.gg's rating out of 1000 |
| `performance_score`, `performance_rank` | Tracker.gg's performance number for a match and the position among the ten players by it |
| `performance_grade`, `performance_parts` | Tracker.gg's grade for that number (pass, merit or distinction) and the parts it is made of |
| `avg_placement` | The average `performance_rank` over a set of matches, 1 being best |
| `duels` | Per opponent in a match: kills, deaths and damage both ways |
| `attack`, `defense` | The player's numbers on one side |
| `buys`, `buy` | The player's rounds by tracker.gg's buy type. `pistol` is the first round of a half. Otherwise it goes by credits spent in the round: `eco` up to 1000, `semi` up to 3850, `full` from 3900 |
| `killer_at`, `victim_at` | Minimap positions as `[x, y]`, each from 0 at the top left to 1 |
| `first_kill_rate`, `first_death_rate`, `team_first_death_rate`, `survival_rate` | In teammate stats: the count as a percentage of the rounds played together |
| `deaths_traded_rate`, `clutch_win_rate` | In teammate stats: the share of deaths that a teammate avenged, and the share of clutch situations won |

</details>

<a id="other-ways-to-run-it"></a>
<details>
<summary><b>Other ways to run it</b> &nbsp;·&nbsp; from source, other MCP clients, the Claude Desktop bundle</summary>

### Requirements

- Python 3.11 or newer
- Google Chrome, or the Chromium build that patchright can download
- [uv](https://docs.astral.sh/uv/) or pip
- Node.js, only for the MCP Inspector (`mcp dev`)

### Installation

```bash
# with uv
uv sync

# or with pip
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

The server uses your installed Google Chrome by default. On a Mac that
includes a copy in your own Applications folder and one that Finder named
"Google Chrome 2". Without Chrome, install the bundled Chromium, which is
picked up automatically:

```bash
uv run patchright install chromium
```

If Chrome lives somewhere else, set `TRN_BROWSER_EXECUTABLE` to the binary's
full path.

### Running

```bash
# MCP Inspector, for trying the tools by hand
uv run mcp dev server.py

# stdio (what desktop clients use)
uv run server.py

# streamable HTTP on http://127.0.0.1:8000/mcp
uv run server.py --transport streamable-http --port 8000
```

### Connecting an MCP client

Clients that are configured through an `mcpServers` JSON block take:

```json
{
  "mcpServers": {
    "valorant-trn-stats": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/this/project", "run", "server.py"]
    }
  }
}
```

Clients that register servers on the command line take the same command:
`uv --directory /absolute/path/to/this/project run server.py`.

Several copies of the server can run at the same time, which is what happens
when a client starts one copy per window. Copies that use the same data folder
act like one visitor: they share the cache, make one request at a time between
them and count against the same hourly budget. Each copy that has a browser
open at that moment uses a browser profile of its own, up to three. Copies
with different data folders know nothing of each other.

### Claude Desktop bundle

`manifest.json` describes the server as a Claude Desktop extension.
[Quick start](#quick-start) has the command that packs it into one file and
the steps to install it.

Claude Desktop installs the dependencies itself with uv, so the file holds
only the source. It is a copy: after changing the code, pack and install it
again.

- Settings do not come from `.env`. The Chrome path, whether the browser
  window is hidden and the folder with replay files are set in the extension's
  settings in Claude Desktop. All three can be left as they are.
- Data goes to `~/.valorant-trn-mcp` instead of `.data`, so it survives
  installing a newer bundle.
- Claude Desktop starts two copies of the server. They share that folder, so
  they take turns and count as one visitor.
- The official packer, `npx @anthropic-ai/mcpb pack . valorant-trn-stats.mcpb`,
  can be used instead. `.mcpbignore` keeps local data and the virtual
  environment out of its output.
- The bundle is for your own machine. Do not share it.

</details>

<a id="settings"></a>
<details>
<summary><b>Settings</b> &nbsp;·&nbsp; every option and its default</summary>

Copy `.env.example` to `.env`. Everything is optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRN_HEADLESS` | `true` | Run the browser without a window |
| `TRN_BROWSER_CHANNEL` | `chrome` | `chrome`, `msedge` or `chromium` (bundled). Chromium is the automatic fallback |
| `TRN_BROWSER_EXECUTABLE` | | Full path to a Chrome binary |
| `TRN_USER_AGENT` | | Override the user agent. Leave empty |
| `TRN_BROWSER_IDLE_SECONDS` | `120` | Close the browser after this long without requests. `0` keeps it open |
| `TRN_MIN_DELAY` / `TRN_MAX_DELAY` | `1.5` / `4.0` | Random pause between requests, in seconds |
| `TRN_MAX_CONCURRENT_SCRAPES` | `1` | Requests in flight at once, `1` or `2`. Keep it at `1` |
| `TRN_MAX_REQUESTS_PER_HOUR` | `240` | Hourly request cap, shared by the copies that use one data folder. `0` disables it |
| `TRN_MAX_RETRIES` | `2` | Retries for transient failures, `0` to `3`, with exponential backoff |
| `TRN_BACKOFF_BASE` | `2.0` | First backoff delay, in seconds |
| `TRN_REQUEST_TIMEOUT` | `30` | Seconds to wait for one response |
| `TRN_CHALLENGE_TIMEOUT` | `30` | Seconds to wait for a Cloudflare challenge to clear |
| `TRN_CACHE_TTL_OVERVIEW` | `2700` | Profile and overview stats, stat history, Premier teams |
| `TRN_CACHE_TTL_AGENTS` / `TRN_CACHE_TTL_MAPS` | `5400` | Agent, role and weapon tables / map table |
| `TRN_CACHE_TTL_MATCHES` | `1200` | Match history list, top teammates and daily stats |
| `TRN_CACHE_TTL_CAREER` | `21600` | All-act totals, rank distribution, insights |
| `TRN_CACHE_TTL_SEARCH` | `3600` | Search results, leaderboards |
| `TRN_CACHE_TTL_MATCH_DETAILS` | `2592000` | Scoreboards (finished matches never change) |
| `FLARESOLVERR_URL` | | FlareSolverr endpoint, used as a fallback |
| `TRN_BACKEND` | `playwright` | Set to `flaresolverr` to make it the primary |
| `TRN_FLARESOLVERR_TIMEOUT_MS` | `60000` | FlareSolverr challenge timeout |
| `TRN_DATA_DIR` | `.data` | SQLite cache, browser profiles and the pacing shared between copies |
| `TRN_REPLAY_DIR` | | Folder with replay files for the replay tools, for example `~/replays`. Only files in it are read. Empty means the game's own folder, which only exists on Windows |
| `TRN_VRFKIT` | | The vrfkit program, for where players were and looked in a replay. Empty means one on the PATH, or one built into `.tools/vrfkit` in the project. See [Replays](#replays) |
| `TRN_LOG_LEVEL` | `INFO` | Logs go to stderr |
| `MCP_TRANSPORT` / `MCP_HOST` / `MCP_PORT` | `stdio` / `127.0.0.1` / `8000` | Transport defaults |

</details>

<a id="under-the-hood"></a>
<details>
<summary><b>Under the hood</b> &nbsp;·&nbsp; Cloudflare, rate limiting, caching, private profiles</summary>

### Cloudflare

Tracker.gg sits behind Cloudflare. What was observed while building this:

- Plain HTTP clients get a 403 challenge page.
- Navigating a browser straight to a data endpoint is challenged too.
- The same endpoint answers normally when the request is made by a page on
  tracker.gg in a real Chrome session, which is what the site itself does.

So the server opens one small document on tracker.gg in a persistent Chrome
profile and issues `fetch()` calls from it. No profile page is ever rendered,
which also means no ads or analytics are loaded on your behalf.

Browser automation goes through [patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright-python),
a Playwright build without the usual automation fingerprints (plain
Playwright is used if patchright is not installed). Headless Chrome is only
challenged because its user agent says `HeadlessChrome`, so the server reads
the real user agent once and relaunches with that word removed.

If a challenge appears anyway, the server loads a normal tracker.gg page and
waits up to `TRN_CHALLENGE_TIMEOUT` for it to clear. If it does not:

1. FlareSolverr is tried when `FLARESOLVERR_URL` is set.
2. Otherwise the tool fails with a message that says what happened.

A block is never retried. The blocked backend is left alone for five minutes,
during which calls fail fast (or go straight to the fallback) instead of
knocking again. Setting `TRN_HEADLESS=false` shows the browser, which passes
more often and lets you solve a challenge by hand. The clearance is stored in
the profile under `TRN_DATA_DIR`.

### FlareSolverr (optional)

```bash
docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest
```

```env
FLARESOLVERR_URL=http://localhost:8191
```

Any proxy that speaks the FlareSolverr `/v1` API works. It is slower than the
built-in browser (about ten seconds for the first request) and is only used
when the browser is blocked or unavailable, unless `TRN_BACKEND=flaresolverr`.

### Rate limiting

The scraper is slow on purpose:

- one request at a time, also between copies that share a data folder. The
  copies take turns: one that has just made a request steps back while another
  is waiting, so two or three copies go strictly in turn, and none can keep
  the others out
- a random 1.5 to 4 second pause after every request, also before a request
  moves on to FlareSolverr after the browser was blocked
- at most 240 requests per hour, counted across those copies
- two retries with exponential backoff for timeouts and server errors, and no
  retry at all after a Cloudflare block
- when tracker.gg answers that it is rate limiting, nothing is requested for
  five minutes, and for twice as long each time it says so again, up to an
  hour. The pause is kept in the data folder, so every copy that shares the
  folder holds back and a restart does not forget it. That includes a request
  that was waiting for its turn, or about to move on to FlareSolverr, when the
  pause began. Until then the tools answer from the cache, marked as stale
- tool calls that overlap share one scrape instead of each making their own

With `TRN_MAX_CONCURRENT_SCRAPES=2` a request may start while another is still
under way: the pause then runs from the latest start or end of a request, and
copies stop waiting for each other's requests to end. The browser handles one
request at a time either way, so there is nothing to gain from it.

Approximate cost of a call on a cold cache:

| Call | Requests |
| --- | --- |
| `get_player_overview` | 1, plus 1 for career totals |
| `get_player_agents` | 0 after an overview, otherwise 1 to 2 |
| `get_player_maps`, `get_player_weapons` | 1 after an overview, otherwise 2. The second of the two is free |
| `get_recent_matches`, `get_round_stats` | 1 per 20 matches, plus 1 per match not seen before |
| `get_teammate_stats` | The same, plus 1 for the most-played list it shares with `get_top_teammates` |
| `get_match_details`, `get_match_rounds`, `get_sight_lines`, `search_player` | 1 |
| `get_top_teammates`, `get_daily_stats` | 1 for the two together |
| `get_stat_history`, `get_leaderboard`, `get_rank_distribution` | 1 |
| `get_meta_insights` | 2 |
| `get_premier_team` | 1, plus 1 to look the team up from a player |
| `compare_players` | 1 per player, or 2 for all acts, another act, another playlist or one map. Once a request fails, the other players come from the cache only |
| The replay tools, `get_map_info` | 0. They only look at files on this computer and the saved cache |
| `get_game_data`, and the first comparison or the first use of a map, agent or act filter | 1, then nothing for a week. They are fetched again sooner when the act ends or a name is not on them |

Scoreboards cost the most. Twenty new matches take about a minute, after which
they are served from the cache for 30 days. If your MCP client gives up on a
long call, run it again: everything fetched so far has been kept. Once
tracker.gg turns one scoreboard down, the rest of that call is answered from
the cache only.

### Caching

Results live in `TRN_DATA_DIR/cache.sqlite3`, keyed by tool, Riot ID and
parameters, each with its own TTL. One scrape fills the cache for related
tools (the profile response also feeds the agent table, for example). When
tracker.gg cannot be reached, an entry that has expired is served instead of
an error, for up to a week after it expired, and the answer is marked as stale
(see [How fresh an answer is](#how-fresh-an-answer-is)). Pass
`force_refresh=true` to bypass the cache, and delete the file to clear it.

### Private and missing profiles

- An unknown Riot ID fails with "Tracker.gg could not find Name#TAG".
- A private profile fails with a message explaining that its owner has to sign
  in at tracker.gg and make it public. The server recognises this the same way
  the site's own frontend does (HTTP 451 or 403, or an error code containing
  `Private`).

Players with private profiles still appear in the scoreboards of public
players, so teammate analysis covers them.

</details>

<a id="replays"></a>
<details>
<summary><b>Replays</b> &nbsp;·&nbsp; local only, with positions from vrfkit</summary>

Four tools work with the replay files the game saves: `list_local_replays`,
`analyze_replay`, `get_replay_sight_lines` and `get_utility_effectiveness`.

**Replays are local only.** A replay exists on the computer of a player who
was in the match and downloaded it in the game, and nowhere else. This server
cannot fetch a replay, and there is no way to get another player's replays
through it. Tracker.gg does not have them either.

**What is read.** A replay is a `.vrf` file named after its match. It is an
Unreal Engine network replay that the game server recorded, and two parts of
it are stored plainly:

- The header: the map, the game version, when the match was recorded, how long
  it ran, its match ID and the agent each player picked.
- The timeline the server wrote: when each round started, every kill with its
  killer and victim, each ultimate, and spike plants, defuses and explosions.

`analyze_replay` turns these into:

- a summary: map and its size in meters, match ID, length, date, game
  version, agents and score
- each round: when it started and how long it ran, its kills in order with the
  deaths a teammate traded within 5 seconds, multi-kills, when the spike was
  planted, defused or went off, how many used their ultimate, and the side
  switch
- the state of each round: how many were alive on each side after every kill,
  first blood, the clutch if there was one, who won and how, and with the
  scoreboard the attackers and each team's buy
- each character's kills, deaths, first kills and deaths, trades, multi-kills,
  aces and the rounds in which they used their ultimate
- each player's sight-line totals, once the scoreboard is saved or vrfkit is
  set up

`list_local_replays` takes a quick look into each file for its map, match ID,
length and date.

**Names and sight lines.** A replay numbers the players' characters but does
not name them. When the match's scoreboard is saved, which
`get_match_details` with the replay's match ID does, the replay tools line up
the replay's kills with the scoreboard's, round by round, and so know who each
character is. Kills and characters then get Riot IDs, agents and teams, and
rounds get their winner. Without the scoreboard the two teams are worked out
from who killed whom. The replay tools never fetch anything themselves.

Each kill in `analyze_replay` gets its distance and whether the victim faced
the killer. `get_replay_sight_lines` gives each kill's sight lines in full:
where both players stood (the map's callouts, such as "A Main"), whether a wall
stood between them, and with vrfkit who saw whom first. Without vrfkit they
come from the scoreboard's positions. See [Sight lines](#sight-lines).

**With vrfkit.** The rest of a replay is network data, compressed with Oodle
and scrambled in a way that changes with every patch. vrfkit, an open-source
reader, decodes it, and the replay tools use it when it is set up. It adds:

- where every player stood and looked, twenty times a second
- sight lines at every kill from the replay itself, with smokes blocking them
  while they are up
- for each kill, how long each player had the other in sight, who saw whom
  first, and how many degrees each one's view was from the other when the line
  between them opened: crosshair placement
- how far and fast each player moved, where they spent their time, and where
  everyone was when the spike went down
- each character's agent, without the scoreboard

Setting it up on this Mac takes Rust (`rustup`) and about two minutes:

```bash
git clone --depth 1 --branch v0.7.0 https://github.com/yakisoba0728/vrfkit.git .tools/vrfkit
cd .tools/vrfkit && cargo build --release --locked
```

The server finds it in `.tools/vrfkit` by itself. For Claude Desktop, choose
`.tools/vrfkit/target/release/vrfkit` as the vrfkit program in the extension's
settings, since the installed bundle is a copy without `.tools`. On Windows,
vrfkit's release page has a ready-made `vrfkit.exe`. The first look at a
replay takes a second or two; vrfkit's tables are then kept in the data
folder (`replay-exports`, about 40 MB each, the six most recent), so later
looks are quick. Without vrfkit everything else still works, and `"vrfkit"`
in an answer says why it was not used.

**What is not read.** What abilities hit, so `get_utility_effectiveness` gives
the match's summary and what it will answer once that part is built.

What else to know:

- A part of a file that cannot be read, such as the end of a download that was
  cut off, is named in `problems`, and reading goes on with the rest. A round
  start that could not be read is named too, and the other rounds keep their
  numbers. A file that cannot be read at all (not a VALORANT replay, a version
  of the format this reader does not know, or damaged at its start) gets
  status `unreadable`, with the match ID from its name if it has one.
- The server writes some ultimates into the timeline more than once, so a
  round's `ultimates` counts players, not events.
- The timeline has no revives, so after a Sage or Clove revive a side has one
  more player alive than `round_state` counts.
- The game plays a replay only on the patch it was recorded on, and clears old
  ones out of its folder after a while. Reading one here does not depend on the
  patch. To keep replays, copy them to a folder of your own and choose that as
  the Replay folder.
- Only files in the replay folder are used. That is the folder chosen as
  Replay folder in the extension's settings in Claude Desktop, or
  `TRN_REPLAY_DIR`, or else the game's own folder,
  `%LOCALAPPDATA%\VALORANT\Saved\Demos`, which only exists on Windows, the one
  system the game runs on.
- A replay is named by its file name or its path. A name or a relative path
  counts from the replay folder. Spaces, quotes (also curly ones and
  backticks) and invisible marks around a pasted path are ignored. Files
  ending in `.vrf` count as replays.
- A path that is not in the replay folder as it is written is refused before
  anything is looked at. One that gets out of the folder through a link is
  refused too. A link to another file in the folder works, and so does a
  path written in other capitals on a disk that ignores them.
- Network paths are refused without being looked at, because looking would
  send your login to that computer: `\\server\share`, `\\?\UNC\...`, and on
  Windows a drive letter mapped to a share. So are device paths such as
  `\\.\C:\..\UNC\...`, which Windows turns into a network path. That goes
  for a replay folder on another computer, and for links that lead to one. On
  Windows a path is checked the way Windows reads it, with `..` and trailing
  dots taken out first.
- Links that go round in a circle, or on through more than eight others, are
  not followed, and a path longer than 4096 characters is refused.
- `list_local_replays` lists the newest 50 (`limit` goes up to 500, cut to what
  fits in one answer), and says how many there are and what was left out.

How it fits together, in `scraper/`:

| Part | What it does |
| --- | --- |
| `vrf.py` | Reads a `.vrf` file: its info section, its header and its timeline. The network data is left to vrfkit |
| `vrfkit.py` | Runs vrfkit on a replay, keeps its tables, and reads from them where everyone stood and looked, whose character is whose, and the smokes |
| `ReplayParser` in `replay.py` | Turns a replay file into the match as a list of events. `parser` is the `.vrf` reader, and a fuller one can take its place |
| `ReplayAnalyzer` in `replay_analyses.py` | Answers one kind of question from a replay that has been read: `summary`, `rounds`, `round_state`, `line_of_sight` and `movement` exist |
| `replay_movement.py` | Who saw whom first before each kill, where each was aiming, and how each player moved, from vrfkit's positions |
| `utility` (planned) | How many flashes blinded an enemy, how many stuns led to a kill, how long smokes covered what they should |

Until then, `get_match_rounds` and `get_round_stats` give the round-by-round
data that tracker.gg keeps for a match.

The layout of `.vrf` files comes from two open-source readers that worked it
out across more than a thousand replays: vrfkit (Apache-2.0) and
ValorantReplayParser (MIT). The reader here is written separately and copies
no code from them. vrfkit also decodes the network data, and the replay tools
run it as a separate program when it is set up.

</details>

<a id="sight-lines"></a>
<details>
<summary><b>Sight lines</b> &nbsp;·&nbsp; who could see whom, on the floor plan</summary>

At every kill, plant and defuse tracker.gg records where each living player
stood and which way they looked. `get_sight_lines` uses that to tell, for each
kill, whether a wall stood between killer and victim, whether the victim faced
the killer, and which of the victim's teammates had a line on the killer at
that moment. It adds it up per player: kills on players facing them or facing
away, deaths facing the killer or away, deaths with a teammate watching the
killer, kills through walls and how far they fought from.

For a replay, `get_replay_sight_lines` and `analyze_replay` do the same. With
vrfkit they use the replay's own positions, twenty a second, so they also
tell who saw whom first before each kill, how long each had the other in
sight, and where each was aiming when the line between them opened.
`median_aim_off_deg` per player sums that up as crosshair placement. Smokes
block a line while they are up, as circles of about 4 m (3.4 m for Jett's).

How it is judged:

- **Flat.** Sight lines are drawn on the minimap's floor plan. A wall is any
  part the minimap does not draw as floor, one pixel thick or more, about 14 cm
  each, and every pixel along a line is checked, except the wall pixels a
  player stands in at either end. Heights are not known: a ledge and the floor
  under it count as one, and boxes, smokes and doors never block a line.
- **In view** means within VALORANT's field of view of 103 degrees across,
  centred on where the player looked.
- **Snapshots.** tracker.gg's positions exist at the moment of each kill, plant
  and defuse only, so with them "who saw whom first" cannot be told. vrfkit's
  can.
- A team kill is marked `team_kill` and left out of the totals, as on
  scoreboards.
- **Checked against the data.** If fewer than nine in ten of a match's
  positions fall on the drawn floor, the drawing and the positions do not line
  up, and walls are left out (`walls_judged` is false).
- A scoreboard saved before positions were kept has none: `force_refresh=true`
  fetches it again, which costs one request.

The floor plans, callouts and sizes come from valorant-api.com and are kept in
`scraper/maps.json`, so nothing is fetched to use them.
`uv run python tools/build_map_data.py` writes the file again, for example
after a new map. On Breeze, Pearl and Sunset some callouts fall off the drawn
floor, so places there can be named after the wrong callout.

</details>

<a id="limitations"></a>
<details>
<summary><b>Limitations</b> &nbsp;·&nbsp; what it cannot do</summary>

- Rank rating (RR) is only available for Immortal and Radiant players.
  Tracker.gg does not have it for lower ranks.
- On scoreboards tracker.gg divides its per-round defense numbers by the
  wrong round count, so the server rebuilds the per-side ACS, ADR, round win
  rate and damage delta from the round data. A scoreboard that comes without
  round data has no such numbers, nor buy types, weapon kills or round log.
- Act and career totals are tracker.gg's own aggregates and can be a few off
  their breakdowns (clutches by size, kills per side).
- Kill distances assume the game's units are centimetres.
- Positions in `get_match_rounds` are minimap coordinates. `get_sight_lines`
  and `analyze_replay` name places after the nearest of the map's callouts,
  which is close but not exact: a callout is a point, not the area around it.
- Sight lines are judged flat on the minimap's floor plan, at the moment of
  each kill: heights, boxes, smokes and doors are not taken into account.
- The spending limits behind the buy types are not published. The ones used
  here reproduce tracker.gg's own counts on every match tested.
- Modes without rounds, such as deathmatch, have no round data.
- Tracker.gg's own totals reach back a few months, not to the start of an act,
  and list at most twenty teammates. They cannot be narrowed to an act or a map.
- `get_meta_insights` is one set of numbers for everyone. Tracker.gg's rank and
  map filters for it did not respond to anything tried.
- Rank history exists for Immortal and Radiant players only.
- Premier schedules and Premier leaderboards did not answer without more
  parameters than could be found, so only teams are covered.
- Personal details tracker.gg shows next to stats (country, linked social
  accounts, site membership) are left out.
- A stored match takes about 150 KB in the cache, with its rounds and where
  everyone stood at each kill.
- MVPs, trade kills, thrifty rounds, the tracker score and damage taken per
  weapon exist per act only, so all-act results leave them out.
- Tracker.gg has no kills per ability. Kills made with an ability show up in
  `weapon_kills` on scoreboards and in the weapon table.
- Buy-type rows are tracker.gg's own and count a kill on a teammate as a
  kill, unlike every other number here. They also carry no headshot rate.
- "Current" means the act tracker.gg shows by default for that player. In
  `compare_players` it is the act being played now, the same for everyone.
- Private-profile handling could not be exercised against a real private
  profile, since none turned up during testing.
- Console playlists are passed through but untested.
- Tracker.gg changes its site from time to time. If parsing breaks, the
  response shapes are all handled in `scraper/parsers.py`.

Last verified against tracker.gg on 19 November 2026.

</details>

<a id="for-developers"></a>
<details>
<summary><b>For developers</b> &nbsp;·&nbsp; project layout and tests</summary>

### Project layout

```
server.py              MCP server and tools
analysis.py            Teammate, round and comparison numbers
models.py              Pydantic models for scraped data
config.py              Settings (environment / .env)
manifest.json          Claude Desktop bundle description
scraper/
  trn.py               Browser session, FlareSolverr client, pacing, retries
  locks.py             File locks shared between copies of the server
  replay.py            Replay files: finding and checking them, and reading them
  replay_analyses.py   What the replay tools tell: rounds, round state, sight lines
  vrf.py               Reading VALORANT's .vrf replay files
  vrfkit.py            Running vrfkit and reading its tables
  replay_movement.py   Sight before each kill, and movement, from vrfkit's positions
  maps.py, maps.json   Each map's floor plan, size in meters and callouts
  sight.py             Sight lines on a map's floor plan
  sightlines.py        Sight lines at each kill of a match
  parsers.py           Tracker.gg JSON (or HTML-wrapped JSON) to models
  utils.py             Riot ID parsing, playlist names, URL building
  exceptions.py        Error types
cache/
  sqlite_cache.py      SQLite cache with per-entry TTLs
tests/                 Offline tests on made-up sample data
tools/
  build_map_data.py    Writes scraper/maps.json from valorant-api.com
assets/                The banner at the top of this page
```

### Tests

```bash
uv run --with pytest pytest
```

The tests are offline. They run on made-up sample data and never contact
tracker.gg.

</details>

## Disclaimer

This is an unofficial personal tool. It is not affiliated with, endorsed by or
supported by Tracker Network or Riot Games. Tracker.gg's terms of service and
`robots.txt` do not allow automated collection of profile and match pages in
general. This project relies on a personal-use permission from Tracker
Network's owner and is kept to low volumes. Do not raise the rate
limits, do not run it for other people, and stop using it if that permission
is withdrawn.

Valorant is a trademark of Riot Games, Inc.
