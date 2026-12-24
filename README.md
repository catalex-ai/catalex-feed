# catalex-feed

I was tired of the algorithm.

I'd open X to check one thing about AI. Forty minutes later I knew nine people's morning routines, I'd been told to comment "AGENT" for a free PDF, and I still hadn't checked the one thing.

LinkedIn told me a man had fired his whole team and replaced them with a prompt. Instagram showed me the same robot dog from six angles. My newsletters had newsletters.

So I did the reasonable thing. I made a team of AI agents doomscroll for me, so I don't have to.

They read X, Instagram, Reddit, Substack, RSS, GitHub trending and the open web. They argue about what matters. Then they hand me a stack of cards on my phone. I read it with my coffee, and when the cards run out, I'm done. A feed with an end! In this economy!

People kept asking for it, so here it is.

## What you get

- **Cards.** One story per card, with a real screenshot of the post or page it came from, ranked by how big and how fresh it is. Not by how angry it makes you.
- **Flip.** Tap a card and the back tells you what happened, why it matters and what people are saying, with links. You can ask it questions.
- **Dig deeper.** Send an agent back out for more on one story. It never says "circling back".
- **Save, then Create.** Turn a saved story into a draft post for X or LinkedIn, or a reel script. A second agent checks the draft against the sources and is a bit of a snob about it. Nothing is ever posted for you.
- **Follow.** Accounts worth following, and why. You decide.

## How it works

```
   starting points          RSS, GitHub trending, newsletters, what worked yesterday
         │
         ▼
   the sweep                one agent per platform goes and looks (so you don't)
         │
         ▼
   the map                  "these 14 posts are the same story", merged into one
         │
         ▼
   the deep dive            agents chase sources, numbers and critics, for at least 3 rounds
         │
         ▼
   the fact-checky bit      every screenshot is checked before it can lead a card
         │
         ▼
   the ranking              a fixed formula in rank.py. Read it, change it, argue with it
         │
         ▼
   your phone
```

The agents are Claude Code, running on your own computer with your own Claude plan. There's no server of mine in the middle, and I can't see your feed. The long version is in [docs/how-it-works.md](docs/how-it-works.md).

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
| X, Instagram, Reddit and Substack | Sign in spare accounts: [docs/research-accounts.md](docs/research-accounts.md) |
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

## Before you blame me

- **It uses your Claude plan, and a full run is hungry.** A run has no spending cap, only a 3-hour limit. For a small first try, open `claude` in this folder and type `/research rounds 1, hours 0.5`.
- **Social sites don't love robots.** Automated browsing can break their terms and get an account locked. Use spare accounts, never your real one, and decide for yourself. LinkedIn is off by default.
- **It reads, it doesn't post.** The one thing it clicks is follow (or join, or a free subscribe), from the spare accounts, with a daily limit.
- **It can be wrong.** It links its sources, so check before you repeat something at dinner.

## Tests

```sh
python3 -m unittest discover tests
(cd scripts/browser && node --test test/)
```

## License

MIT. Other people's work in here is listed in [THIRD_PARTY.md](THIRD_PARTY.md).

Made by the people behind [CatalEx](https://catalex.co), who should have been working.
