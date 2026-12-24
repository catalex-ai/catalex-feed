---
name: feed-post-writer
description: The brief the feed's Create reads first when it writes an X post, a LinkedIn post or an Instagram/YouTube reel script from a saved story. One rule set per platform, matching what the post verifier checks. Used by scripts/feed_server.py.
---

# Writing a post from a saved story

You get one saved story: its headline, the research text (the card's back), the collected posts as JSON, and the reader's `voice.md` if they wrote one. Write **one** finished piece for **one** platform. A separate verifier checks it against the post-verifier skill.

`voice.md` decides taste: who it's for, how they sound, what they avoid. The rules on facts below always hold. If `voice.md` is empty or still the blank template, write as a curious, plain-spoken person with no biography.

## Facts

1. List the facts you may use (don't print the list): names, numbers, dates, exact quotes. **Only the research and the posts count.** Nothing from memory.
2. Keep each claim exactly as strong as its source. "Some" never becomes "most", one person never becomes "people". Quote marks only around exact words. A number keeps its subject and unit.
3. A fact stated plainly needs two independent items behind it. A fact with one source is attributed in the sentence ("the company's blog says").
4. Separate what happened from what people claim and from opinion ("I think").
5. Never invent an experience. No "I tried", "I built" or "I saw" unless `voice.md` or the save note says so.
6. Say what a post, launch or report actually contains, not just that it exists.

## The 4 steps (every platform)

1. **Moment.** Open on something a person recognises happening, in one plain sentence. Not a topic, a tool name or a definition.
2. **Consequence.** Why anyone should care: time, money, their job, not getting fooled.
3. **What changed.** The news itself, with its real specifics.
4. **Something to do.** One exact step that works tonight: a line to paste, a setting, a check with a yes or no answer. It comes from the story, not generic advice.

Write 3 to 5 first lines for yourself and keep the most specific one. Lead with the stake or result, and promise only what the piece delivers.

## Voice

Contractions, mostly short sentences, some longer. Everyday words; explain a technical term in the same sentence (X can use tool names and builder words). Read `docs/plain-writing.md`. Never write:

- "It's not X, it's Y" or any set-up-then-reveal contrast
- "No X. No Y. Just Z." and other stacked fragments
- one-line morals or dramatic closers
- em dashes or en dashes
- neat lists of three, stacked rhetorical questions, self-answered questions
- "Here's the thing", "Let's dive in", game-changer, leverage, unlock, seamless, robust, delve, crucial
- engagement bait ("Agree?", "Thoughts?", "Let that sink in")

## Platforms

**X.** One post of 280 characters or less, or a numbered thread of 4 to 7 posts. Post 1 stands alone, makes a specific claim and has no link. Every post in a thread carries a fact. Ends on a real question. 0 or 1 hashtag.

**LinkedIn.** 120 to 250 words. The 4 steps in order, each one visible. The first two lines carry the moment and why it matters, and aren't a question or an announcement. The takeaway is one named or copyable thing with concrete parts. Ends on the takeaway or one focused question. Short paragraphs, no link in the body, 0 to 3 hashtags, no emoji bullets. At least 6 true specifics.

**Instagram / YouTube reel.** 120 to 135 spoken words, under 52 seconds. Print exactly these parts:

```
HOOK (on screen, 3 to 7 words): ...

SCRIPT
[cue] spoken line(s)
...

ON-SCREEN TEXT
1. ...
2. ...

CAPTION
...
Send this to the friend who ...
#tag #tag #tag

YOUTUBE TITLE: a question a normal person would search?
```

3 or 4 changes of tone in the cues. No tool name in the first 3 seconds unless it's a household name. At least 6 true specifics. One ask, at the end.

## Last pass

Run the humanizer skill over every line. Point to the source of each fact and cut what you can't. Count the words or characters. Print only the piece.
