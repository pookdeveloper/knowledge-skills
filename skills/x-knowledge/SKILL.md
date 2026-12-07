---
name: x-knowledge
description: "Trigger: X posts, Twitter bookmarks, posts guardados, base de conocimiento X, investiga mis posts. Sync saved X posts to a local KB and research the ones relevant to the current repo."
license: Apache-2.0
metadata:
  author: "pookdeveloper"
  version: "1.0"
---

## Activation Contract

Use when the user wants to sync their saved X posts, or research which saved posts matter for the repo they are in.

## Hard Rules

- Browser: Claude in Chrome in Google Chrome (Vivaldi loses the tab group). With several browsers connected, ask which one and `select_browser`.
- The user logs in to X. Never type credentials, like, repost, reply or follow.
- KB lives outside repos: `python3 ~/.claude/skills/x-knowledge/scripts/kb.py` (`$X_KB_DIR`, default `~/.x-knowledge`). Never write it into a repo.
- Classify promotions (referral links, Telegram groups, "$X → $Y" claims, no code) as not worth pursuing; say so.
- Research output goes to the current repo under `docs/research/x-<topic>.md`, in English, with post and repo URLs.

## Decision Gates

| Situation | Action |
|---|---|
| `kb.py stats` shows 0 posts, or user asks to sync | Run Sync, then Research |
| KB has posts | Research only; offer a sync if the newest `ingested_at` is over 7 days old |
| Post already `[enriched]` | Reuse its details; do not reopen it |
| Post flagged `[applied in <project>]` | Already used elsewhere: read its `kb.py used <url>` notes first, it is a strong candidate |
| Post `[relevant]` or `[applied]` here | Already triaged for this repo; reuse it, do not ask again |
| User asks what is pending here | `kb.py inbox` |

## Execution Steps

Sync (default source `bookmarks`; also `history`, `likes`):
1. `tabs_context_mcp`, navigate to `x.com/i/bookmarks`; if not logged in, ask the user to log in and stop.
2. Run `assets/scrape.js` repeatedly until `idle` is 3.
3. Run `assets/dump.js` per slice, `get_page_text`, write each slice to scratchpad JSON, `kb.py ingest <file> --source <src>`. Reload the page.
4. `kb.py resolve` to expand `t.co` links to their real URLs (no browser needed).

Research:
1. Infer the repo topic from README, manifest and `CLAUDE.md`; derive 10–20 search terms (EN and ES). Check `kb.py topics` for topics already tagged.
2. `kb.py search <terms>`; pick candidates by relevance, not term count.
3. For each candidate not enriched, extract everything it points to:
   - Open the post and run `assets/thread.js`: author thread and author replies (repo links often sit there).
   - GitHub links: `gh repo view` (stars, license, last push) and the README.
   - X article (`article_url` or `article: true`): read it with `get_page_text`.
   - Video links (YouTube, Instagram, native X video): the `video-knowledge` skill (transcript + key frames). Other articles: WebFetch.
   - `quote_url`: open it when the quoted post carries the substance.
4. `kb.py enrich <url> <json>` with `{"summary","repos","verdict","topics":[...]}`; topics are short, reusable, lowercase.
5. Write the research doc: worth evaluating (what, fit, caveats), not worth pursuing (table), recommendation.
6. Record this repo's triage, never another repo's: `kb.py review <url> --status relevant|rejected` for each candidate (`--note` with the one-line fit or the reason). When the user confirms something was used here, `--status applied --note "<where>"`; to revisit later, `--status later --until YYYY-MM-DD`.

Triage (posts are shared by every repo; each repo keeps its own status):
- `search` hides this repo's `rejected` posts, records `last_seen_at`, and marks posts it shows for the first time as `new`.
- `inbox` lists this repo's `new`, `relevant` and due `later` posts; `used <url>` lists every repo that reviewed a post.
- The repo is detected from the git remote (`owner/repo`), so worktrees and clones share their reviews; pass `--project` to override.

## Output Contract

Posts scanned and matched, the doc path, top candidates with one-line fit, and one question about the next step.

## References

- `scripts/kb.py` — KB commands: ingest, resolve, enrich, search, review, inbox, used, topics, stats.
- `assets/scrape.js` (timeline: text, links, card, quote, media, article), `assets/dump.js` (bulk read), `assets/thread.js` (one post: author thread and replies).
