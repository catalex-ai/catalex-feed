# How stories are ranked

Claude judges a few things about each story: how much people in tech would care, whether there's an angle, what kind of story it is, which platforms it suits and whether it's confirmed. Plain code then works out the score, so the same story with the same numbers always gets the same score.

```
score = √(virality × audience) × freshness³ × angle × sources × momentum × trending
```

| Part | What it asks | Default |
|---|---|---|
| **Virality** | How far did its 3 strongest posts travel? | 0 to 1. Up to 50% extra for a post that did far better than its account usually does. Counts in full once it's on two social platforms |
| **Audience** | Would people who work in tech care? | 0 to 3, scaled to 0 to 1 |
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
- Two other ideas made no measurable difference, so they're off: `audience_power` and `live_boost`.

The weights for quotes and top-reply likes, the boost for posts that beat their account's usual views, and the trending boost were added later. They haven't been tested against grades yet.
