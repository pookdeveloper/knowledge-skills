import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1] / "skills" / "x-knowledge" / "scripts" / "kb.py"


class KnowledgeBaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = dict(os.environ, X_KB_DIR=str(self.dir / "kb"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_kb(self, *args, check=True):
        return subprocess.run(
            [sys.executable, str(KB), *args], env=self.env, capture_output=True, text=True, check=check
        )

    def write(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def stored(self):
        lines = (self.dir / "kb" / "posts.jsonl").read_text(encoding="utf-8").splitlines()
        return {post["url"]: post for post in map(json.loads, lines)}

    def test_ingest_merges_sources_and_links_without_losing_fields(self):
        url = "https://x.com/a/status/1"
        first = self.write("a.json", [{"url": url, "date": "2026-03-01T00:00:00.000Z", "text": "order book heatmap", "links": ["https://github.com/o/one"]}])
        second = self.write("b.json", [{"url": url, "text": "order book heatmap", "links": ["https://github.com/o/two"]}])

        self.assertIn("1 new, 1 total", self.run_kb("ingest", first, "--source", "bookmarks").stdout)
        self.assertIn("0 new, 1 total", self.run_kb("ingest", second, "--source", "history").stdout)

        post = self.stored()[url]
        self.assertEqual(post["sources"], ["bookmarks", "history"])
        self.assertEqual(post["links"], ["https://github.com/o/one", "https://github.com/o/two"])
        self.assertEqual(post["date"], "2026-03-01T00:00:00.000Z")

    def test_search_ranks_by_matched_terms_and_flags_enriched_posts(self):
        posts = self.write("p.json", [
            {"url": "https://x.com/a/status/1", "text": "crypto trading heatmap"},
            {"url": "https://x.com/b/status/2", "text": "neovim config"},
        ])
        self.run_kb("ingest", posts, "--source", "bookmarks")
        self.run_kb("enrich", "https://x.com/a/status/1", self.write("e.json", {"verdict": "evaluate"}))

        out = self.run_kb("search", "trading", "heatmap", "neovim").stdout.splitlines()

        self.assertEqual(out[0], "2/3 https://x.com/a/status/1 [enriched]")
        self.assertEqual(out[2], "1/3 https://x.com/b/status/2")
        self.assertEqual(out[-1], "-- 2 matching posts")
        self.assertEqual(self.stored()["https://x.com/a/status/1"]["details"], {"verdict": "evaluate"})

    def test_ingest_keeps_rich_fields_and_search_reads_them(self):
        url = "https://x.com/a/status/1"
        posts = self.write("p.json", [{
            "url": url,
            "text": "look at this",
            "card": {"title": "OpenBook order book heatmap", "domain": "github.com"},
            "quote_url": "https://x.com/q/status/7",
            "media": {"images": ["chart of liquidity"], "video": True},
            "article_url": None,
        }])
        self.run_kb("ingest", posts, "--source", "bookmarks")

        post = self.stored()[url]
        self.assertEqual(post["card"]["domain"], "github.com")
        self.assertEqual(post["quote_url"], "https://x.com/q/status/7")
        self.assertTrue(post["media"]["video"])
        self.assertNotIn("article_url", post)
        self.assertIn(url, self.run_kb("search", "heatmap").stdout)
        self.assertIn(url, self.run_kb("search", "liquidity").stdout)

    def test_resolve_expands_short_links_and_search_uses_them(self):
        target = self.serve_redirect("/abc", "https://github.com/owner/real-repo")
        url = "https://x.com/a/status/1"
        self.run_kb("ingest", self.write("p.json", [{"url": url, "text": "repo below", "links": [target]}]), "--source", "bookmarks")

        out = self.run_kb("resolve", "--pattern", "127.0.0.1").stdout

        self.assertIn("resolved 1 links", out)
        self.assertEqual(self.stored()[url]["resolved_links"], {target: "https://github.com/owner/real-repo"})
        self.assertIn(url, self.run_kb("search", "real-repo").stdout)
        self.assertIn("resolved 0 links", self.run_kb("resolve", "--pattern", "127.0.0.1").stdout)

    def test_topics_counts_enriched_topics(self):
        posts = self.write("p.json", [{"url": "https://x.com/a/status/1"}, {"url": "https://x.com/b/status/2"}])
        self.run_kb("ingest", posts, "--source", "bookmarks")
        self.run_kb("enrich", "https://x.com/a/status/1", self.write("e1.json", {"topics": ["trading", "rust"]}))
        self.run_kb("enrich", "https://x.com/b/status/2", self.write("e2.json", {"topics": ["trading"]}))

        self.assertEqual(self.run_kb("topics").stdout.splitlines(), ["2  trading", "1  rust"])

    def serve_redirect(self, path, location):
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(301 if self.path == path else 404)
                self.send_header("Location", location)
                self.end_headers()

            do_GET = do_HEAD

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}{path}"

    def test_enrich_unknown_post_fails(self):
        result = self.run_kb("enrich", "https://x.com/z/status/9", self.write("e.json", {}), check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown post", result.stderr)

    # ------------------------------------------------------------- per-project reviews
    A, B = "https://x.com/a/status/1", "https://x.com/b/status/2"

    def ingest_two(self):
        posts = self.write("p.json", [
            {"url": self.A, "text": "order book heatmap"},
            {"url": self.B, "text": "order book depth"},
        ])
        self.run_kb("ingest", posts, "--source", "bookmarks")

    def reviews(self):
        lines = (self.dir / "kb" / "reviews.jsonl").read_text(encoding="utf-8").splitlines()
        return {(r["project"], r["url"]): r for r in map(json.loads, lines)}

    def test_one_post_keeps_a_separate_review_per_project(self):
        self.ingest_two()
        out = self.run_kb("review", self.A, "--status", "applied", "--note", "cost model", "--project", "o/one").stdout
        self.run_kb("review", self.A, "--status", "rejected", "--project", "o/two")

        self.assertEqual(out.strip(), f"reviewed {self.A} in o/one: applied")
        stored = self.reviews()
        self.assertEqual(stored[("o/one", self.A)]["status"], "applied")
        self.assertEqual(stored[("o/one", self.A)]["note"], "cost model")
        self.assertEqual(stored[("o/two", self.A)]["status"], "rejected")
        for review in stored.values():
            self.assertEqual(review["reviewed_at"], review["last_seen_at"])
        used = self.run_kb("used", self.A).stdout.splitlines()
        self.assertEqual(len(used), 2)
        self.assertTrue(used[0].startswith("o/one  applied  20"))
        self.assertTrue(used[0].endswith("cost model"))
        self.assertTrue(used[1].startswith("o/two  rejected  20"))
        self.assertEqual(self.run_kb("used", self.B).stdout.strip(), "not reviewed in any project")
        self.assertEqual(len(self.stored()), 2)  # the post itself is stored once

    def test_review_rejects_unknown_posts_and_later_without_a_date(self):
        self.ingest_two()
        unknown = self.run_kb("review", "https://x.com/z/status/9", "--status", "relevant", "--project", "p", check=False)
        self.assertEqual(unknown.returncode, 1)
        self.assertIn("unknown post", unknown.stderr)
        later = self.run_kb("review", self.A, "--status", "later", "--project", "p", check=False)
        self.assertEqual(later.returncode, 1)
        self.assertIn("--until", later.stderr)
        bad = self.run_kb("review", self.A, "--status", "maybe", "--project", "p", check=False)
        self.assertEqual(bad.returncode, 2)

    def test_search_hides_this_projects_rejects_and_ranks_posts_applied_elsewhere_first(self):
        self.ingest_two()
        self.run_kb("review", self.B, "--status", "applied", "--project", "o/other")
        self.run_kb("review", self.A, "--status", "relevant", "--project", "o/here")

        out = self.run_kb("search", "order", "book", "--project", "o/here").stdout.splitlines()
        self.assertEqual(out[0], f"2/2 {self.B} [applied in o/other]")
        self.assertEqual(out[2], f"2/2 {self.A} [relevant]")

        self.run_kb("review", self.A, "--status", "rejected", "--project", "o/here")
        out = self.run_kb("search", "order", "--project", "o/here").stdout
        self.assertNotIn(self.A, out)
        self.assertIn(self.A, self.run_kb("search", "order", "--project", "o/other").stdout)

    def test_search_records_when_each_shown_post_was_last_seen(self):
        self.ingest_two()
        self.run_kb("review", self.A, "--status", "relevant", "--project", "p")
        before = self.reviews()[("p", self.A)]

        self.run_kb("search", "heatmap", "--project", "p")

        after = self.reviews()
        self.assertEqual(after[("p", self.A)]["status"], "relevant")
        self.assertEqual(after[("p", self.A)]["reviewed_at"], before["reviewed_at"])
        self.assertGreaterEqual(after[("p", self.A)]["last_seen_at"], before["last_seen_at"])
        self.assertNotIn(("p", self.B), after)  # not shown, not recorded
        self.run_kb("search", "depth", "--project", "p")
        self.assertEqual(self.reviews()[("p", self.B)]["status"], "new")

    def test_inbox_lists_new_relevant_and_due_later_posts_of_this_project(self):
        posts = [{"url": f"https://x.com/u/status/{i}", "text": f"post {i}"} for i in range(6)]
        self.run_kb("ingest", self.write("p.json", posts), "--source", "bookmarks")
        url = [p["url"] for p in posts]
        self.run_kb("search", "post", "--project", "p")  # all six become "new"
        self.run_kb("review", url[1], "--status", "relevant", "--project", "p")
        self.run_kb("review", url[2], "--status", "applied", "--project", "p")
        self.run_kb("review", url[3], "--status", "rejected", "--project", "p")
        self.run_kb("review", url[4], "--status", "later", "--until", "2000-01-01", "--project", "p")
        self.run_kb("review", url[5], "--status", "later", "--until", "2999-01-01", "--project", "p")

        out = self.run_kb("inbox", "--project", "p").stdout.splitlines()

        listed = [line.split()[1] for line in out if line.startswith(("new", "relevant", "later"))]
        self.assertEqual(sorted(listed), sorted([url[0], url[1], url[4]]))
        self.assertEqual(out[-1], "-- 3 to triage in p")
        self.assertEqual(self.run_kb("inbox", "--project", "empty").stdout.strip(), "-- 0 to triage in empty")

    def test_project_defaults_to_the_git_remote_then_the_folder_name(self):
        self.ingest_two()
        clone = self.dir / "clone"
        clone.mkdir()
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", "git@github.com:Owner/Repo.git"], check=True)
        plain = self.dir / "plain-folder"
        plain.mkdir()

        def review_in(cwd, url):
            return subprocess.run(
                [sys.executable, str(KB), "review", url, "--status", "relevant"],
                env=self.env, cwd=cwd, capture_output=True, text=True, check=True,
            ).stdout.strip()

        self.assertEqual(review_in(clone, self.A), f"reviewed {self.A} in Owner/Repo: relevant")
        self.assertEqual(review_in(plain, self.B), f"reviewed {self.B} in plain-folder: relevant")
        subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin", "https://github.com/Owner/Repo.git"], check=True)
        self.assertEqual(review_in(clone, self.B), f"reviewed {self.B} in Owner/Repo: relevant")


if __name__ == "__main__":
    unittest.main()
