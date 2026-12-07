// Run with the Chrome javascript tool on an X timeline page
// (x.com/i/bookmarks, x.com/i/history, x.com/<user>/likes).
// Each call scrolls ROUNDS times (keep the call under ~30 s, the tool times out at 45 s)
// and accumulates posts in window.__xkb. Repeat until `idle` reaches 3.
const ROUNDS = 12;
window.__xkb = window.__xkb || new Map();
window.__xkbIdle = window.__xkbIdle || 0;
function card(a) {
  const wrapper = a.querySelector('[data-testid="card.wrapper"]');
  if (!wrapper) return null;
  const lines = wrapper.innerText.split('\n').map((l) => l.trim()).filter(Boolean);
  const domain = lines.find((l) => /^[\w-]+(\.[\w-]+)+$/.test(l) || /^From [\w.-]+$/.test(l)) || null;
  return {
    domain: domain && domain.replace(/^From /, ''),
    title: lines.filter((l) => l !== domain).join(' — ').slice(0, 300),
    url: wrapper.querySelector('a[href]')?.href || null,
  };
}
function grab() {
  document.querySelectorAll('article').forEach((a) => {
    const statuses = [...new Set([...a.querySelectorAll('a[href*="/status/"]')]
      .map((x) => x.getAttribute('href'))
      .filter((h) => /\/status\/\d+$/.test(h)))];
    const href = statuses[0];
    if (!href || window.__xkb.has(href)) return;
    const article = a.querySelector('a[href*="/article/"]');
    window.__xkb.set(href, {
      url: 'https://x.com' + href,
      user: href.split('/')[1],
      date: a.querySelector('time')?.getAttribute('datetime') || null,
      text: [...a.querySelectorAll('[data-testid="tweetText"]')].map((t) => t.innerText).join('\n---QUOTE---\n'),
      links: [...new Set([...a.querySelectorAll('a[href^="http"]')].map((x) => x.href).filter((h) => !/(x|twitter)\.com/.test(h)))],
      quote_url: statuses[1] ? 'https://x.com' + statuses[1] : null,
      card: card(a),
      media: {
        images: [...a.querySelectorAll('img[src*="pbs.twimg.com/media"]')].map((i) => i.alt).filter((t) => t && t !== 'Image'),
        video: !!a.querySelector('[data-testid="videoPlayer"], video'),
      },
      article_url: article ? article.href : null,
    });
  });
}
const before = window.__xkb.size;
for (let i = 0; i < ROUNDS; i++) {
  grab();
  window.scrollBy(0, 1500);
  await new Promise((r) => setTimeout(r, 1300));
}
grab();
window.__xkbIdle = window.__xkb.size === before ? window.__xkbIdle + 1 : 0;
JSON.stringify({ total: window.__xkb.size, added: window.__xkb.size - before, idle: window.__xkbIdle });
