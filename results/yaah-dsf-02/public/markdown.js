/**
 * Tiny, dependency-free Markdown renderer.
 *
 * Security model: all input is HTML-escaped before any tag is introduced, and
 * every attribute value goes through safeUrl(). Raw HTML in the source is never
 * passed through, so model output cannot inject markup or scripts.
 */

/* ------------------------------------------------------------------ */
/* Markdown renderer (safe: everything is escaped, no raw HTML passthrough)
   ------------------------------------------------------------------ */

export function escapeHtml(s) {
  return String(s).replace(
    /[&<>"']/g,
    (c) =>
      c === '&'
        ? '&amp;'
        : c === '<'
          ? '&lt;'
          : c === '>'
            ? '&gt;'
            : c === '"'
              ? '&quot;'
              : '&#39;'
  );
}

export function inline(source) {
  const codes = [];
  let s = source.replace(/`([^`\n]+)`/g, (_m, code) => {
    codes.push(`<code>${escapeHtml(code)}</code>`);
    return `\u0000${codes.length - 1}\u0000`;
  });

  s = escapeHtml(s);

  // Inline code placeholders were inserted after escaping.
  s = s.replace(/\u0000(\d+)\u0000/g, (_m, idx) => codes[Number(idx)] ?? '');

  // Images
  s = s.replace(
    /!\[([^\]]*)\]\(([^)\s]+)\)/g,
    (_m, alt, url) =>
      `<img src="${safeUrl(url)}" alt="${alt}" loading="lazy" style="max-width:100%;border-radius:8px" />`
  );

  // Links
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label, url) => {
    const href = safeUrl(url);
    if (!href) return label;
    return `<a href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });

  // Bare autolinks (skip anything already inside an attribute)
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<>"')\]]+)/g, (_m, pre, url) => {
    const trimmed = url.replace(/[.,;:!?]+$/, '');
    const tail = url.slice(trimmed.length);
    return `${pre}<a href="${safeUrl(trimmed)}" target="_blank" rel="noopener noreferrer">${trimmed}</a>${tail}`;
  });

  // Bold / strong
  s = s.replace(/\*\*([\s\S]+?)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^\w])__([\s\S]+?)__(?![\w])/g, '$1<strong>$2</strong>');

  // Strikethrough
  s = s.replace(/~~([\s\S]+?)~~/g, '<del>$1</del>');

  // Italic / emphasis (avoid snake_case)
  s = s.replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?!\*)/g, '$1<em>$2</em>');
  s = s.replace(/(^|[^\w])_([^_\s][^_\n]*?)_(?![\w])/g, '$1<em>$2</em>');

  return s;
}

function safeUrl(url) {
  const u = String(url).trim();
  if (/^(https?:\/\/|mailto:|\/|\.{1,2}\/|#)/i.test(u)) return escapeHtml(u);
  return '';
}

export function codeBlockHtml(lang, code) {
  const language = (lang || '').trim();
  return `<div class="code-block" data-lang="${escapeHtml(language)}">
    <div class="code-block__head">
      <span class="code-block__lang">${escapeHtml(language || 'text')}</span>
      <button class="code-block__copy" type="button" data-copy-code>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
          stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/>
          <path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>
        <span>Copy</span>
      </button>
    </div>
    <pre><code>${escapeHtml(code)}</code></pre>
  </div>`;
}

const LIST_RE = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const HR_RE = /^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/;
const FENCE_RE = /^\s*(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const TABLE_DELIM_RE = /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/;

function isBlockStart(line) {
  return (
    FENCE_RE.test(line) ||
    HEADING_RE.test(line) ||
    HR_RE.test(line) ||
    LIST_RE.test(line) ||
    /^\s{0,3}>/.test(line) ||
    TABLE_DELIM_RE.test(line)
  );
}

function splitRow(line) {
  const raw = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  const cells = [];
  let buf = '';
  let escaped = false;
  for (const ch of raw) {
    if (escaped) {
      buf += ch;
      escaped = false;
    } else if (ch === '\\') {
      escaped = true;
    } else if (ch === '|') {
      cells.push(buf);
      buf = '';
    } else {
      buf += ch;
    }
  }
  cells.push(buf);
  return cells.map((c) => c.trim());
}

function renderList(items) {
  // Build a tree based on indentation.
  const root = { indent: -1, children: [] };
  const stack = [root];

  for (const item of items) {
    while (stack.length > 1 && item.indent <= stack[stack.length - 1].indent) stack.pop();
    stack[stack.length - 1].children.push(item);
    stack.push(item);
  }

  const renderGroup = (nodes) => {
    let html = '';
    let i = 0;
    while (i < nodes.length) {
      const ordered = nodes[i].ordered;
      const group = [];
      while (i < nodes.length && nodes[i].ordered === ordered) group.push(nodes[i++]);

      const start = ordered && group[0].number > 1 ? ` start="${group[0].number}"` : '';
      html += `<${ordered ? `ol${start}` : 'ul'}>`;
      for (const node of group) {
        html += `<li>${inline(node.text)}${
          node.children.length ? renderGroup(node.children) : ''
        }</li>`;
      }
      html += `</${ordered ? 'ol' : 'ul'}>`;
    }
    return html;
  };

  return renderGroup(root.children);
}

export function markdown(source) {
  const lines = String(source ?? '')
    .replace(/\r\n?/g, '\n')
    .split('\n');
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      i++;
      continue;
    }

    // Fenced code
    const fence = line.match(FENCE_RE);
    if (fence) {
      const marker = fence[1][0];
      const len = fence[1].length;
      const lang = fence[2] || '';
      const body = [];
      i++;
      while (i < lines.length) {
        const close = lines[i].match(FENCE_RE);
        if (close && close[1][0] === marker && close[1].length >= len) {
          i++;
          break;
        }
        body.push(lines[i]);
        i++;
      }
      out.push(codeBlockHtml(lang, body.join('\n')));
      continue;
    }

    // Heading
    const heading = line.match(HEADING_RE);
    if (heading) {
      const level = heading[1].length;
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      i++;
      continue;
    }

    // Horizontal rule
    if (HR_RE.test(line)) {
      out.push('<hr />');
      i++;
      continue;
    }

    // Blockquote
    if (/^\s{0,3}>/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s{0,3}>/.test(lines[i])) {
        buf.push(lines[i].replace(/^\s{0,3}>\s?/, ''));
        i++;
      }
      out.push(`<blockquote>${markdown(buf.join('\n'))}</blockquote>`);
      continue;
    }

    // Table
    if (line.includes('|') && i + 1 < lines.length && TABLE_DELIM_RE.test(lines[i + 1])) {
      const header = splitRow(line);
      const align = splitRow(lines[i + 1]).map((c) => {
        const left = c.startsWith(':');
        const right = c.endsWith(':');
        return left && right ? 'center' : right ? 'right' : left ? 'left' : '';
      });
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitRow(lines[i]));
        i++;
      }
      const cell = (tag, text, idx) => {
        const a = align[idx] ? ` style="text-align:${align[idx]}"` : '';
        return `<${tag}${a}>${inline(text ?? '')}</${tag}>`;
      };
      out.push(
        `<table><thead><tr>${header.map((c, idx) => cell('th', c, idx)).join('')}</tr></thead>` +
          `<tbody>${rows
            .map((r) => `<tr>${header.map((_c, idx) => cell('td', r[idx] ?? '', idx)).join('')}</tr>`)
            .join('')}</tbody></table>`
      );
      continue;
    }

    // List
    if (LIST_RE.test(line)) {
      const items = [];
      let current = null;
      while (i < lines.length) {
        const l = lines[i];
        if (!l.trim()) {
          // A blank line ends the list unless the next line is another item.
          if (i + 1 < lines.length && LIST_RE.test(lines[i + 1])) {
            i++;
            continue;
          }
          break;
        }
        const m = l.match(LIST_RE);
        if (m) {
          current = {
            indent: m[1].replace(/\t/g, '  ').length,
            ordered: /\d/.test(m[2]),
            number: parseInt(m[2], 10) || 1,
            text: m[3],
            children: [],
          };
          items.push(current);
          i++;
          continue;
        }
        if (current && (/^\s{2,}/.test(l) || !isBlockStart(l))) {
          current.text += (current.text ? '\n' : '') + l.trim();
          i++;
          continue;
        }
        break;
      }
      out.push(renderList(items));
      continue;
    }

    // Paragraph
    const para = [];
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) {
      para.push(lines[i]);
      i++;
    }
    if (para.length) out.push(`<p>${para.map(inline).join('<br />')}</p>`);
  }

  return out.join('\n');
}


export default markdown;
