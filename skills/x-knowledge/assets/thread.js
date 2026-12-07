// Run with the Chrome javascript tool on a single post page (x.com/<user>/status/<id>).
// Collects the author's thread and the author's replies (where repo links usually live),
// card previews and the X article flag. The tool truncates output at ~1k chars, so the full
// result is kept in window.__xthread; read it via an <article> + get_page_text when long.
await new Promise((r) => setTimeout(r, 3000));
const author = location.pathname.split('/')[1].toLowerCase();
const posts = [...document.querySelectorAll('article')].map((a) => {
  const handle = (a.querySelector('[data-testid="User-Name"] a[href^="/"]')?.getAttribute('href') || '').slice(1).toLowerCase();
  return {
    author: handle,
    text: [...a.querySelectorAll('[data-testid="tweetText"]')].map((t) => t.innerText).join(' | '),
    links: [...new Set([...a.querySelectorAll('a[href^="http"]')].map((x) => x.href).filter((h) => !/(x|twitter)\.com/.test(h)))],
    card: a.querySelector('[data-testid="card.wrapper"]')?.innerText.replace(/\s+/g, ' ').slice(0, 200) || null,
  };
});
const own = posts.filter((p) => p.author === author);
const others = posts.filter((p) => p.author !== author);
window.__xthread = {
  url: location.href,
  author_posts: own,
  top_replies: others.slice(0, 5).map((p) => ({ author: p.author, text: p.text.slice(0, 200) })),
  article: !!document.querySelector('[data-testid="twitterArticleReadView"]'),
};
JSON.stringify({
  author_posts: own.length,
  links: [...new Set(own.flatMap((p) => p.links))],
  cards: own.map((p) => p.card).filter(Boolean),
  article: window.__xthread.article,
  text: own.map((p) => p.text).join(' || ').slice(0, 500),
});
