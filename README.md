# The Daily Sheet

A plain black-and-white page that collects your scores, standings, markets,
weather, headlines and "on this day" history in one place. GitHub rebuilds it
about every 15 minutes, for free. You don't need a server or a computer left
running.

**How it works:** GitHub runs `collector/` on a timer. It reads
`config.yaml`, fetches every source, fills in `templates/page.html`, and
publishes the result to GitHub Pages at
`https://YOUR-USERNAME.github.io/REPO-NAME/`.

---

## Setup (about 15 minutes, one time)

1. **Make a repository.** Sign in at github.com and click **New repository**.
   Name it something like `daily-sheet`, choose **Public**, and click
   **Create repository**. (A free account can only publish public
   repositories to a website. The page shows only public information,
   but anyone who finds the address can read it. To keep the code private,
   you'd need GitHub Pro.)

2. **Upload the files.** On the new, empty repository page, click
   **uploading an existing file**. Drag in everything inside this folder:
   `collector`, `templates`, `static`, `config.yaml`, `requirements.txt`,
   `README.md` and `.gitignore`. Then click **Commit changes**.

3. **Add the timer file.** Folders that start with a dot are hidden on most
   computers, so add this one by hand:
   **Add file → Create new file**. For the name, type
   `.github/workflows/update.yml` (the slashes create the folders). Paste in
   the contents of that file from this folder, then click
   **Commit changes**.

4. **Turn on the website.** Go to **Settings → Pages**. Under
   **Build and deployment → Source**, choose **GitHub Actions**.

5. **Run it the first time.** Go to the **Actions** tab, click
   **Update the sheet** on the left, then **Run workflow**. After a minute
   or two, the page is live at `https://YOUR-USERNAME.github.io/daily-sheet/`.
   Bookmark it.

If a run from before step 4 shows a red ✗, you can ignore it. It ran before
the website was turned on.

---

## Changing what's on the page

Open `config.yaml` on GitHub, click the pencil icon, edit it, and click
**Commit changes**. The page rebuilds in a minute or two. Sections appear in
the order they're listed. To hide a section without deleting it, add
`hide: true` to it.

### Parts, menu names and the quote

- `part: "Sports"` on a section starts a new part of the paper. The section
  and every one after it belong to that part, until the next `part:`. Parts
  appear in the sticky bar at the top and as columns in the contents.
- `short:` is the name used in the menu when the title is long.
- `dateline_place` is the place printed under the title.
- `quotes.yaml` holds the daily quotes. Add, remove or edit any. The page
  shows one a day, in a shuffled order that changes every year.

### Summaries and questions

The short summary and "To consider" questions at the top of each section are
written by an AI model. They turn on when you add **one** key as a secret in
your repository: **Settings → Secrets and variables → Actions → New
repository secret**.

| Secret name         | Service | Cost | Where to get the key |
|---------------------|---------|------|----------------------|
| `ANTHROPIC_API_KEY` | Claude (Haiku 5.5) | about $1 a month at the default settings (prepaid credits) | platform.claude.com → API keys |
| `GEMINI_API_KEY`    | Google Gemini free tier (a Flash-Lite model) | free, within Google's daily limit; Google may use free-tier requests to improve its products | aistudio.google.com → Get API key |

If both are present, Claude is used (change it with `provider:` under
`briefs:`). The model sees only the items in each section and is told not to
add anything else, but it can still make mistakes.

- Under `briefs:` at the top of `config.yaml`: `refresh_minutes` (how often
  each summary is rewritten; the default is 120) and `questions` (the default
  number of questions).
- On any section: `questions:` (a number, where 0 means none),
  `brief: false` (no summary at all), `brief_refresh_minutes` and
  `brief_style` (extra instructions for that section only).
- To turn them all off, set `enabled: false` under `briefs:`.
- When the service can't be reached, the page keeps the last summary it
  wrote. Without a key, the astrology section shows a simple built-in reading
  instead.

### Section types

| type          | shows |
|---------------|-------|
| `weather`     | Current conditions, a forecast table and National Weather Service alerts |
| `astrology`   | Your Sun, Moon and rising signs, today's Moon and retrogrades, and today's tightest transits to your birth chart, with a daily reading |
| `markets`     | Stocks and indexes: last price, day change, 1-month, year-to-date and 52-week range |
| `teams`       | One line per team: record, last result, live score and next game |
| `league`      | A league or conference: standings, a poll, and yesterday's/today's games |
| `news`        | Headlines from RSS feeds and Google News searches |
| `on_this_day` | Historical events for today's date, from Wikipedia |
| `web`         | Headlines scraped from any plain web page with CSS selectors |

### Options

**weather**: `places` (a list of `{name, lat, lon}`), `days` (forecast
length), `alerts` (true/false).

**astrology**: `birth`, with `date` (YYYY-MM-DD), `time` (24-hour local
time), `timezone`, `lat`, `lon` and an optional `label`. Planet positions are
calculated with the PyEphem library (tropical zodiac). The reading is written
by the summary model from those calculations.

**markets**: `symbols` (a list of `{symbol, name}`). The symbols are Yahoo
Finance's: `^GSPC` S&P 500, `^IXIC` Nasdaq, `^DJI` Dow, `^VIX` VIX, `^TNX`
10-year yield, `BTC-USD` Bitcoin, `CL=F` crude oil, `GC=F` gold.

**teams**: `teams`, a list of `{league, team, label}`. For `team` you can use
the nickname (`Eagles`), the school or city (`Xavier`), the abbreviation
(`PHI`) or ESPN's team number. `label` is optional and changes the name shown
on the page.

**league**:
- `league`: the league code (see the list below)
- `group`: a conference number (see the list below)
- `standings: true` shows the standings table
- `standings_limit` shows only the top N teams
- `standings_columns` chooses the columns, for example
  `[{label: W, stat: wins}, {label: L, stat: losses}, {label: Pct, stat: winPercent}]`
- `poll: "AP Top 25"` shows a poll (`"Coaches Poll"` also works)
- `ranked_only: true` lists only games with a ranked team
- `days_back` and `days_ahead` set which days of games appear
  (0/0 = today only)
- `games: false` hides the games list
- `max_games_per_day` limits how many games are listed each day

**news**:
- `feeds`: RSS addresses
- `google_news`: search phrases. They support `OR`, `"exact phrases"` and
  `site:example.com`.
- `include`: keep only headlines that contain one of these words
- `exclude`: drop headlines that contain any of these words
- `highlight`: show matching headlines in bold. Add `highlight_first: true`
  to list them first.
- `max_age_hours`, `max_items`
- `show_source` and `show_summary` (true/false)
- `sort`: `newest` (the default) or `feed` (keeps the publisher's order)

**on_this_day**: `max_items`, `births` (how many birthdays to show),
`holidays` (how many observances to show).

**web**: `url`, `item` (a CSS selector for each item) and `fields` (a map from
`title`, `link` and anything else you want to a selector). Add `@attr` to a
selector to read an attribute, for example `a@href`. This only works on pages
that show their content without JavaScript.

### League codes

`nfl`, `ncaaf`, `nba`, `wnba`, `ncaam` (men's college basketball),
`ncaaw` (women's), `mlb`, `nhl`, `mls`, `nwsl`, `epl`, `laliga`,
`bundesliga`, `seriea`, `ligue1`, `ucl`. You can also use any ESPN path,
such as `basketball/nba`.

### College basketball conference numbers (`group`)

These are ESPN's numbers. The page prints the conference name ESPN sends
back, so a wrong number is easy to spot.

| Conference | group | Conference | group |
|---|---|---|---|
| America East | 1 | Horizon | 45 |
| ACC | 2 | Ivy | 12 |
| Atlantic 10 | 3 | MAAC | 13 |
| Big East | 4 | MAC | 14 |
| Big Sky | 5 | Missouri Valley | 18 |
| Big South | 6 | Mountain West | 44 |
| Big Ten | 7 | SEC | 23 |
| Big 12 | 8 | Sun Belt | 27 |
| Big West | 9 | WCC | 29 |
| CAA | 10 | American | 62 |
| Conference USA | 11 | All of Division I | 50 |

### Changing the look

- `static/style.css` controls fonts, sizes, spacing and lines.
- `templates/page.html` controls the layout of each section type.
- `title`, `subtitle`, `timezone` and `auto_reload_minutes` at the top of
  `config.yaml` set the masthead, the time zone and how often an open page
  reloads itself.

### Changing how often it updates

Edit the `cron:` line in `.github/workflows/update.yml`. The times are UTC.
For example, `"0 * * * *"` runs it hourly and `"*/30 * * * *"` every 30
minutes. Public repositories don't pay for these runs.

---

## When something breaks

- **One section says it couldn't update.** The page keeps showing the last
  good copy and tries again on the next run. If it continues for a day,
  the source has probably changed its address or format.
- **To see what happened**, open the **Actions** tab, click the latest run,
  then **build → Collect everything and build the page**. Every section
  prints `[ok]` or `[failed]` with the reason.
- **To check the code on your own computer:**
  `pip install -r requirements.txt`, then `python -m collector.main`, then
  open `public/index.html`.

## Sources

- **Scores, standings and polls:** ESPN's public JSON feeds (unofficial,
  no key)
- **Markets:** Yahoo Finance's chart feed (unofficial, no key, may be
  delayed)
- **Weather:** Open-Meteo, plus National Weather Service alerts
- **History:** Wikipedia's "On this day" feed
- **Astrology:** planet positions calculated with PyEphem
- **Summaries and questions:** Claude or Gemini, whichever key you add
- **Headlines:** The New York Times, The Athletic, TechCrunch and CNBC RSS
  feeds, plus Google News searches

The unofficial feeds can change without notice. Each one lives in a single
file under `collector/`, so a fix touches only that file.
