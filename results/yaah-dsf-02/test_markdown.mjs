#!/usr/bin/env node
/**
 * Unit tests for the Markdown renderer (public/markdown.js).
 * Run: node test_markdown.mjs
 */
import { markdown, inline } from './public/markdown.js';

let pass = 0;
const fails = [];

function check(name, cond, detail = '') {
  if (cond) {
    pass++;
    console.log(`  PASS  ${name}`);
  } else {
    fails.push(`${name} ${detail}`);
    console.log(`  FAIL  ${name}  ${detail}`);
  }
}

function section(t) {
  console.log(`\n${t}`);
}

/* ------------------------------------------------------------------ */
section('[headings]');
check('h1', markdown('# Title') === '<h1>Title</h1>', markdown('# Title'));
check('h3 with hashes stripped', markdown('### Deep ###') === '<h3>Deep</h3>', markdown('### Deep ###'));
check('heading needs space', !markdown('#nope').includes('<h1>'), markdown('#nope'));

section('[paragraphs & breaks]');
check('two paragraphs', markdown('a\n\nb') === '<p>a</p>\n<p>b</p>', markdown('a\n\nb'));
check('single newline -> br', markdown('a\nb') === '<p>a<br />b</p>', markdown('a\nb'));

section('[emphasis]');
check('bold', inline('**hi**') === '<strong>hi</strong>', inline('**hi**'));
check('bold with underscores', inline('__hi__') === '<strong>hi</strong>', inline('__hi__'));
check('italic star', inline('*hi*') === '<em>hi</em>', inline('*hi*'));
check('italic underscore', inline('_hi_') === '<em>hi</em>', inline('_hi_'));
check('snake_case untouched', inline('my_var_name') === 'my_var_name', inline('my_var_name'));
check('strikethrough', inline('~~x~~') === '<del>x</del>', inline('~~x~~'));
check('bold+italic nested', inline('**a *b* c**') === '<strong>a <em>b</em> c</strong>', inline('**a *b* c**'));
check('unmatched star stays', inline('2 * 3 = 6') === '2 * 3 = 6', inline('2 * 3 = 6'));

section('[fenced code]');
const cb = markdown('```python\nprint("hi")\n```');
check('code block wrapper', cb.includes('class="code-block"'), cb);
check('language label', cb.includes('>python<'), cb);
check('python escaped into code tag', cb.includes('<code>print(&quot;hi&quot;)</code>'), cb);
check('copy button present', cb.includes('data-copy-code'), cb);

const tilde = markdown('~~~js\nconst a = 1;\n~~~');
check('tilde fences', tilde.includes('<code>const a = 1;</code>'), tilde);

const nested = markdown('```md\n# not a heading\n```');
check('markdown inside fence not parsed', nested.includes('# not a heading') && !nested.includes('<h1>'), nested);

const fourTick = markdown('````\n```\ninner\n```\n````');
check('longer fence closes correctly', fourTick.includes('```\ninner\n```'), fourTick);

const htmlInCode = markdown('```html\n<script>alert(1)</script>\n```');
check('script in code escaped', !htmlInCode.includes('<script>'), htmlInCode);

section('[lists]');
const ul = markdown('- a\n- b\n- c');
check('unordered list', ul === '<ul><li>a</li><li>b</li><li>c</li></ul>', ul);
const ol = markdown('1. a\n2. b');
check('ordered list', ol === '<ol><li>a</li><li>b</li></ol>', ol);
const olStart = markdown('3. a\n4. b');
check('ordered list start attr', olStart === '<ol start="3"><li>a</li><li>b</li></ol>', olStart);
const nestedList = markdown('- a\n  - a1\n  - a2\n- b');
check('nested list', nestedList.includes('<ul><li>a<ul><li>a1</li><li>a2</li></ul></li><li>b</li></ul>'), nestedList);
const mixed = markdown('- a\n  - a1\n1. b');
check('nested + new ordered group', mixed.includes('<li>a<ul><li>a1</li></ul></li></ul>') && mixed.includes('<ol><li>b</li></ol>'), mixed);
const starList = markdown('* a\n* b');
check('asterisk bullets', starList === '<ul><li>a</li><li>b</li></ul>', starList);
const hrVsList = markdown('- - -');
check('hr not list', hrVsList === '<hr />', hrVsList);

section('[blockquote & hr]');
check('blockquote', markdown('> hello') === '<blockquote><p>hello</p></blockquote>', markdown('> hello'));
check('nested blockquote', markdown('> > deep').includes('<blockquote><blockquote>'), markdown('> > deep'));
check('hr dashes', markdown('---') === '<hr />', markdown('---'));
check('hr stars', markdown('***') === '<hr />', markdown('***'));

section('[tables]');
const tbl = markdown('| a | b |\n|---|---|\n| 1 | 2 |');
check('table thead', tbl.includes('<thead><tr><th>a</th><th>b</th></tr></thead>'), tbl);
check('table tbody', tbl.includes('<tbody><tr><td>1</td><td>2</td></tr></tbody>'), tbl);
const align = markdown('| a | b | c |\n|:--|:-:|--:|\n| 1 | 2 | 3 |');
check('left align', align.includes('style="text-align:left"'), align);
check('center align', align.includes('style="text-align:center"'), align);
check('right align', align.includes('style="text-align:right"'), align);
const raggedly = markdown('| a | b |\n|---|---|\n| 1 |');
check('short row padded', raggedly.includes('<td></td>'), raggedly);

section('[links & urls]');
check('md link', inline('[x](https://e.com)') === '<a href="https://e.com" target="_blank" rel="noopener noreferrer">x</a>', inline('[x](https://e.com)'));
check('relative link allowed', inline('[x](/foo)').includes('href="/foo"'), inline('[x](/foo)'));
check('autolink', inline('see https://e.com/a') === 'see <a href="https://e.com/a" target="_blank" rel="noopener noreferrer">https://e.com/a</a>', inline('see https://e.com/a'));
check('trailing period outside link', inline('go to https://e.com.') === 'go to <a href="https://e.com" target="_blank" rel="noopener noreferrer">https://e.com</a>.', inline('go to https://e.com.'));

section('[XSS]');
const xssCases = [
  '<script>alert(1)</script>',
  '<img src=x onerror=alert(1)>',
  '<iframe src="javascript:alert(1)"></iframe>',
  '[click](javascript:alert(1))',
  '[click](JaVaScRiPt:alert(1))',
  '![img](javascript:alert(1))',
  '[x](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)',
  '<a href="#" onclick="alert(1)">x</a>',
  '<svg/onload=alert(1)>',
  '"><script>alert(1)</script>',
  '# <img src=x onerror=alert(1)>',
  '- <script>alert(1)</script>',
  '| <script>alert(1)</script> | b |\n|---|---|\n| 1 | 2 |',
  '> <script>alert(1)</script>',
  '```\n<img src=x onerror=alert(1)>\n```',
  '**<script>alert(1)</script>**',
  '`<script>alert(1)</script>`',
  'http://x.com/<script>alert(1)</script>',
];

// Validate structurally: only allowlisted tags may appear as real markup,
// and no event-handler or script-bearing attributes may exist.
const ALLOWED_TAGS = new Set([
  'p', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'strong', 'em', 'del',
  'ul', 'ol', 'li', 'blockquote', 'hr', 'table', 'thead', 'tbody', 'tr',
  'th', 'td', 'code', 'pre', 'a', 'img', 'div', 'span', 'button', 'svg',
  'rect', 'path', 'circle', 'line', 'polyline',
]);

function audit(html) {
  const problems = [];

  // Every real tag in the output must be allowlisted.
  for (const m of html.matchAll(/<\/?([a-zA-Z][\w-]*)/g)) {
    const tag = m[1].toLowerCase();
    if (!ALLOWED_TAGS.has(tag)) problems.push(`tag <${tag}>`);
  }

  // No inline event handlers as real attributes.
  for (const m of html.matchAll(/<[a-zA-Z][^>]*?\s(on[a-z]+)\s*=/gi)) {
    problems.push(`attr ${m[1]}`);
  }

  // No script-bearing URLs in real attributes.
  for (const m of html.matchAll(/(href|src)\s*=\s*"([^"]*)"/gi)) {
    const value = m[2].replace(/&amp;/g, '&').trim().toLowerCase();
    if (value.startsWith('javascript:') || value.startsWith('vbscript:') ||
        (value.startsWith('data:') && !value.startsWith('data:image/'))) {
      problems.push(`${m[1]}=${value.slice(0, 24)}`);
    }
  }

  // Nothing may survive unescaped.
  if (/<script/i.test(html)) problems.push('literal <script');
  return problems;
}

for (const payload of xssCases) {
  const out = markdown(payload);
  const problems = audit(out);
  check(
    `safe: ${JSON.stringify(payload).slice(0, 46)}`,
    problems.length === 0,
    problems.length ? `${problems.join(', ')} -> ${out.slice(0, 220)}` : ''
  );
}
check('escaped angle brackets survive as text', markdown('<b>hi</b>').includes('&lt;b&gt;'), markdown('<b>hi</b>'));
check('quotes escaped', markdown('a "b" c').includes('&quot;b&quot;'), markdown('a "b" c'));

section('[robustness]');
check('empty string', markdown('') === '', JSON.stringify(markdown('')));
check('null-ish', markdown(null) === '', JSON.stringify(markdown(null)));
check('whitespace only', markdown('   \n\n  ') === '', JSON.stringify(markdown('   \n\n  ')));
check('CRLF normalised', markdown('a\r\n\r\nb') === '<p>a</p>\n<p>b</p>', markdown('a\r\n\r\nb'));
check('unclosed fence still renders', markdown('```js\nlet x').includes('<code>let x</code>'), markdown('```js\nlet x'));
check('deep nesting no throw', typeof markdown('- a\n'.repeat(60)) === 'string');
check('long input fast', (() => {
  const start = Date.now();
  markdown('Lorem ipsum dolor sit amet. '.repeat(4000));
  return Date.now() - start < 3000;
})());
check('no raw newline leakage in p', !markdown('a\nb').includes('a\nb'), markdown('a\nb'));

section('[realistic model output]');
const realistic = `Here is **how** it works:

1. First step
2. Second step
   - detail a
   - detail b

\`\`\`python
def add(a, b):
    return a + b
\`\`\`

> Note: keep it simple.

| Name | Value |
|------|-------|
| x    | 1     |

See https://docs.python.org for more.`;
const r = markdown(realistic);
check('realistic: h-less intro paragraph', r.includes('<p>Here is <strong>how</strong> it works:</p>'), r.slice(0, 200));
check('realistic: ordered list', r.includes('<ol><li>First step</li>'), r);
check('realistic: nested detail', r.includes('<ul><li>detail a</li>'), r);
check('realistic: code fence', r.includes('def add(a, b):'), r);
check('realistic: blockquote', r.includes('<blockquote>'), r);
check('realistic: table', r.includes('<th>Name</th>'), r);
check('realistic: autolink', r.includes('href="https://docs.python.org"'), r);
check('realistic: no unrendered fences', !r.includes('```'), r);

/* ------------------------------------------------------------------ */
console.log('\n' + '='.repeat(60));
console.log(`PASSED: ${pass}   FAILED: ${fails.length}`);
if (fails.length) {
  console.log('\nFailures:');
  fails.forEach((f) => console.log('  - ' + f));
  process.exit(1);
}
console.log('ALL MARKDOWN TESTS PASSED');
