# The research accounts

The feed reads X, LinkedIn, Instagram, Reddit and Substack through its own Chrome window, signed in to accounts you make for it. Don't use your own accounts. These sites limit or ban automated browsing, and an account that does it can be locked. Read each site's terms and decide for yourself; the feed also runs with no accounts at all, on RSS, GitHub trending and the web.

Everything it signs in to stays in `credentials/` in your data folder, which is never part of this repo.

## What each account is for

| Platform | What the research does there |
|---|---|
| X | Reads the "Today's News" panel and its own home timeline, and searches for the day's stories and AI topics. It **follows** the accounts it suggests on your Follow tab, at most 15 a day, so its timeline fills with the right people. |
| LinkedIn | Reads the "LinkedIn News" panel beside the feed and searches posts for the day's topics. It never reads the feed's posts, and never follows or connects. |
| Instagram | Reads its home feed, Explore, and the hashtags and accounts that worked before. It **follows** AI educators and serious AI creators, at most 15 a day, so its feed and Explore fill with educational content. Never memes. |
| Reddit | Reads the top posts of the day in AI subreddits and searches for the day's stories. It **joins** the big AI subreddits, so its home feed carries them. |
| Substack | Reads the trending leaderboard and Notes, and searches for the day's stories. It **subscribes (free)** to the big AI newsletters; it never pays. |

Following, joining and free subscribing are the only things the research ever clicks. Every one of them is paced like a person: the browser scrolls around the page, pauses 5 to 12 seconds, then clicks (about 30 seconds a follow). Accounts under about 100K followers aren't followed.

News sites, RSS feeds and GitHub's trending repos need no account.

## Setting them up

1. Create the accounts with an email address you keep just for this. X, LinkedIn and Instagram may ask for a phone number.
2. Give each one a name and photo, and use it by hand for a few minutes over a couple of days (scroll, read). Brand-new accounts that only run automation get blocked sooner.
3. On LinkedIn, follow a few AI pages yourself (Anthropic, OpenAI, Google DeepMind) so its news panel leans towards AI.
4. Sign in. In Terminal, in the repo:

   ```
   node scripts/browser/research.mjs login all
   node scripts/browser/capture.mjs sync --fresh
   ```

   `login all` opens Chrome and waits up to 5 minutes per site while you sign in (or name one: `login x`). `sync --fresh` hands the new sessions to the research runs.

5. Check: `node scripts/browser/research.mjs status` should say `true` for every site.

Nobody else types the passwords. Claude never sees or asks for them; the session stays in that Chrome profile on this Mac.

LinkedIn starts switched off. To turn it on, copy `config/research-sources.json` into `config/` in your data folder and take `linkedin` out of `off_platforms`.

## If a platform blocks an account

The run notices a signed-out site and skips it, and the end report says so. Sign in again with `node scripts/browser/research.mjs login <site>`, then `node scripts/browser/capture.mjs sync --fresh`. If X stops a follow, the run stops following for the day.

The accounts the research follows on X and Instagram are listed in `research/following.json` in your data folder.
