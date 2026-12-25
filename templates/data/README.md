# scrollsitter-data

The private half of [ScrollSitter](https://github.com/catalex-ai/scrollsitter): everything it collected and everything that's personal. **Keep this repo private.**

| Where | What |
|---|---|
| `research/days/` | each day's posts, stories and ranked feed |
| `research/profiles/` | what each reader saved, read and drafted |
| `research/*.json` | follow suggestions, who the research accounts follow, searches that worked |
| `credentials/config.json` | the feed key (the `?t=` in the link you open) |
| `credentials/research-browser*/` | signed-in Chrome sessions. On this computer only, never pushed |
| `about.md` | who the feed is for (the About you tab). Made the first time you save it |
| `voice.md` | how you sound, for the posts it drafts |
| `config/` | your versions of the app's `config/*.json` files. A file here replaces the app's |
| `skills/` | your versions of the writing skills (`skills/feed-post-writer/SKILL.md`, `skills/post-verifier/SKILL.md`) |

Save and push it with `./feed sync`, run from the app's folder.
