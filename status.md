# Status

Last updated: 2 December 2026

## Summary

The server is at version 1.1. It has 20 tools that read tracker.gg, 1 for maps and 4 for replay files. The replay tools read VALORANT's .vrf files: the match, and round by round every kill, plant, defuse, explosion and ultimate, who was alive on each side, and clutches. With a match's scoreboard saved, every player in a replay is named. With vrfkit, which is built on this Mac, they also read where everyone stood and looked twenty times a second: sight lines at every kill, who saw whom first, crosshair placement and movement. A new tool says who could see whom at each kill of any match. The 18 tools of version 1.0.0 were run against the live tracker.gg site and returned real data. What 1.1 added could only be tested without the live site, because tracker.gg was rate limiting this connection; the replay reader was run on three real replays. It packs into one file that installs in Claude Desktop, several copies can run side by side, and it has an offline test suite.

## What this is

A private MCP server that lets an AI assistant look up Valorant stats. The data comes from tracker.gg. It is for personal use only, and all credit for the data goes to Tracker Network.

## What was built

Twenty tools that read tracker.gg:

- `get_player_overview`: rank, peak rank, K/D, headshot %, ADR, ACS, win rate and more
- `get_player_agents`: stats for each agent and each role
- `get_player_maps`: stats for each map, split by attack and defense
- `get_player_weapons`: kills, deaths, headshot % and kill distance for each weapon
- `get_recent_matches`: recent matches with your teammates and their K/D/A
- `get_match_details`: the full scoreboard of one match
- `get_match_rounds`: one match round by round, with every kill in order
- `get_round_stats`: how rounds go over many matches, for example after the first kill or after a plant
- `get_teammate_stats`: your most played teammates, their stats, and your record with and without each of them
- `get_top_teammates`: tracker.gg's own list of your most played teammates over the last months, and how you do solo or in a party
- `get_daily_stats`: your numbers day by day
- `get_stat_history`: one stat day by day for about a month, and your ten best matches for it
- `get_rank_distribution`: how many players are in each rank, and which top percent a rank is
- `get_leaderboard`: the ranked leaderboard of a region
- `get_meta_insights`: which agents and maps are strong across all tracked matches
- `get_premier_team`: a Premier team with its players, stages and matches
- `get_game_data`: lists of agents, maps, weapons and acts
- `search_player`: find a Riot ID from a name
- `compare_players`: who is better. Two to ten players ranked on the same act, or on one map, by a weighted score, with what each stat added, why one is ahead of the next, and who could not be ranked and why
- `get_sight_lines`: who could see whom at each kill of a match, from where tracker.gg says everyone stood and looked: walls between killer and victim, whether the victim faced the killer, which teammates had a line on the killer, and each player's totals

One tool for maps, `get_map_info`: a map's size in meters, its floor area, sites and callouts. It needs no request: the map data comes with the server.

Four tools for replay files. They only use files in the replay folder and never fetch anything:

- `list_local_replays`: the replay files in the replay folder, each with its match ID, map, length, date and patch
- `analyze_replay`: one match from its replay: a summary with the map's size, each round's kills, trades and spike times, who was alive on each side after every kill, first blood, clutches and who won, each player's kills and deaths, sight-line totals, and with vrfkit how each player moved. Names come from the match's scoreboard when it is saved
- `get_replay_sight_lines`: each kill of a replay with its sight lines: distance, height, places, a wall or smoke between them, whether the victim faced the killer, and with vrfkit how long each had the other in sight, who saw whom first and where each was aiming when the line opened
- `get_utility_effectiveness`: what a player's abilities achieved. Still planned

The replay reader reads the parts of a .vrf file that are stored plainly: the header (map, patch, match ID, agents) and the timeline the game server wrote (round starts, kills with killer and victim, ultimates, spike plants, defuses and explosions). A damaged part is named and skipped, and reading goes on. The layout comes from vrfkit and ValorantReplayParser, two open-source readers; no code is taken from them.

The rest of a replay is network data, compressed with Oodle and scrambled differently for every patch. vrfkit 0.7.0 (Apache-2.0) decodes it. It was built from source into `.tools/vrfkit`, outside the repo's tracked files, and the replay tools run it as a separate program when it is found. Its tables are kept in the data folder, about 40 MB per replay, the six most recently used, so a replay is decoded once. From them come every player's position and view twenty times a second, whose character is whose, and when each smoke went up and came down. Without vrfkit everything else still works, and each answer says why it was not used.

Most tools give the main numbers by default and the full stat sheet with `detailed=true`. That adds clutches, multi-kills, trades, rounds survived, first deaths, economy, ability use, attack and defense numbers, buy rounds and kills per weapon. None of it needs extra requests. It all comes in the responses the server already fetched.

Behind the tools:

- A scraper that uses a real Chrome browser to get through Cloudflare. FlareSolverr can be set up as a backup.
- A SQLite cache, so the same data is not fetched twice. Overview stats are kept for 45 minutes, agent and map stats for 90 minutes, the match list for 20 minutes and scoreboards for 30 days.
- Slow and polite requests. One at a time, a random wait of 1.5 to 4 seconds between them, at most 240 per hour, and at most 2 retries when a request fails. When tracker.gg says it is rate limiting, nothing is requested for five minutes, and longer each time it says so again, up to an hour. Every copy that shares the data folder holds back, a restart does not forget the pause, and a request that was already waiting for its turn is called off too.
- Every answer comes as `data` plus `meta`. For tracker.gg data `meta` tells whether it was just fetched or came from the cache, how old it is and whether it is stale. Replay answers say they were read from this computer. A stale answer starts with a warning in plain words. Data that expired more than a week ago is not served at all, and neither is data stored while the computer's clock was ahead.
- Several copies can run at once, which is what Claude Desktop does. Copies that share a data folder keep to those limits together and take turns: they queue for the turn, and a copy that has just made a request steps back while another is waiting, so two or three copies go strictly in turn. Each copy that has a browser open uses its own browser profile.
- Two ways to connect: stdio and streamable HTTP.
- Settings in a `.env` file. Every setting has a default.
- A Claude Desktop bundle. `manifest.json` describes it, and one zip command packs it into `valorant-trn-stats.mcpb`. Its settings in Claude Desktop are the Chrome path, whether the browser window is hidden, the folder with replay files and the vrfkit program.
- An offline test suite of more than 1,300 tests that runs on made-up sample data. A test that would reach tracker.gg fails instead, and a vrfkit installed for real use is kept out of it.
- A README with setup steps, examples and the personal use warning.

The tools give an assistant what it needs for questions like "Which of my 5 most played teammates has the lowest KD on Split?" or "What is my win rate with X compared to without X?"

## What was tested

- Every tool was run against the live site on 18 November 2026.
- Cloudflare did not block the finished server.
- Both ways to connect (stdio and HTTP) were tested with a small client script.
- The FlareSolverr backup was tested with Docker.
- The fallback to the bundled Chromium browser was tested.
- The MCP Inspector starts with `uv run mcp dev server.py`, and a live tool call worked through the Inspector's command line mode.
- A code review found about 14 problems. All were fixed and checked again.
- The extra stats were checked against tracker.gg's own totals on 5 saved matches and 8 live ones. A second review of that work found about 15 more problems, which were also fixed.
- The round-by-round data was checked the same way on 7 saved matches and on live ones. A third review found 6 more problems, which were also fixed.
- The last batch (teammate totals, daily stats, stat history, rank distribution, leaderboard, insights, Premier, filters) was run live and reviewed. That review found 11 problems, which were fixed. Part of it could not finish its checks of Premier and the reference lists.
- The Claude Desktop bundle was unpacked and started the way Claude Desktop starts it, with uv 0.12 and Python 3.12. Eight tools were run live from that copy without errors.
- The bundle was installed in Claude Desktop on 19 November 2026. Claude Desktop's log shows that it installed, connected and found all 18 tools, and two requests made from Claude Desktop came back without errors.
- Two copies were run at the same time on one data folder, on 19 November 2026. Both got their answers, each used its own browser profile, and their requests stayed at least 1.5 seconds apart.
- Writing the test suite turned up 5 small bugs in the parser and the round statistics. All were fixed, and each has a test now.
- A review of the code for running several copies found 1 bug and 6 smaller points. All were fixed, and the reviewer's own stress tests pass now.
- Version 1.1 was checked on 21 November 2026 through a real MCP connection with a browser that could not start, so that nothing was sent to tracker.gg. A cached answer, a stale answer with its warning, a comparison of two made-up players and the three replay tools all came back as designed.
- Two reviews of version 1.1 found 3 bugs and about 20 smaller points. The bugs were fixed: a stale answer could report the age of an old finished match, lists of maps and acts that could not be refreshed did not mark an answer as stale, and a replay folder written with `~` was not found. Each has a test now, and putting the bugs back one at a time makes a test fail.
- Turn-taking between copies was run on 21 November 2026 with two, three and four separate processes on one data folder, each asking back to back with a stand-in for the request. No two requests overlapped, every pause was at least as long as set, and two copies alternated strictly. Before that change a copy that kept asking could overtake a waiting one many times in a row.
- A second round of two reviews, on 21 November 2026, found 3 more bugs and about 20 smaller points. The bugs were fixed: with FlareSolverr set up, a request could still move on to it during a rate-limit pause; there was no pause between a blocked browser attempt and FlareSolverr (this one dated from before 1.0.0); and a map or agent name that was not on old lists was reported as unknown without saying the lists could not be refreshed. The smaller points were fixed too, among them that a few tests could have reached tracker.gg if a cached entry went missing.
- Each fix of that round has a test. On 26 November 2026 the bugs and the test gaps the reviewers found in that round and the next were put back one at a time, 64 changes in all, and each one made a test fail.
- A third round of two reviews, on 26 November 2026, found no way for a request to slip past a pause or to overlap another copy's. It found 2 bugs in the replay paths, which were fixed: a replay folder on a network share was read, and long Windows paths such as `\\?\C:\...` were refused as if they were on another computer. It also found that with three copies a copy that had just made a request could still go before one that was waiting, and that a request blocked by Cloudflare could lose its turn before moving on to FlareSolverr. Both were fixed, along with a few smaller points, and each has a test.
- Turn-taking was run again on 26 November 2026 with two to four separate processes on one data folder. Two or three copies went strictly in turn once each had made a request, with no pause at all and with pauses of 0.3 to 0.8 seconds. With four copies the waiting ones did not always go in the order they asked, but none was kept out. No two requests overlapped in any run, and no pause was shorter than set.
- On 26 November 2026 `compare_players` was reworked. Everyone is now compared on the same act, the one being played now unless another is named, and on one map if asked. It takes `min_games`, uses the new default weights (ACS 0.3, K/D 0.25, KAST 0.2, ADR 0.15, win rate 0.1), and its answer has a one-line summary, how fresh each player's numbers are, and the reason for every player it could not rank. The replay tools were changed to use only files in the replay folder.
- An independent review of that work confirmed 34 points and refuted none. Each point was checked by a second reviewer who tried to refute it. Two of them were the same bug, so there were 4 bugs. A weight too small to count was refused only after the players had been fetched. Three were in the replay paths and were simulated for Windows: a device path such as `\\.\C:\..\UNC\server\share` was not seen as a network path, a link to a share reached through a folder link followed by `..` or a trailing dot was followed, and a file whose modified time a date cannot hold made the listing fail. The gaps it found:
  - after one failed request, every other player was still requested, with full retries
  - one player without the weighted stats failed the whole comparison
  - `tracker_score` with `map_name` failed only after fetching
  - an act that had ended was not pointed out
  - paths outside the replay folder were looked at before being refused
  - a read error in a future replay reader would have come out as an unexpected error
  - pasted curly quotes and invisible marks were not cleaned
  All of it was fixed, along with the smaller points (wording, more spellings of stat names, ties in the summary, and the version the server reports), and each fix has a test.
- The bugs of this work were then put back one at a time, 65 changes in all: 35 for the first version of the rework and 30 for the fixes. Each one makes a test fail now. Five got through at first. Four tests were added for them, and the fifth was an entry that changed nothing, which was taken out.
- The rebuilt bundle was unpacked and started the way Claude Desktop starts it, with a rate-limit pause on record so that nothing could reach tracker.gg. Over a real MCP connection it reported version 1.1.0 and 22 tools. Comparisons came from the cache, with the warning where the cache was old. A weight that cannot be used was refused before any request. The replay tools refused network paths, device paths with dots and paths outside the replay folder.
- The packed version 1.0.0 was started as two copies with no Chrome path set. Chrome was found by itself, a real match went through the parser correctly, and the requests stayed more than 2 seconds apart.
- On 30 November and 1 December 2026 the replay reader was run on three real replays from a public set of samples, from patches 11.06, 12.05 and 12.09. It read the map, patch, match ID, length, recording time and every event of each, and the agents of the two newer ones (11.06 replays carry none). Each file took about a hundredth of a second, and the kills split the players into two teams of five every time.
- A review of the replay reader from four angles, with every finding checked by a second reviewer, confirmed 32 points and refuted 3. There were 4 bugs: ultimates were counted once per event although the game writes some several times, a replay without a round start made the round analysis fail, the last round of a file cut short was given the rest of the match as its length, and a patch number thousands of digits long made reading fail. All were fixed, along with the gaps (a header that failed late lost the patch it had already read, a lost round start renumbered every round after it, text from a file was not kept short, a file ending in zeros read as 100,000 empty chunks, the format version in the file was not checked), and each has a test.
- The map data was checked against its own callouts: on Abyss, Ascent, Fracture and Split every callout falls on the drawn floor, on most other maps all but one to three do, and on Pearl 16 of 26 do not.
- Sight lines were checked on hand-drawn maps with known walls and on the real floors of Ascent and Haven. The direction tracker.gg gives a player's view in was checked on one real kill from tracker.gg: the killer looked within half a degree of the victim.
- The whole server was started over a real MCP connection on 1 December 2026, offline, with a rate-limit pause on record so that nothing could reach tracker.gg. It reported version 1.1.0 and 24 tools. The replay listing, a replay read with and without a saved scoreboard, the rounds filter, the map tool and sight lines from the cache all answered as designed, tools that need tracker.gg were held back by the pause, and the server logged no errors.
- A second review, of sight lines, lining a replay up with its scoreboard and the new tools, with every finding checked by a second reviewer, confirmed 16 points in the code and 23 gaps in the tests. The code points were all fixed, and 67 test cases were written for the gaps. Writing them turned up 2 bugs, which were fixed and have tests: a line ending exactly on a pixel corner, after many equal steps, could be walked one pixel past its end, because the steps added up to a hair short of it; and a round with too few kills to tell how far apart the replay's clock and tracker.gg's are could take the wrong gap and give two characters the same name. Such a round now takes the gap of the rounds that can tell.
- On 1 and 2 December 2026 vrfkit 0.7.0 was built from source on this Mac, which took about two minutes, and run on the real 11.06 and 12.09 replays. On 12.09 it decoded the 61 MB file in about a second and a half, and its tables were read in 0.4 seconds: 10 characters and 89 smokes. Over 163 kills the killer looked a median 0.4 degrees off the victim, which confirms the way views are read. `analyze_replay` with vrfkit took about 1.2 seconds the first time and well under a second after, and its answer of about 50 KB held all rounds. `get_replay_sight_lines` took about half a second.
- The fast sight-line check, which samples each line every quarter pixel, agreed with the pixel-by-pixel walk on 484 of 484 pairs of positions on Ascent. It can let through a line that only grazes the corner of a wall pixel.
- A test runs the real vrfkit on a real replay when `TRN_TEST_VRFKIT_SAMPLE` names one. It passed on the 11.06 sample. The other vrfkit tests use a stand-in program and made-up tables.

## What was not tested

- Version 1.1 against the live site. Tracker.gg answered every request with "rate limited" on 21 November 2026, and it had done the same during use from Claude Desktop on 19 November.
- Every form a rate-limit answer can take. The server recognises the one tracker.gg sent on 21 November. An answer that hides its status behind FlareSolverr, or one the browser cannot read at all, may not start the pause.
- The Replay folder setting in Claude Desktop. Claude Desktop fills an empty setting with its default, which was checked in its code, but the setting itself was not tried there.
- Replays from patch 13.00 on. The samples go up to 12.09. The reader does not depend on the patch, and what changed in 13.x was checked against vrfkit's notes only.
- Sight lines on real matches from tracker.gg. No scoreboard with positions has been saved yet, since tracker.gg was rate limiting this connection, so they were checked on made-up matches and one real kill.
- A replay lined up with its real scoreboard. That needs a replay and a saved scoreboard of the same match, and the sample replays are other people's matches.
- vrfkit on Windows, its ready-made `vrfkit.exe`, and the vrfkit program setting in Claude Desktop. It was built and run on macOS only.
- vrfkit on replays from patch 13.00 on. It was run on the 11.06, 12.05 and 12.09 samples.
- The size of smokes. Each counts as a circle of 3.4 to 4.5 m, rough figures by kind, and walls, boxes and smokes have no height.
- `compare_players` on live data. Whether the act IDs in tracker.gg's reference lists are the ones its profiles use was not seen live. The code also matches an act by its episode and act number, and the tool for the rank distribution already relies on those IDs.
- The Windows side of the replay path checks: mapped network drives, volumes named by their ID, device paths, and the way Windows reads `..` and trailing dots. They were simulated on macOS by patching the platform and the drive lookup.
- Claude Desktop's own copy of uv (0.9.7). It only downloads that when no uv is installed. Here it used the uv that was already on this machine.
- A real private profile. The code returns a clear error for one, but none came up during testing.
- A real Cloudflare block. What the server does after a block was only tested with fake blocks.
- Console playlists.
- Windows and Linux, including the file locks that copies use to take turns, writing the shared files while another copy reads them, and refusing network paths, junctions and links for replays. These were reasoned from the documentation. Everything was run on macOS with Python 3.12 and 3.14 and uv.
- A forward jump of the computer's clock while two copies are running. The pause between two copies' requests is measured on the wall clock, so such a jump can let one request come sooner than set and lets the hourly count of the copies start over. Each copy still keeps its own pause and its own hourly limit on a clock that cannot jump.
- Clicking through the MCP Inspector window by hand.

The automated tests only use made-up sample data. The checks against real player data used throwaway scripts, and those were deleted.

## Limitations

- RR (rank rating) is only shown for Immortal and Radiant players. Tracker.gg does not have it for lower ranks.
- MVPs, trade kills and a few other numbers only exist per act, so all-act totals leave them out.
- Very long answers are shortened to fit, and the answer says when that happened.
- Without vrfkit only part of a replay is read: its header and the timeline the game server wrote. With it, positions, views and smokes are read too, but not yet what abilities hit. Replays are also local only: a replay exists on the computer of someone who played the match, and other players' replays cannot be fetched.
- A replay names no players. Names and teams come from the match's scoreboard, which get_match_details saves.
- Sight lines are flat: they are judged on the minimap's floor plan. Heights, boxes and doors are not taken into account, smokes only with vrfkit, and on Pearl, Breeze and Sunset some callouts fall off the drawn floor. Without vrfkit they are judged at the moment of each kill only.
- A comparison is relative to the players in it. It says who is ahead in that group, not how good anyone is in general.
- A comparison puts everyone on the act being played now unless another is named. Early in an act few players have five matches in it, so the answer then suggests an earlier act, all acts, or a lower `min_games`.
- Kill positions are map coordinates. Tracker.gg does not name the place, so nothing says "A Main". Only spike plants have a site.
- It is slow on purpose. Loading 20 new matches takes about a minute the first time. After that they come from the cache.
- At most three copies can have a browser open at the same moment. A fourth gets an error until another one has been idle for two minutes.
- Copies only work together when they use the same data folder. The project folder and the Claude Desktop bundle use different folders, so those two do not know about each other.
- The Claude Desktop bundle is a copy of the code. After a change, pack and install it again.
- If tracker.gg changes its site, the scraper can break. The fixes would go in `scraper/parsers.py`.
- Cloudflare could start blocking it at any time. If that happens, wait five minutes, or set `TRN_HEADLESS=false`, or set up FlareSolverr.

## What you need to run it

- Python 3.11 or newer
- uv (or pip)
- Google Chrome. Without Chrome, run `uv run patchright install chromium`.
- Node.js, only for the MCP Inspector
- Docker, only if you want FlareSolverr
- Permission from the owner of Tracker Network to scrape for personal use

On this machine Chrome is an app named "Google Chrome 2". The server finds it by itself, so the `TRN_BROWSER_EXECUTABLE` line in `.env` is no longer needed.

## How to run it

- Install: `uv sync`
- Try the tools by hand: `uv run mcp dev server.py`
- Run it for an MCP client: `uv run server.py`
- Run it over HTTP: `uv run server.py --transport streamable-http --port 8000`
- Run the tests: `uv run --with pytest pytest`
- Use it in Claude Desktop: follow Quick start at the top of the README.

The README has the full setup steps and every setting.

## What is next

- Install version 1.1 in Claude Desktop. Version 0.1.0 is installed there now. Pack it as in the README, double-click `valorant-trn-stats.mcpb` and confirm the update.
- Wait for tracker.gg to stop rate limiting this connection, then try 1.1 on your own account.
- Utility analysis from vrfkit's tables: which flashes blinded whom, which abilities led to kills. vrfkit's actors and fields tables have what is needed to start.
- To use vrfkit from Claude Desktop, choose `.tools/vrfkit/target/release/vrfkit` as the vrfkit program in the extension's settings after installing the new bundle.
- Try a private profile and a console playlist when the chance comes up.
- Check from time to time that tracker.gg has not changed its site.

## Rules

- Personal use only.
- Never sell it, market it or make it public.
- Never present the data as your own work. Tracker Network gets the credit.
- Keep the request limits low.
- Keep the repo private.
