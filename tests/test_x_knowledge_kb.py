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


if __name__ == "__main__":
    unittest.main()
