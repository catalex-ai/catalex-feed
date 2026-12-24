# ScrollSitter

**Your own AI news feed. Agents do the scrolling, you read a short stack of cards.**

[Quick start](#quick-start) · [How it works](#how-it-works) · [Ranking](#how-stories-are-ranked) · [Platforms](#supported-platforms) · [Make it yours](#make-it-yours) · [Usage terms](#simple-usage-terms)

<img src="docs/images/hero.png" alt="Three phones showing the feed: a stack of story cards, the back of a card with the research, and a draft post" width="100%">

## Why I built it

I was tired of the algorithm.

Every time I opened an app to catch up on AI, I got the same upselling and the same creators selling the exact same thing. The recommendations kept showing me more of what I'd already seen. I was scrolling a lot and not learning anything new.

Then there's the hype. Every new product gets its own cycle, and for a week it's all anyone posts about. It's hard to look past what's being pushed at you when it's the only thing on your screen. And the algorithm is happy with that, because its job is to keep me scrolling, not to tell me when I'm caught up.

So I decided to build my own.

Keeping up properly takes about 3 hours of scrolling. Now AI agents spend those 3 hours for me. They go through X, LinkedIn, Instagram, Reddit, Substack, newsletters, GitHub and the web, work out what's actually new, and turn it into a stack of cards on my phone.

I use it every day. I scroll for about 10 minutes, get most of my updates, and then the cards run out and I get on with my day.

A lot of people asked me if they could use it too, so here it is.

## What you get

- **Cards.** One story per card, led by a real screenshot of the post or page it came from, and ranked by reach, freshness and fit.
- **Flip.** The back of a card tells you what happened, why it matters and what people are saying, with links. You can ask it questions.
- **Dig deeper.** Send an agent back out for more on any story.
- **Create.** Turn a saved story into a draft for X or LinkedIn, or a reel script. A second agent checks every draft against the sources.
- **Follow.** Accounts worth following, each with a reason.

<table>
<tr>
<td width="25%"><img src="docs/images/feed-light.png" alt="The feed: a card about a robot dog that helps with the crossword" width="100%"></td>
<td width="25%"><img src="docs/images/flip-light.png" alt="The back of the card: where it was found, why it fits and what happened" width="100%"></td>
<td width="25%"><img src="docs/images/draft-light.png" alt="A saved story with a draft post for X" width="100%"></td>
<td width="25%"><img src="docs/images/follow-light.png" alt="Suggested accounts to follow, each with a reason" width="100%"></td>
</tr>
<tr>
<td align="center"><b>Cards</b><br>One story each, ranked</td>
<td align="center"><b>Flip</b><br>What happened and why it matters</td>
<td align="center"><b>Create</b><br>A first draft for you to edit</td>
<td align="center"><b>Follow</b><br>Who's worth it, and why</td>
</tr>
</table>

<sub>Screenshots show the real app with made-up stories.</sub>

## Quick start

You need a Mac with [Claude Code](https://claude.com/claude-code) (signed in), Python 3.10 or newer, Node 20 or newer, and Google Chrome.

```sh
git clone https://github.com/catalex-ai/scrollsitter.git
cd scrollsitter
npm ci --prefix scripts/browser
./feed init      # makes your private data folder
./feed doctor    # tells you what's missing and how to fix it
./feed serve     # prints the link to your feed
```

Open the link, add your name and tap **Start research**. Your feed stays empty until the first stories are ready, and a full run can take up to 3 hours. For a quicker first look, open `claude` in this folder and type:

```text
/research rounds 1, hours 0.5
```

Claude Code asks before it runs a command or opens a site. Say yes to the `./feed` and `scripts/browser` ones and it'll carry on.

It works straight away with RSS, GitHub trending and the web. A short test run on a new setup, with no accounts, made 26 cards in 13 minutes.

### Add X, Instagram, Reddit and Substack

These need an account each, so make spare ones first. Then run:

```sh
./feed login
```

Chrome opens and takes you through the sites one by one. Sign in to each as usual, or press Enter in the terminal to skip it. At the end it lists what's signed in, and the next research run uses those accounts. You can run it again at any time: it only asks about sites that aren't signed in. For just one, name it: `./feed login x`.

The **Status** tab in the app shows each account, when you last signed in, and when research last fetched from it and used it. It also shows the Lark login that newsletters are read with, and when that ends. A red dot means an account needs you. On the Mac you can sign in from there too.

### Make it yours

The **About you** tab says who the feed is for: who you are, what you want more of, what you want less of, and the subjects to search for. It starts out written for people who work with AI. Change it to anything (a bakery, a bank, a football club) and switch the built-in AI sources off if you don't want them. The next run uses it. How the research is done stays the same for everyone.

If a run breaks partway (the internet drops, the Mac sleeps), a red dot shows on the refresh button. **Continue** picks up where it stopped, **Repair** retries only the parts that failed, and **Start fresh** begins again. This works for a day after the run started.

### Optional extras

| To get | Do this |
|---|---|
| The feed on your phone | Set up Tailscale: [docs/phone.md](docs/phone.md) |
| X, LinkedIn, Instagram, Reddit and Substack | Run `./feed login` and sign in with spare accounts: [docs/research-accounts.md](docs/research-accounts.md) |
| Reel transcripts and voice notes | `brew install yt-dlp ffmpeg` and `uv tool install --python 3.13 mlx-whisper` (Apple silicon) |
| A feed about your own subjects | Fill in the **About you** tab, or `about.md` in your data folder |
| Drafts that sound like you | Fill in `voice.md` in your data folder |

## How it works

<img src="docs/images/workflow.png" alt="Posts from X, LinkedIn, Instagram, Reddit, Substack, RSS, newsletters, GitHub and the web go through five steps: sweep, map, dig, check and rank. The result is a stack of cards on your phone." width="100%">

You own your feed. Everything it needs is in this repo, and it runs standalone on your own computer. The agents are Claude Code, on your own Claude plan.

### The full run

This is what happens after you tap **Start research**. The label on each step shows who does it: plain code, or a Claude model.

<img src="docs/images/research-run.png" alt="The full run in four parts. 1, Collect: start from RSS, newsletters, GitHub trending and news panels, sweep each platform, then map posts into stories. 2, Dig, for 3 to 6 rounds and up to 3 hours: read the linked pages, update the stories, find the gaps, chase them, and repeat. 3, Rank: a formula scores each story and builds your feed. 4, Open: flip a card and ask about it, or create a draft and have it verified." width="100%">

The details for each agent are in [docs/how-it-works.md](docs/how-it-works.md).

### How stories are ranked

Claude judges a few things about each story, like how much you'd want it, going by your About you tab. The order then comes from a formula, not from a model.

<img src="docs/images/formula.png" alt="The score is interest times the square root of virality, times freshness cubed, times angle, sources, momentum and trending. Signal weights: saves and quotes 1.5, views, reposts and comments 1, likes and the top reply's likes 0.5. News stays fresh for 12 hours if it is breaking, 24 for launches and funding, 48 for regulation and opinion, 72 for reports and explainers. Full tables are in docs/ranking.md." width="100%">

I landed on these defaults after a lot of trial and error. They live in [`config/research-ranking.json`](config/research-ranking.json), and you can change any of them. Tap the score on a card to see how it was worked out, or read every number in [docs/ranking.md](docs/ranking.md).

### Tune it to your taste

The defaults work well for me. To fit them to you, open `claude` in this folder and type:

```text
/hill-climb
```

You grade some stories from days you've already collected. It then changes one number at a time, keeps only what brings the feed closer to your picks, and checks the result on days it didn't use. It runs no new research, and it asks you before saving anything.

If you find numbers that work better, please [share them](https://github.com/catalex-ai/scrollsitter/issues/new/choose). I'd love to try them.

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

Missing one you use? [Open an issue](https://github.com/catalex-ai/scrollsitter/issues/new/choose) and tell me.

## Make it yours

The feed covers AI by default, and it can cover anything. Copy a file from `config/` into the `config/` folder in your data folder and edit the copy. Your copy is used instead of the default.

| File | What it controls |
|---|---|
| `research-sources.json` | RSS feeds, subreddits, searches, hashtags and limits |
| `research-ranking.json` | How stories are ranked |
| `research-models.json` | Which Claude model does which job |

To change the topic, also edit the agents' instructions in `.claude/agents/`, which mention AI.

## Your data

This repo holds only the app. Everything it collects goes in a separate folder next to it, along with your saves, drafts, feed key and sign-ins.

```text
somewhere/
├── scrollsitter/         the app (this repo)
└── scrollsitter-data/    your data, private to you
```

To back it up, give that folder its own **private** GitHub repo and run `./feed sync`. It won't push to a GitHub repo unless it's private, and it never pushes your browser sign-ins. To keep the folder somewhere else, set `FEED_DATA=/path/to/it`.

## Simple usage terms

I'm sharing this because it helps me every day, and I hope it helps you too. It's free to use, change and share. A few things that will help you get the most out of it:

- **Start small.** It runs on your own Claude plan, and a full run uses a lot of it. There's a 3-hour limit but no spending limit, so try a short run first.
- **Use spare accounts for social sites.** Automated browsing can go against a site's terms, and an account can get locked. Please don't use your main one, and read each site's terms before you decide. LinkedIn is the strictest, so it's off until you turn it on.
- **Nothing gets posted for you.** It reads, and it writes drafts you can edit. The only thing it does on social sites is follow accounts, join subreddits and take free subscriptions, from your spare accounts, with a daily limit.
- **Check before you share.** AI gets things wrong sometimes. Every story links to its sources, so have a quick look first.
- **It comes as it is.** I built it for myself and I'm still improving it, so there are no guarantees. If you get stuck, [open an issue](https://github.com/catalex-ai/scrollsitter/issues/new/choose) and I'll try to help.

## Contributing

Enhancements are welcome. For a new platform, a better way to rank stories or a bug, [open an issue](https://github.com/catalex-ai/scrollsitter/issues/new/choose) and tell me what you'd like and how you'd use it. Pull requests are only open to the CatalEx team for now, but you're free to fork the repo and make it your own.

To run the tests:

```sh
python3 -m unittest discover tests
(cd scripts/browser && node --test test/*.test.mjs)
```

## License

[MIT](LICENSE)

---

Made by the people behind [CatalEx](https://catalex.co). We're a lean team, and we want to help you get more out of your life by letting AI do the work that's worth handing over. If that sounds good to you, [come say hi](mailto:aditi@catalex.co).
