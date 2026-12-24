# CatalEx Feed

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png"><img src="docs/images/hero-light.png" alt="Three phones showing the feed: a stack of story cards, the back of a card with the research, and a draft post" width="100%"></picture>

I was tired of the algorithm.

Every time I opened an app to catch up on AI, I got the same upselling and the same creators selling the exact same thing. The recommendations kept showing me more of what I'd already seen. I was scrolling a lot and not learning anything new.

Then there's the hype. Every new product gets its own cycle, and for a week it's all anyone posts about. It's hard to look past what's being pushed at you when it's the only thing on your screen. And the algorithm is happy with that, because its job is to keep me scrolling, not to tell me when I'm caught up.

So I decided to build my own.

Keeping up properly takes about 3 hours of scrolling. Now AI agents spend those 3 hours for me. They go through X, LinkedIn, Instagram, Reddit, Substack, newsletters, GitHub and the web, work out what's actually new, and turn it into a stack of cards on my phone.

I use it every day. I scroll for about 10 minutes, get most of my updates, and then the cards run out and I get on with my day. Turns out a feed can just end.

A lot of people asked me if they could use it too, so here it is.

## What you get

- **Cards.** One story per card, with a real screenshot of the post or page it came from, ranked by how big and how fresh it is. Not by how angry it makes you.
- **Flip.** Tap a card and the back tells you what happened, why it matters and what people are saying, with links. You can ask it questions.
- **Dig deeper.** Send an agent back out for more on one story.
- **Save, then Create.** Turn a saved story into a draft post for X or LinkedIn, or a reel script. A second agent checks the draft against the sources and is a bit of a snob about it. Nothing is ever posted for you.
- **Follow.** Accounts worth following, and why. You decide.

<table>
<tr>
<td width="25%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/feed-dark.png"><img src="docs/images/feed-light.png" alt="The feed: a card about a robot dog that helps with the crossword" width="100%"></picture></td>
<td width="25%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/flip-dark.png"><img src="docs/images/flip-light.png" alt="The back of the card: where it was found, why it fits and what happened" width="100%"></picture></td>
<td width="25%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/draft-dark.png"><img src="docs/images/draft-light.png" alt="A saved story with a draft post for X" width="100%"></picture></td>
<td width="25%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/follow-dark.png"><img src="docs/images/follow-light.png" alt="Suggested accounts to follow, each with a reason" width="100%"></picture></td>
</tr>
<tr>
<td align="center"><b>Cards</b><br>One story each, ranked</td>
<td align="center"><b>Flip</b><br>What happened and why it matters</td>
<td align="center"><b>Create</b><br>A first draft for you to edit</td>
<td align="center"><b>Follow</b><br>Who's worth it, and why</td>
</tr>
</table>

<sub>This is the real app with made-up stories.</sub>

## How it works

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-flows-dark.png"><img src="docs/images/how-it-flows-light.png" alt="Posts from X, LinkedIn, Instagram, Reddit, Substack, RSS, newsletters, GitHub and the web go through five steps: sweep, map, dig, check and rank. The result is a stack of cards on your phone." width="100%"></picture>

You own your feed. Everything it needs is in this repo, and it runs standalone on your own computer. The agents are Claude Code, on your own Claude plan.

### The full run

This is what happens after you tap **Start research**. The label on each step is who does it: plain code, or a Claude model.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/full-run-dark.png"><img src="docs/images/full-run-light.png" alt="The full run in four parts. 1, Collect: start from RSS, newsletters, GitHub trending and news panels, sweep each platform, then map posts into stories. 2, Dig, for 3 to 6 rounds and up to 3 hours: read the linked pages, update the stories, find the gaps, chase them, and repeat. 3, Rank: a formula scores each story and builds your feed. 4, Open: flip a card and ask about it, or create a draft and have it verified." width="100%"></picture>

Want to change how it works? The details for each agent are in [docs/how-it-works.md](docs/how-it-works.md).

### How stories are ranked

No AI model picks the order. Claude judges a few things about each story, like how much a tech audience would care, and then a plain formula does the rest:

```
score = √(virality × audience) × freshness³ × angle × sources × momentum × trending
```

These are the defaults. I landed on them after a lot of trial and error, so they're a good place to start, but they're tuned to what I like.

| Part | What it asks | Default |
|---|---|---|
| **Virality** | How far did its 3 strongest posts travel? | 0 to 1. Up to 50% extra for a post that did far better than its account usually does. Counts in full once it's on two social platforms |
| **Audience** | Would people who work in tech care? | 0 to 3, scaled to 0 to 1 |
| **Freshness** | How long ago did it happen? | Halves by the end of the story's window, then drops fast. Cubed, so new things win |
| **Angle** | Is there something you could add to it? | Yes 1, no 0.3 |
| **Sources** | How many separate people or sites carry it? | One 0.6, two 0.8, three or more 1. Unconfirmed × 0.85, a hoax is hidden |
| **Momentum** | Is it still growing at the end of the run? | 0.85 to 1.25 |
| **Trending** | Is it on a platform's own trending list? | 1 to 1.5 |

**What counts as viral.** Each number is compared with a good post on that platform (on X that's 100K views or 2,000 likes), then weighted:

| Saves | Quotes | Views | Reposts | Comments | Likes | Likes on the top reply |
|---|---|---|---|---|---|---|
| 1.5 | 1.5 | 1 | 1 | 1 | 0.5 | 0.5 |

**How long a story stays fresh.** Doubled for LinkedIn and Instagram, where posts live longer:

| Breaking news, conferences | Launches, funding | Regulation, opinion | Reports, explainers | Evergreen |
|---|---|---|---|---|
| 12 hours | 24 hours | 48 hours | 72 hours | 30 days, but × 0.35 so news comes first |

Each story is scored for X, LinkedIn and Instagram, and the feed uses its best one. It also learns a little from you: saving a kind of story moves that kind up, and archiving moves it down. Tap the score on any card to see how it was worked out.

All the numbers are in [`config/research-ranking.json`](config/research-ranking.json), and the formula is in [`scripts/research/rank.py`](scripts/research/rank.py). To change the numbers, copy the config file into `config/` in your data folder and edit the copy.

### Tune it to your taste

You don't have to guess the numbers. You can hill climb them: change one, check if the feed got closer to what you'd pick, keep it if it did, and repeat. Claude can do that for you, on days you've already collected, without running any new research.

Once you have a few days of feed (a week is better), open `claude` in this folder and paste this:

```text
Tune my feed's ranking to my taste by hill climbing the numbers in research-ranking.json.

Setup
- My data folder is $FEED_DATA, or ../catalex-feed-data if that isn't set.
- Start from config/research-ranking.json in my data folder if it exists, else the one in this repo.
- Read scripts/research/rank.py first. Don't change it, and don't change any saved day.

1. Get my taste
- Pick about 40 stories across my saved days: some ranked high, some middle, some low.
- Show me the headlines in random order, 10 at a time, without their scores or ranks.
- I'll grade each one: 0 skip, 1 fine, 2 good, 3 I'd be annoyed to miss it.
- Save my grades in my data folder as ranking-grades.json, so I can reuse them.

2. Build the test
- Write a scratch script outside this repo that re-scores saved days with any config, using
  rank.story_parts. For each day use that day's own time (store.scored_at), the day's typical
  values (store._typical) and the momentum saved in feed.json.
- Check it first: with the config that made them, it should match the scores in feed.json.
- Measure NDCG@10 per day against my grades, using graded stories only.
- Keep about a third of the days aside. Never tune on them. If I have fewer than 3 days,
  tell me the result is only a rough guess.

3. Climb
- Change one number at a time, up and down by about 25%. Start with fresh_weight,
  windows_hours, weights, angle_missing, references and evergreen_factor.
- Keep a change only if the tuning days improve and the days kept aside don't get worse.
- Stop after a full pass with no improvement, or after 60 tries.
- Prefer fewer changes. If a gain is tiny, leave the number alone.

4. Show me, then ask
- Show a table of each number you'd change (old, new, why), the score before and after on
  both sets of days, and my top 10 before and after for one day.
- If nothing clearly helped, say so and change nothing.
- Only after I say yes, save the full config to config/research-ranking.json in my data
  folder. Keep a dated copy of the old one if there was one.
```

If you find numbers that work better, please [share them in an issue](https://github.com/catalex-ai/catalex-feed/issues/new). I'd love to try them.

## Supported platforms

| Platform | What it reads | What it needs |
|---|---|---|
| X | Today's News, the home timeline, search | A spare account |
| LinkedIn | The LinkedIn News panel, post search | A spare account, and [switching it on](docs/research-accounts.md) |
| Instagram | The home feed, Explore, hashtags, accounts | A spare account |
| Reddit | Top posts of the day in AI subreddits, search | A spare account |
| Substack | The trending leaderboard, Notes, search | A spare account |
| GitHub | Trending repos | Nothing |
| RSS and news sites | Hacker News, Techmeme, arXiv, The Verge, TechCrunch, the OpenAI, Anthropic and DeepMind blogs, and more | Nothing |
| Newsletters | The ones you subscribe to | A Lark mailbox (optional) |
| The open web | Any page a story links to, plus web search | Nothing |

Missing one you use? [Open an issue](https://github.com/catalex-ai/catalex-feed/issues/new) and tell me.

## Get it running

You need a Mac, [Claude Code](https://claude.com/claude-code) (signed in), Python 3.10 or newer, Node 20 or newer, and Google Chrome.

```sh
git clone https://github.com/catalex-ai/catalex-feed.git
cd catalex-feed
npm ci --prefix scripts/browser
./feed init
./feed doctor
./feed serve
```

`doctor` tells you what's missing and how to fix it. `serve` prints a link. Open it, say who's reading, and tap **Start research**.

The first feed is empty, because nobody has doomscrolled for you yet. A full run can take up to 3 hours. That's 3 hours you're not doing it.

**Optional extras**

| Want | Do |
|---|---|
| The feed on your phone | Tailscale: [docs/phone.md](docs/phone.md) |
| X, LinkedIn, Instagram, Reddit and Substack | Sign in spare accounts: [docs/research-accounts.md](docs/research-accounts.md) |
| Reel transcripts and voice notes | `brew install yt-dlp ffmpeg` and `uv tool install --python 3.13 mlx-whisper` (Apple silicon) |
| Drafts that sound like you | Fill in `voice.md` in your data folder |

With no accounts signed in it still works, on RSS, GitHub trending and the web. It's just less gossipy.

## Your data stays yours

This repo is only the app. Everything it collects goes in a separate folder next to it, `../catalex-feed-data`, which `./feed init` makes for you. Your saves, your drafts, your feed key and your sign-ins all live there.

```
somewhere/
├── catalex-feed/         this repo, public, knows nothing about you
└── catalex-feed-data/    yours, private, knows about the robot dog
```

Want a backup? Give that folder its own **private** GitHub repo and run `./feed sync`. It won't push unless GitHub says the repo is private. Browser sign-ins are never pushed at all. To keep the folder somewhere else, set `FEED_DATA=/path/to/it`.

## Make it about your thing

Mine is about AI, because I have a problem. To change it, copy a file from `config/` into `config/` in your data folder and edit the copy. Yours wins.

- `research-sources.json`: RSS feeds, subreddits, searches, hashtags, limits
- `research-ranking.json`: what counts as big, and how fast stories go stale
- `research-models.json`: which Claude model does which job

The agents' own instructions, in `.claude/agents/`, say "AI" too. If you want a feed about sourdough, change it there as well. Please send me the sourdough feed.

## Simple usage terms

I'm sharing this because it helps me every day, and I hope it helps you too. It's free to use, change and share. A few things that will help you get the most out of it:

- **Start small.** It runs on your own Claude plan, and a full run uses a lot of it. There's a 3-hour limit but no spending limit. For your first try, open `claude` in this folder and type `/research rounds 1, hours 0.5`.
- **Use spare accounts for social sites.** Automated browsing can go against a site's terms, and an account can get locked. Please don't use your main one, and have a look at each site's terms before you decide. LinkedIn is the strictest, so it's off until you turn it on.
- **Nothing gets posted for you.** It reads, and it writes drafts you can edit. The only thing it does on social sites is follow accounts, join subreddits and take free subscriptions, from your spare accounts, with a daily limit.
- **Check before you share.** AI gets things wrong sometimes. Every story links to its sources, so have a quick look before you repeat something.
- **It comes as it is.** I built it for myself and I'm still improving it, so there are no guarantees. If you get stuck, [open an issue](https://github.com/catalex-ai/catalex-feed/issues/new) and I'll try to help.

## Ideas and bugs

Enhancements are welcome. If you want a new platform, a better way to rank things, or something is broken, [open an issue](https://github.com/catalex-ai/catalex-feed/issues/new) and tell me what you'd like and how you'd use it.

Pull requests are only open to the CatalEx team for now, so an issue is the best way to get something in. You're also free to fork it and make it your own.

## Tests

```sh
python3 -m unittest discover tests
(cd scripts/browser && node --test test/)
```

## License

MIT, so it's free to use, change and share.

Made by the people behind [CatalEx](https://catalex.co). We're a lean team, and we want to help you get more out of your life by letting AI do the work that's worth handing over. If that sounds good to you, come say hi.
