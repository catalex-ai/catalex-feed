# How stories are ranked

Claude judges a few things about each story: how much you'd want it, going by your **About you** tab, whether there's an angle, what kind of story it is, which platforms it suits and whether it's confirmed. Plain code then works out the score, so the same story with the same numbers always gets the same score.

```
score = interest × √virality × freshness³ × angle × sources × momentum × trending
```

| Part | What it asks | Default |
|---|---|---|
| **Virality** | How far did its 3 strongest posts travel? | 0 to 1. Up to 50% extra for a post that did far better than its account usually does. Counts in full once it's on two social platforms |
| **Interest** | Would you want it, going by About you? | 0 to 10, scaled to 0 to 1. At 0 it's hidden |
| **Freshness** | How long ago did it happen? | Halves by the end of the story's window, then drops fast. Cubed, so new things win |
| **Angle** | Is there something you could add to it? | Yes 1, no 0.3 |
| **Sources** | How many separate people or sites carry it? | One 0.6, two 0.8, three or more 1. Unconfirmed × 0.85, a hoax is hidden |
| **Momentum** | Is it still growing at the end of the run? | 0.85 to 1.25 |
| **Trending** | Is it on a platform's own trending list? | 1 to 1.5 |

## What counts as viral

Each number is compared with a good post on that platform (on X that's 100K views or 2,000 likes), then weighted:

| Saves | Quotes | Views | Reposts | Comments | Likes | Likes on the top reply |
|---|---|---|---|---|---|---|
| 1.5 | 1.5 | 1 | 1 | 1 | 0.5 | 0.5 |

## How long a story stays fresh

The time on X. Doubled for LinkedIn and Instagram, where posts live longer:

| Breaking news, conferences | Launches, funding | Regulation, opinion | Reports, explainers | Evergreen |
|---|---|---|---|---|
| 12 hours | 24 hours | 48 hours | 72 hours | 30 days, but × 0.35 so news comes first |

## Your feed

Each story is scored for X, LinkedIn and Instagram, and the feed uses its best one. It also learns a little from you: saving a kind of story moves that kind up, and archiving moves it down. Tap the score on any card to see how it was worked out.

The number on a card is the score on a 0 to 1 scale that's easier to read, where every 0.2 lower means ten times less relevant.

## Changing the numbers

All of them are in [`config/research-ranking.json`](../config/research-ranking.json), and the formula is in [`scripts/research/rank.py`](../scripts/research/rank.py). Copy the config file into `config/` in your data folder and edit the copy, or run `/hill-climb` in `claude` to fit them to your taste. To re-rank a day you already have, run `./feed research feed --day <day>`.

## How the defaults were found

Claude Opus graded the stories from two saved days, and the numbers were tuned over three rounds to get closer to those grades. What came out of it:

- Freshness counts three times, and evergreen stories are held back to 0.35.
- LinkedIn and Instagram stories stay fresh about twice as long as on X.
- One other idea made no measurable difference, so it's off: `live_boost`.

The weights for quotes and top-reply likes, the boost for posts that beat their account's usual views, and the trending boost were added later. They haven't been tested against grades yet.

### Interest, from About you

This part came later, when the reader's taste moved out of the research rules and into the **About you** tab. It was tested on one day (24 December 2026, 118 stories) with four made-up readers: someone who works with AI (the starting text), a bank's head of security, a video creator who teaches small businesses, and an investor. Two Claude Opus graders per reader scored the headlines without seeing the feed. "Closeness" is how near the top 10 is to those grades (NDCG), where 1 is perfect and a shuffled list gets 0.2 to 0.3.

| How stories are ordered | Works with AI | Security | Creator | Investor |
|---|---|---|---|---|
| Before: one taste for everyone, 0 to 3 | 0.62 | 0.35 | 0.14 | 0.36 |
| Hacker News style (reach and age only) | 0.60 | 0.34 | 0.36 | 0.28 |
| About you, 0 to 3 | 0.71 | 0.70 | 0.85 | 0.71 |
| About you, 0 to 10 | 0.79 | 0.65 | 0.76 | 0.81 |
| **About you, 0 to 10, interest counts in full** (`audience_power` 2) | **0.81** | **0.76** | **0.84** | **0.86** |
| About you, 0 to 10, rank fusion | 0.83 | 0.86 | 0.91 | 0.88 |

The choice was made on the first two readers and checked on the last two. Leaning on interest even harder scored higher still, but the graders only saw headlines, so they couldn't reward fresh or widely shared stories. The milder setting keeps those in.

Treat this as a rough guide: it's one day, the readers are made up, and Opus graded them, not people. In the full judging step, which also dates every story, the first reader got 0.73 and the creator 0.72. `/hill-climb` fits the numbers to your own grades.

`bar` went from 0.12 to 0.04 with the new scale, so about as many stories count as strong as before. `virality_unknown` is used when nothing found that day shows any counts, as when only news sites are read.
