// Run after scrape.js. The javascript tool truncates its output at ~1k chars,
// so this writes a JSON slice into an <article> and get_page_text reads it whole.
// Set START, read with get_page_text (max_chars 60000), then advance START by SIZE
// until `remaining` is 0. Reload the page afterwards: this replaces its content.
const START = 0;
const SIZE = 120;
const all = [...window.__xkb.values()];
const slice = all.slice(START, START + SIZE);
document.body.innerHTML = '';
const article = document.createElement('article');
const pre = document.createElement('pre');
pre.textContent = JSON.stringify(slice);
article.appendChild(pre);
document.body.appendChild(article);
JSON.stringify({ start: START, count: slice.length, remaining: Math.max(0, all.length - START - SIZE) });
