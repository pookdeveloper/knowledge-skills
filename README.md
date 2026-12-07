# knowledge-skills

Claude Code skills that turn personal sources (saved X posts, and more to come) into a local
knowledge base, then research that knowledge base from whichever repository you are working in.

The knowledge base lives outside every repository. Each repository only receives the research
document written for its own topic.

## Skills

| Skill | Source | What it does |
|---|---|---|
| [`x-knowledge`](skills/x-knowledge/SKILL.md) | X bookmarks, history, likes (logged-in Chrome, no API key) | Syncs posts to `~/.x-knowledge/posts.jsonl`, finds the ones relevant to the current repo, opens their threads and linked repos, writes `docs/research/x-<topic>.md` |
| [`video-knowledge`](skills/video-knowledge/SKILL.md) | YouTube, Instagram, any yt-dlp site, local files | Captions or local Whisper transcript, one frame per scene plus a contact sheet under `~/.x-knowledge/media/`, merged into the same knowledge base |

All skills share one knowledge base, so researching a repo finds X posts and videos on the same topic together.

Each item is stored once and reused by every repo. Triage is per repo (`~/.x-knowledge/reviews.jsonl`):
`new`, `relevant`, `applied`, `rejected` or `later` (with a date), plus when it was reviewed and last seen.
A post rejected in one repo still shows up in the others, and a post applied in one repo is flagged and
ranked first when another repo researches the same topic. Repos are identified by their git remote, so
clones and worktrees share their triage.

## Install

```bash
npx skills add pookdeveloper/knowledge-skills
```

The [`skills`](https://github.com/vercel-labs/skills) CLI asks whether to install for the
current project or globally (`-g` installs globally without asking) and which agents to link,
and pins the commit in the project's `skills-lock.json`. Install one skill with
`-s x-knowledge` or `-s video-knowledge`; list them with `--list`.

While developing, install from your clone instead: `npx skills add ./knowledge-skills`.

## Update

Installed skills do not update on their own. Pull the latest version with:

```bash
npx skills update -g
```

Add `--discover` to also install skills added to this repo since your last install:

```bash
npx skills update -g --discover
```

Drop `-g` to update project-level installs instead.

## Usage

Ask Claude Code in plain language; the skills trigger in English or Spanish.

`x-knowledge` (needs Chrome with the Claude in Chrome extension and an X session already logged in):

```text
Sync my X bookmarks into the knowledge base
```

```text
Research my saved X posts that are relevant to this repo
```

```text
Which X posts are still pending review in this project?
```

`video-knowledge`:

```text
Transcribe this YouTube video and add it to the knowledge base: https://youtube.com/watch?v=...
```

```text
Extract the key frames from this Instagram reel and document what they show: https://instagram.com/reel/...
```

## Requirements

- Claude Code with the Claude in Chrome extension running in Google Chrome.
- Python 3.9+ (standard library only).
- For `video-knowledge`: `yt-dlp`, `ffmpeg` (7+; uses `-fps_mode`) and, for videos without captions,
  local Whisper on Apple Silicon: `uv tool install mlx-whisper`.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Adding a skill

Create `skills/<name>/SKILL.md` with the frontmatter used by `x-knowledge`, keep scripts under
`scripts/` and page or template files under `assets/`, add tests under `tests/`, list it in the
table above, and reinstall with `npx skills add <path to this repo>`.

## Related projects

Checked on 2026-12-06. None of these research a knowledge base per repository topic, which is
what this repo adds.

| Project | Approach |
|---|---|
| [korbenmeteo/x-bookmarks-triage](https://github.com/korbenmeteo/x-bookmarks-triage) | Claude skill: bookmarks from logged-in Chrome into a markdown/Obsidian vault, triage and weekly digest |
| [alexknowshtml/smaug](https://github.com/alexknowshtml/smaug) | Bookmarks to markdown with Claude Code analysis, via the bird CLI |
| [viperrcrypto/Siftly](https://github.com/viperrcrypto/Siftly) | Self-hosted Next.js app with AI categorization and mindmap |
| [AdityaVG13/TweetKB](https://github.com/AdityaVG13/TweetKB) | Python CLI, SQLite KB, collects from a logged-in browser |
| [MGerardLoveable/xtreme-bookmarks](https://github.com/MGerardLoveable/xtreme-bookmarks) | CLI with SQLite FTS5, wiki generation and agent memory |
| [jimbohedz/x-bookmark-miner](https://github.com/jimbohedz/x-bookmark-miner) | Scraper to markdown KB with article and video transcript extraction |
| [Hidden-Leaf-Networks/x-skill](https://github.com/Hidden-Leaf-Networks/x-skill) | Claude Code skill using the paid X API, SQLite cache, research briefs |
| [prinsss/twitter-web-exporter](https://github.com/prinsss/twitter-web-exporter) | Userscript exporting bookmarks to JSON/CSV/HTML |
