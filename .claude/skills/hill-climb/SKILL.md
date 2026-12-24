---
name: hill-climb
description: Tunes the feed's ranking to the reader's own taste by hill climbing the numbers in research-ranking.json against graded stories from days already collected. Use for "/hill-climb", "tune my feed", "tune the ranking", "the feed ranks the wrong things first", or "make the feed more like what I'd pick". Runs no new research and changes nothing until the reader says yes.
---

# /hill-climb: tune the ranking to one person's taste

The default numbers were found this way: stories from saved days were graded blind, one number was changed at a time, and a change stayed only if the order got closer to the grades. This skill repeats that with the reader's grades.

`scripts/research/climb.py` does all the arithmetic. Don't write your own scorer, and don't change `rank.py`, `climb.py` or any saved day. Talk in plain words: say "how close the feed is to your picks", not NDCG.

## 1. Check there's enough to work with

```sh
python3 scripts/research/climb.py check
```

It needs at least one saved day. With fewer than 3 days, say now that the result will be a rough guess, and offer to wait. Days that don't match their feed are fine; they were ranked with other numbers.

## 2. Get their grades

```sh
python3 scripts/research/climb.py sample --n 40
```

Each line is a key, a headline, `[unconfirmed]` if nobody has confirmed the story, and sometimes an angle. The list is blind on purpose: never tell them a story's score, rank or place in the feed before they've graded it.

Show 10 headlines at a time, numbered 1 to 10, without the keys. Keep the unconfirmed marks. Ask for one grade each, and accept a quick reply like "3 0 1 2 2 0 3 1 1 0":

- **3** I'd be annoyed to miss it
- **2** good
- **1** fine
- **0** skip

Save each batch as soon as they answer:

```sh
python3 scripts/research/climb.py grade --by me <<'END'
2026-01-31:some-story 3
2026-01-31:another-story 0
END
```

Grades are kept, so they can stop and carry on another day; `sample` leaves out what they've already graded. Never fill in or guess a grade for them. Try for 30 or more.

## 3. Two Opus judges, for more grades (optional)

More grades make the result steadier. Offer this, and say it uses some of their Claude plan. Skip it if they'd rather not.

1. Pick 10 of their graded stories, a mix of 0 to 3, as examples of their taste.
2. Run `sample --n 100 --by opus-1 --seed 2` and take the 10 examples out of the list.
3. Start two separate Agent runs with `model: opus`. Give each only the examples with their grades, the list, and the meaning of 0 to 3. Ask for one `<key> <grade>` line per story. Don't tell them there's a second judge, what the feed scored, or which stories the reader also graded.
4. Save them with `grade --by opus-1` and `grade --by opus-2`, then run `python3 scripts/research/climb.py agree`.

Use a judge only if it orders stories the way the reader does in 75% of pairs or more. Leave a weaker one out of the climb with `--without opus-2`. If the two judges give the same grades almost everywhere, say so: that's one opinion, not two. Where the reader graded a story, their grade always wins.

If they don't want to grade at all, the two judges can work alone, without examples. Say plainly that this tunes the feed to Opus's taste, not theirs.

## 4. Climb

```sh
python3 scripts/research/climb.py climb
```

It makes up to 3 rounds over the numbers, trying each one 25% lower and 25% higher, and keeps a change only if the tuning days clearly improve. Every third graded day is held out: the climb never sees it, and there's no proposal unless those days get better too.

Run it once per set of grades. Don't rerun with other settings until something passes. That fits the held-out days too, and then they prove nothing.

## 5. Show it, then ask

Tell them, in this order:

1. How close the feed was to their picks before and after, on both the tuning days and the held-out days.
2. A table of each changed number: old, new, and what it means for their feed in a few words.
3. Which stories moved in or out of the latest day's top 10.
4. The numbers that made no difference on these days. They were left alone.

If there's no proposal, say the current numbers already fit as well as this test can tell, and stop. That's a good result too.

Ask if they want to use the new numbers. Only after a clear yes:

```sh
python3 scripts/research/climb.py apply
```

It saves them as `config/research-ranking.json` in the data folder and keeps a dated copy of the old file in `tuning/`. New runs use it. To see it on a day they already have, run `./feed research feed --day <day>`. To go back, copy the dated file over it, or delete it to return to the defaults.
