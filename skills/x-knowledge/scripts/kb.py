#!/usr/bin/env python3
"""Local knowledge base of X (Twitter) posts.

Storage: one JSON object per line in $X_KB_DIR/posts.jsonl (default ~/.x-knowledge).
Each post is keyed by its status URL; re-ingesting merges new fields and never
drops existing ones.

Commands:
  ingest FILE --source NAME   merge a JSON array of scraped posts
  resolve [--pattern P]       expand short links (t.co by default) to their final URL
  enrich URL FILE             attach detail (thread, repos, verdict, topics) to a post
  search TERM [TERM ...]      rank posts by matching terms (text, card, links, details)
  topics                      count enriched posts per topic
  stats                       count posts per source
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MERGED_KEYS = {"url", "links", "sources"}


def kb_path():
    base = Path(os.environ.get("X_KB_DIR", Path.home() / ".x-knowledge"))
    base.mkdir(parents=True, exist_ok=True)
    return base / "posts.jsonl"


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


def cmd_search(args):
    terms = [term.lower() for term in args.terms]
    ranked = []
    for post in load().values():
        text = haystack(post)
        score = sum(text.count(term) for term in terms)
        hits = sum(1 for term in terms if term in text)
        if hits:
            ranked.append((hits, score, post))
    ranked.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    for hits, score, post in ranked[: args.limit]:
        flag = " [enriched]" if post.get("details") else ""
        snippet = " ".join(post.get("text", "").split())[:200]
        print(f"{hits}/{len(terms)} {post['url']}{flag}\n    {snippet}")
    print(f"-- {len(ranked)} matching posts")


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
    search.set_defaults(func=cmd_search)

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
