#!/usr/bin/env python3
"""Local knowledge base of X (Twitter) posts.

Storage: one JSON object per line in $X_KB_DIR/posts.jsonl (default ~/.x-knowledge).
Each post is keyed by its status URL; re-ingesting merges new fields and never
drops existing ones.

Reviews live next to it in reviews.jsonl, one per (project, post): a post is stored
once and reused by every project, while each project keeps its own status
(new, relevant, applied, rejected, later), note and dates. The project is
--project, else the git remote of the current directory (owner/repo), else its
folder name.

Commands:
  ingest FILE --source NAME   merge a JSON array of scraped posts
  resolve [--pattern P]       expand short links (t.co by default) to their final URL
  enrich URL FILE             attach detail (thread, repos, verdict, topics) to a post
  search TERM [TERM ...]      rank posts by matching terms (text, card, links, details);
                              hides this project's rejects, flags posts applied elsewhere
                              and records when each shown post was last seen
  review URL --status S       set this project's status (--note, --until for later)
  inbox                       this project's posts to triage: new, relevant, due later
  used URL                    every project that reviewed a post, with its status
  topics                      count enriched posts per topic
  stats                       count posts per source
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MERGED_KEYS = {"url", "links", "sources"}


STATUSES = ("new", "relevant", "applied", "rejected", "later")
TRIAGE = ("new", "relevant")


def kb_dir():
    base = Path(os.environ.get("X_KB_DIR", Path.home() / ".x-knowledge"))
    base.mkdir(parents=True, exist_ok=True)
    return base


def kb_path():
    return kb_dir() / "posts.jsonl"


def reviews_path():
    return kb_dir() / "reviews.jsonl"


def load_reviews():
    path = reviews_path()
    reviews = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                review = json.loads(line)
                reviews[(review["project"], review["url"])] = review
    return reviews


def save_reviews(reviews):
    path = reviews_path()
    tmp = path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for review in reviews.values():
            handle.write(json.dumps(review, ensure_ascii=False) + "\n")
    tmp.replace(path)


def _git(*args):
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def remote_name(remote):
    """owner/repo from an https or scp-style git remote URL."""
    path = remote.rstrip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    if "://" in path:
        path = urllib.parse.urlparse(path).path
    elif ":" in path:
        path = path.split(":", 1)[1]
    parts = [part for part in path.split("/") if part]
    return "/".join(parts[-2:])


def project_name(explicit):
    """--project, else the current directory's git remote, else its folder name."""
    if explicit:
        return explicit
    remote = _git("remote", "get-url", "origin")
    if remote:
        return remote_name(remote)
    top = _git("rev-parse", "--show-toplevel")
    return Path(top).name if top else Path.cwd().name


def today():
    return datetime.now(timezone.utc).date().isoformat()


def load():
    path = kb_path()
    posts = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                post = json.loads(line)
                posts[post["url"]] = post
    return posts


def save(posts):
    path = kb_path()
    tmp = path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for post in posts.values():
            handle.write(json.dumps(post, ensure_ascii=False) + "\n")
    tmp.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def cmd_ingest(args):
    scraped = json.loads(Path(args.file).read_text(encoding="utf-8"))
    posts = load()
    added = 0
    for item in scraped:
        url = item.get("url")
        if not url:
            continue
        existing = posts.get(url)
        if existing is None:
            added += 1
            existing = {"url": url, "sources": [], "ingested_at": now()}
            posts[url] = existing
        for key, value in item.items():
            if key not in MERGED_KEYS and value not in (None, "", [], {}):
                existing[key] = value
        existing["links"] = sorted(set(existing.get("links", [])) | set(item.get("links", [])))
        if args.source not in existing["sources"]:
            existing["sources"].append(args.source)
    save(posts)
    print(f"ingested {len(scraped)} posts, {added} new, {len(posts)} total")


def cmd_enrich(args):
    posts = load()
    if args.url not in posts:
        sys.exit(f"unknown post: {args.url}")
    detail = json.loads(Path(args.file).read_text(encoding="utf-8"))
    posts[args.url].setdefault("details", {}).update(detail)
    posts[args.url]["enriched_at"] = now()
    save(posts)
    print(f"enriched {args.url}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def final_url(url, timeout=10, max_hops=5):
    """Follow redirects hop by hop and return the last URL reached."""
    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _ in range(max_hops):
        request = urllib.request.Request(current, method="HEAD", headers={"User-Agent": "curl/8"})
        try:
            with opener.open(request, timeout=timeout):
                return current
        except urllib.error.HTTPError as error:
            location = error.headers.get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                current = urllib.parse.urljoin(current, location)
                continue
            return current
    return current


def cmd_resolve(args):
    posts = load()
    resolved = 0
    failed = 0
    for post in posts.values():
        mapping = post.setdefault("resolved_links", {})
        for link in post.get("links", []):
            if args.pattern not in link or link in mapping:
                continue
            if resolved + failed >= args.limit:
                break
            try:
                mapping[link] = final_url(link)
                resolved += 1
            except (urllib.error.URLError, OSError, ValueError):
                failed += 1
        if not mapping:
            del post["resolved_links"]
    save(posts)
    print(f"resolved {resolved} links, {failed} failed")


def cmd_topics(_args):
    counts = {}
    for post in load().values():
        for topic in post.get("details", {}).get("topics", []):
            counts[topic] = counts.get(topic, 0) + 1
    for topic, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        print(f"{count}  {topic}")


def haystack(post):
    parts = [post.get("text", ""), post.get("user", ""), " ".join(post.get("links", []))]
    for key in ("card", "media", "resolved_links", "details"):
        parts.append(json.dumps(post.get(key, {}), ensure_ascii=False))
    parts.append(post.get("quote_url", ""))
    parts.append(post.get("transcript", ""))
    parts.append(" ".join(post.get("chapters", [])))
    return " ".join(parts).lower()


def snippet(post):
    return " ".join(post.get("text", "").split())[:200]


def applied_elsewhere(reviews, url, project):
    return sorted(
        p for (p, u), review in reviews.items()
        if u == url and p != project and review["status"] == "applied"
    )


def cmd_search(args):
    project = project_name(args.project)
    reviews = load_reviews()
    terms = [term.lower() for term in args.terms]
    ranked = []
    for post in load().values():
        own = reviews.get((project, post["url"]))
        if own and own["status"] == "rejected":
            continue
        text = haystack(post)
        score = sum(text.count(term) for term in terms)
        hits = sum(1 for term in terms if term in text)
        if hits:
            elsewhere = applied_elsewhere(reviews, post["url"], project)
            ranked.append((hits, bool(elsewhere), score, post, own, elsewhere))
    # Matched terms first; among equals, a post another project already applied wins.
    ranked.sort(key=lambda entry: entry[:3], reverse=True)
    stamp = now()
    for hits, _, _, post, own, elsewhere in ranked[: args.limit]:
        flags = []
        if post.get("details"):
            flags.append("[enriched]")
        if own and own["status"] != "new":
            until = f" until {own['until']}" if own.get("until") else ""
            flags.append(f"[{own['status']}{until}]")
        if elsewhere:
            flags.append(f"[applied in {', '.join(elsewhere)}]")
        flag = "".join(f" {f}" for f in flags)
        print(f"{hits}/{len(terms)} {post['url']}{flag}\n    {snippet(post)}")
        review = own or {"url": post["url"], "project": project, "status": "new", "reviewed_at": None}
        review["last_seen_at"] = stamp
        reviews[(project, post["url"])] = review
    save_reviews(reviews)
    print(f"-- {len(ranked)} matching posts")


def cmd_review(args):
    project = project_name(args.project)
    if args.url not in load():
        sys.exit(f"unknown post: {args.url}")
    if args.status == "later" and not args.until:
        sys.exit("status later needs --until YYYY-MM-DD")
    reviews = load_reviews()
    stamp = now()
    review = reviews.get((project, args.url), {"url": args.url, "project": project})
    review.update(status=args.status, reviewed_at=stamp, last_seen_at=stamp)
    if args.note is not None:
        review["note"] = args.note
    if args.status == "later":
        review["until"] = args.until
    else:
        review.pop("until", None)
    reviews[(project, args.url)] = review
    save_reviews(reviews)
    print(f"reviewed {args.url} in {project}: {args.status}")


def cmd_inbox(args):
    project = project_name(args.project)
    posts = load()
    due = today()
    pending = [
        review for (p, _), review in load_reviews().items()
        if p == project and (
            review["status"] in TRIAGE
            or (review["status"] == "later" and review.get("until", "9999") <= due)
        )
    ]
    pending.sort(key=lambda r: (STATUSES.index(r["status"]), r.get("last_seen_at") or ""))
    for review in pending[: args.limit]:
        post = posts.get(review["url"], {})
        seen = (review.get("last_seen_at") or "")[:10]
        print(f"{review['status']} {review['url']}  seen {seen}\n    {snippet(post)}")
    print(f"-- {len(pending)} to triage in {project}")


def cmd_used(args):
    rows = sorted((r for (_, u), r in load_reviews().items() if u == args.url), key=lambda r: r["project"])
    if not rows:
        print("not reviewed in any project")
        return
    for review in rows:
        date = (review.get("reviewed_at") or review.get("last_seen_at") or "")[:10]
        print(f"{review['project']}  {review['status']}  {date}  {review.get('note', '')}".rstrip())


def cmd_stats(_args):
    posts = load()
    counts = {}
    for post in posts.values():
        for source in post.get("sources", []):
            counts[source] = counts.get(source, 0) + 1
    enriched = sum(1 for post in posts.values() if post.get("details"))
    print(f"{len(posts)} posts ({enriched} enriched) at {kb_path()}")
    for source, count in sorted(counts.items()):
        print(f"  {source}: {count}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest")
    ingest.add_argument("file")
    ingest.add_argument("--source", required=True, choices=["bookmarks", "history", "likes", "youtube", "instagram", "video"])
    ingest.set_defaults(func=cmd_ingest)

    enrich = sub.add_parser("enrich")
    enrich.add_argument("url")
    enrich.add_argument("file")
    enrich.set_defaults(func=cmd_enrich)

    search = sub.add_parser("search")
    search.add_argument("terms", nargs="+")
    search.add_argument("--limit", type=int, default=30)
    search.add_argument("--project")
    search.set_defaults(func=cmd_search)

    review = sub.add_parser("review")
    review.add_argument("url")
    review.add_argument("--status", required=True, choices=[s for s in STATUSES if s != "new"])
    review.add_argument("--note")
    review.add_argument("--until", help="YYYY-MM-DD, required with --status later")
    review.add_argument("--project")
    review.set_defaults(func=cmd_review)

    inbox = sub.add_parser("inbox")
    inbox.add_argument("--limit", type=int, default=50)
    inbox.add_argument("--project")
    inbox.set_defaults(func=cmd_inbox)

    used = sub.add_parser("used")
    used.add_argument("url")
    used.set_defaults(func=cmd_used)

    resolve = sub.add_parser("resolve")
    resolve.add_argument("--pattern", default="t.co/")
    resolve.add_argument("--limit", type=int, default=500)
    resolve.set_defaults(func=cmd_resolve)

    topics = sub.add_parser("topics")
    topics.set_defaults(func=cmd_topics)

    stats = sub.add_parser("stats")
    stats.set_defaults(func=cmd_stats)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
