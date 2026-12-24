# How the research run works

What happens when you tap **Start research** on the phone.

## The whole run

```
 START (phone: Start research → the Mac)
   │
   ▼
 ┌────────────────────────── 1. STARTING POINTS (code, no model) ──────────────────────────┐
 │  newsletters (optional) · RSS · GitHub trending · X "Today's News"                       │
 │  LinkedIn news panel · the search memory (hashtags, searches, accounts that worked)      │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
 ┌──────────────────────── 2. ROUND 0: THE SWEEP (6 Sonnet agents at once) ──────────────────┐
 │   X     LinkedIn    Instagram    Reddit    Substack    web news                           │
 │   each: search the day's leads first, then its feeds; capture the most viral posts        │
 │   (the research accounts follow the right people, so their feeds are good sources)       │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
 ┌──────────────────────────── 3. MAP (Opus) ────────────────────────────────────────────────┐
 │   posts → stories ("topics"), duplicates merged, gaps listed, ranked by virality          │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
 ┌──────────────────────── 4. READ THE LINKED PAGES (map-reduce) ────────────────────────────┐
 │   code opens every link in the stories' posts (rendered browser + Readability)            │
 │        │                                                                                  │
 │        ▼                                                                                  │
 │   Opus sees a card per page (site · title · words · 300-char preview)                     │
 │        │  marks: required / skip          ◄── never opens the page                        │
 │        ▼                                                                                  │
 │   Haiku reads each required page in full → summary ≤ 300 words, saved to the story        │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
 ┌──────────────────────── 5. DEEP LOOP (at least 3 rounds, up to 6, ≤ 3 h) ─────────────────┐
 │                                                                                           │
 │   Opus reads each important story's posts + page summaries                                │
 │        │  "what angle is missing?" (source · critics · numbers · effect on people)        │
 │        ▼                                                                                  │
 │   Sonnet topic agents (6 at a time), one per story or new lead                            │
 │        │  search platforms + web, register pages by card, capture key posts               │
 │        ▼                                                                                  │
 │   step 4 again (code reads → Opus marks → Haiku summarises)                               │
 │        │                                                                                  │
 │        ▼                                                                                  │
 │   re-map, check screenshots (Haiku), save leads to the search memory                      │
 │        │                                                                                  │
 │        └──► new important story or useful lead?  yes ──► next round                       │
 │                                                   no (after round 3) ──► stop             │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
 ┌──────────────────────── 6. FOLLOWS · RANK · FEED ─────────────────────────────────────────┐
 │   follow suggestions (+ the research accounts follow them, paced like a person)           │
 │   rank by virality → new cards on top of the feed (nothing old is removed)                │
 └──────────────────────────────────────────┬───────────────────────────────────────────────┘
                                            ▼
                  ON THE PHONE, later, per card you open:
   flip (Sonnet writes the card back from posts + summaries) → ask (same session, + web)
   save → Create (Opus writer) → verifier (fresh Opus) → fixes (writer's own session)
```

## Which agents are continued

A new agent starts from nothing: it reads the story's posts and summaries again and may repeat searches that already failed. So within a run, the agent that did the earlier work is continued (SendMessage) and gets only what's new. The prompt cache makes its earlier context cheap. The run notes each agent's id in `run.json` (`./feed research run --agent topic:<story>=<id>`).

| Agent | Before | Now | Why |
|---|---|---|---|
| **Topic agent** (Sonnet), one per story | new agent every round | **the same agent for that story** in later rounds, sent just the new gaps | It already knows what it searched, which pages it found and which were dead ends. Biggest saving. |
| **Page summariser** (Haiku) | new agent per batch of pages | **one Haiku per story**, continued for that story's new pages | Its next summary can say what's new instead of repeating what the story's earlier pages said. |
| **Mapper** (Opus) | re-reads the whole pool every round | **one mapper for the run**, later rounds send only the new items | Re-reading everything each round is the most wasted reading in the run. |
| **Platform agent** (Sonnet) | only in round 0 | **reuse it** when a later round needs a search on its platform | It knows that platform's pages, what it already captured, and its page budget. |
| Card back → Ask | already reused | same | Ask continues the session that wrote the card back. |
| Create → fixes → Revise | already reused | same | The writer fixes and revises in its own session. |
| **Verifier** (Opus) | fresh every time | **stays fresh** | Its job is to judge with no attachment to the draft. Reusing it would weaken the check. |
| **Screenshot checker** (Haiku) | fresh | stays fresh | Each check is tiny and independent; nothing to carry over. |
| The run itself (Opus) | one session for the whole run | same | It's already continuous. |

Limits on reuse:
- **Within one run only.** A new day starts fresh agents. What carries over between days is the search memory (hashtags, searches and accounts that worked) and the saved summaries.
- **At most 3 rounds per continued agent.** After that its context is long enough that a fresh agent with a short handover note is cheaper.
- A continued agent gets only what's new (the new gaps, the new pages), never the whole brief again.


## Who reads what

| Model | Reads | Never reads |
|---|---|---|
| Haiku | full pages (to summarise), screenshots (to check) | |
| Sonnet | posts, page cards, page summaries, search results | full pages |
| Opus | stories, posts, page cards, page summaries | full pages |
