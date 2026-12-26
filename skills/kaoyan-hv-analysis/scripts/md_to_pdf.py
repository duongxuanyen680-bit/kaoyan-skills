#!/usr/bin/env python3
"""
考研真题横纵分析报告 Markdown → PDF（KaTeX 公式 + Edge/Chrome 无头打印），并做逐页自检。

用法:
  python md_to_pdf.py 报告.md [-o 报告.pdf] [--author 作者] [--subtitle 副标题] [--browser 浏览器路径]
  python md_to_pdf.py 报告.md --html-only [-o 报告.html]            # 无需浏览器，默认加载 jsDelivr CDN 的 KaTeX/marked
  python md_to_pdf.py 报告.md --html-only --offline [-o 报告.html]  # 零 CDN、纯标准库离线 HTML（公式保留原文）
  python md_to_pdf.py --check 已有.pdf                              # 只检查（LaTeX 等其他链路产出的 PDF 也可用）

依赖: Python 标准库；--html-only 默认引用 jsDelivr CDN 渲染 KaTeX/marked，加 --offline 可输出零外部请求的纯离线 HTML。
PDF 导出需要 Edge/Chrome/Chromium（支持 CHROME_PATH 环境变量）。
自检需要 PyMuPDF（pip 包名 pymupdf），缺失时跳过自检并以状态 3 退出。
同名 PDF 或 HTML 已存在时请换输出名。检查页面图写入新目录。
"""

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

CDN = "https://cdn.jsdelivr.net/npm"
MARGIN_MM = (22, 18, 18, 18)  # 上 右 下 左
PT_PER_MM = 72 / 25.4

CSS = """
@page { size: A4; margin: %(mt)smm %(mr)smm %(mb)smm %(ml)smm;
  @top-center { content: "%(header)s"; font-size: 8pt; color: #8a94a6; }
  @bottom-center { content: "第 " counter(page) " 页"; font-size: 8pt; color: #8a94a6; } }
@page :first { @top-center { content: none; } @bottom-center { content: none; } }
body { font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif;
  font-size: 10.5pt; line-height: 1.75; color: #2c3e50; margin: 0; }
.cover { break-after: page; text-align: center; padding-top: 70mm; }
.cover h1 { font-size: 26pt; color: #1a5276; margin: 0 0 8mm; border: none; break-before: auto; }
.cover .sub { font-size: 14pt; color: #7b8794; }
.cover .meta { font-size: 10.5pt; color: #7b8794; margin-top: 3mm; }
.cover hr { width: 60%%; margin: 9mm auto; border: none; border-top: 1.5pt solid #1a5276; }
nav.toc { break-after: page; } nav.toc h2 { color: #1a5276; }
nav.toc a { color: #2c3e50; text-decoration: none; } nav.toc ul { list-style: none; padding-left: 0; }
nav.toc li.l3 { padding-left: 2em; font-size: 9.5pt; }
h1 { font-size: 19pt; color: #1a5276; border-bottom: 2pt solid #1a5276; padding-bottom: 2mm; break-before: page; }
h2 { font-size: 15pt; color: #1e8449; margin: 9mm 0 4mm; }
h3 { font-size: 12pt; color: #2e86c1; margin: 6mm 0 3mm; }
h4 { font-size: 11pt; color: #5b2c6f; margin: 5mm 0 2mm; }
h1, h2, h3, h4 { break-after: avoid; line-height: 1.4; }
p { margin: 1.6mm 0; text-align: justify; orphans: 3; widows: 3; }
blockquote { margin: 4mm 0; padding: 3mm 4mm 3mm 8mm; background: #f6f8fa; border-left: 3pt solid #1a5276; color: #4d5b6a; }
table { width: 100%%; border-collapse: collapse; margin: 4mm 0; font-size: 9pt; line-height: 1.5; }
thead { display: table-header-group; } tr { break-inside: avoid; }
th { background: #1a5276; color: #fff; text-align: left; padding: 2mm 2.5mm; }
td { padding: 1.8mm 2.5mm; border-bottom: 0.5pt solid #c8d0d8; vertical-align: top; overflow-wrap: break-word; }
tbody tr:nth-child(even) { background: #f6f8fa; }
code { font-family: Consolas, "Courier New", monospace; background: #fdf2e9; color: #b03a2e; padding: 0 1mm; font-size: 9pt; }
pre { background: #f6f8fa; padding: 3mm; white-space: pre-wrap; overflow-wrap: anywhere; } pre code { background: none; color: inherit; }
img, svg { max-width: 100%%; }
.katex { font-size: 1.05em; } .katex-display { margin: 3mm 0; }
a { color: #2e86c1; text-decoration: none; }
"""

PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>%(title)s</title>
<link rel="stylesheet" href="%(cdn)s/katex@0.16.11/dist/katex.min.css" integrity="sha384-nB0miv6/jRmo5UMMR1wu3Gz6NLsoTkbqJghGIsx//Rlm+ZU03BU6SQNC66uf4l5+" crossorigin="anonymous">
<script src="%(cdn)s/katex@0.16.11/dist/katex.min.js" integrity="sha384-7zkQWkzuo3B5mTepMUcHkMB5jZaolc2xDwL6VFqjFALcbeS9Ggm/Yr2r3Dy4lfFg" crossorigin="anonymous"></script>
<script src="%(cdn)s/marked@12.0.2/marked.min.js" integrity="sha384-/TQbtLCAerC3jgaim+N78RZSDYV7ryeoBCVqTuzRrFec2akfBkHS7ACQ3PQhvMVi" crossorigin="anonymous"></script>
<script src="%(cdn)s/marked-katex-extension@5.1.1/lib/index.umd.js" integrity="sha384-XxGEZv9F7hWupeJBnhRjriQyXeFcyOlXo3zlrowvdAwLwShaBaRBTAOUaFCxfO7J" crossorigin="anonymous"></script>
<style>%(css)s</style></head><body>
<div class="cover"><h1>%(title)s</h1><div class="sub">%(subtitle)s</div>%(meta)s<hr>%(author)s</div>
<nav class="toc"><h2>目录</h2><ul id="toc"></ul></nav>
<main id="content"></main>
<script>
const escHtml = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const isSafeUrl = (u) => {
  const raw = String(u || "")
    .replace(/&#x([0-9a-f]+);?/gi, (_, h) => String.fromCharCode(parseInt(h, 16)))
    .replace(/&#(\d+);?/g, (_, d) => String.fromCharCode(parseInt(d, 10)))
    .trim()
    .replace(/[\\x00-\\x20]+/g, "");
  if (!raw) return false;
  if (raw.startsWith("#") || /^https?:\\/\\//i.test(raw)) return true;
  if (raw.startsWith("//")) return false;
  const head = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0];
  return !head.includes(":");
};
const safeRenderer = {
  html(tok) {
    const raw = typeof tok === "string" ? tok : (tok && tok.text) || "";
    return escHtml(raw);
  },
  link(hrefOrTok, title, text) {
    let href = hrefOrTok, t = title, label = text;
    if (hrefOrTok && typeof hrefOrTok === "object") {
      href = hrefOrTok.href; t = hrefOrTok.title; label = hrefOrTok.text;
    }
    if (!isSafeUrl(href)) return String(label || "");
    const titleAttr = t ? ' title="' + escHtml(t) + '"' : "";
    return '<a href="' + escHtml(href) + '"' + titleAttr + ">" + String(label || "") + "</a>";
  },
  image(hrefOrTok, title, text) {
    let href = hrefOrTok, t = title, alt = text;
    if (hrefOrTok && typeof hrefOrTok === "object") {
      href = hrefOrTok.href; t = hrefOrTok.title; alt = hrefOrTok.text;
    }
    if (!isSafeUrl(href)) return escHtml(alt || "");
    const titleAttr = t ? ' title="' + escHtml(t) + '"' : "";
    return '<img src="' + escHtml(href) + '" alt="' + escHtml(alt || "") + '"' + titleAttr + ">";
  }
};
// nonStandard：中文里 $x$ 后常紧跟汉字，标准规则会漏渲染；公式写错时标红而不中断整页
marked.use({ renderer: safeRenderer });
marked.use(markedKatex({ throwOnError: false, nonStandard: true, output: "html" }));
const main = document.getElementById("content");
main.innerHTML = marked.parse(%(md)s);
const toc = document.getElementById("toc");
main.querySelectorAll("h2, h3").forEach((h, i) => {
  h.id = "s" + i;
  const li = document.createElement("li"), a = document.createElement("a");
  li.className = "l" + h.tagName[1]; a.href = "#s" + i; a.textContent = h.textContent;
  li.append(a); toc.append(li);
});
if (!toc.children.length) toc.parentElement.remove();
</script></body></html>"""


def find_browser(explicit):
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
        sys.exit(f"[ERR] 指定的浏览器不存在或不可执行：{explicit}")
    env_browser = os.environ.get("CHROME_PATH") or os.environ.get("BROWSER_PATH")
    if env_browser and Path(env_browser).exists():
        return env_browser
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/usr/bin/google-chrome",
              "/usr/bin/chromium",
              "/usr/bin/chromium-browser"):
        if Path(p).exists():
            return p
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        if shutil.which(name):
            return shutil.which(name)
    sys.exit("[ERR] 找不到 Edge/Chrome/Chromium，请用 --browser 指定路径、设置 CHROME_PATH，或加 --html-only 仅导出 HTML")


OFFLINE_PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>%(title)s</title>
<style>%(css)s
.offline-note { font-size: 9pt; color: #5b6775; background: #f6f8fa; border: 0.5pt solid #c8d0d8; padding: 2mm 3mm; margin: 4mm 0; }
.math-display { display: block; font-family: Consolas, "Courier New", monospace; background: #f8f9fb; padding: 2mm 3mm; margin: 2mm 0; overflow-x: auto; white-space: pre-wrap; }
.math-inline { font-family: Consolas, "Courier New", monospace; background: #f8f9fb; padding: 0 1mm; }
</style></head><body>
<div class="cover"><h1>%(title)s</h1><div class="sub">%(subtitle)s</div>%(meta)s<hr>%(author)s</div>
%(toc)s
<main id="content">
<p class="offline-note">离线模式：零外部 CDN 请求；LaTeX 公式保留原文以便离线阅读或配合本地排版工具编译。</p>
%(body)s
</main></body></html>"""


def _sanitize_css_string(text):
    out = str(text or "")
    out = out.replace("\\", "\\\\")
    out = out.replace("\r", " ").replace("\n", " ")
    out = out.replace('"', "\\22 ").replace("'", "\\27 ")
    out = out.replace("<", "\\3c ").replace(">", "\\3e ")
    return out


def _is_safe_href(url):
    raw = html.unescape(str(url or "")).strip()
    if not raw:
        return False
    normalized = re.sub(r"[\x00-\x20]+", "", raw)
    if normalized.startswith("#") or re.match(r"^https?://", normalized, re.I):
        return True
    if normalized.startswith("//"):
        return False
    head = normalized.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    return ":" not in head


def _render_inline_offline(text):
    esc = html.escape
    placeholders = []

    def stash(fragment):
        key = f"\x00P{len(placeholders)}\x00"
        placeholders.append(fragment)
        return key

    def render_link(m):
        label, url = m.group(1), m.group(2)
        if not _is_safe_href(url):
            return label
        return f'<a href="{url}">{label}</a>'

    text = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{esc(m.group(1))}</code>"), text)
    text = re.sub(r"\$\$(.+?)\$\$", lambda m: stash(f'<span class="math-display">{esc(m.group(1))}</span>'), text)
    text = re.sub(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)", lambda m: stash(f'<span class="math-inline">${esc(m.group(1))}$</span>'), text)
    text = esc(text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", render_link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    for i, frag in enumerate(placeholders):
        text = text.replace(f"\x00P{i}\x00", frag)
    return text


def _md_to_html_offline(md_text):
    lines = md_text.splitlines()
    out, toc = [], []
    in_code = False
    code_buf = []
    in_math = False
    math_buf = []
    in_ul = False
    in_ol = False
    table_buf = []

    def close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def flush_table():
        if not table_buf:
            return
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table_buf]
        table_buf.clear()
        if len(rows) >= 2 and all(re.fullmatch(r":?-+:?", c) for c in rows[1] if c):
            head, body = rows[0], rows[2:]
        else:
            head, body = rows[0], rows[1:]
        out.append("<table><thead><tr>" + "".join(f"<th>{_render_inline_offline(c)}</th>" for c in head) + "</tr></thead><tbody>")
        for r in body:
            out.append("<tr>" + "".join(f"<td>{_render_inline_offline(c)}</td>" for c in r) + "</tr>")
        out.append("</tbody></table>")

    for line in lines:
        if line.strip().startswith("```") and not in_math:
            flush_table()
            close_lists()
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                code_buf.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        stripped = line.strip()
        if in_math:
            if stripped == "$$":
                out.append('<div class="math-display">' + html.escape("\n".join(math_buf)) + "</div>")
                math_buf.clear()
                in_math = False
            elif stripped.endswith("$$"):
                tail = line.rstrip()[:-2].rstrip()
                if tail:
                    math_buf.append(tail)
                out.append('<div class="math-display">' + html.escape("\n".join(math_buf)) + "</div>")
                math_buf.clear()
                in_math = False
            else:
                math_buf.append(line)
            continue
        if stripped == "$$":
            flush_table()
            close_lists()
            in_math = True
            continue
        if stripped.startswith("$$") and stripped.endswith("$$") and len(stripped) > 4:
            flush_table()
            close_lists()
            out.append('<div class="math-display">' + html.escape(stripped[2:-2].strip()) + "</div>")
            continue
        if stripped.startswith("$$") and not stripped.endswith("$$"):
            flush_table()
            close_lists()
            in_math = True
            first_part = stripped[2:].strip()
            if first_part:
                math_buf.append(first_part)
            continue
        if stripped.startswith("|") and "|" in stripped[1:]:
            close_lists()
            table_buf.append(line)
            continue
        flush_table()
        if not stripped:
            close_lists()
            continue
        m_h = re.match(r"^(#{1,4})\s+(.+)$", line)
        if m_h:
            close_lists()
            lvl = len(m_h.group(1))
            content = m_h.group(2).strip()
            rendered = _render_inline_offline(content)
            if lvl in (2, 3):
                sec_id = f"s{len(toc)}"
                toc.append((lvl, sec_id, rendered))
                out.append(f'<h{lvl} id="{sec_id}">{rendered}</h{lvl}>')
            else:
                out.append(f"<h{lvl}>{rendered}</h{lvl}>")
            continue
        if stripped.startswith(">"):
            close_lists()
            out.append(f"<blockquote>{_render_inline_offline(stripped[1:].strip())}</blockquote>")
            continue
        if re.match(r"^[-*]\s+", stripped):
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            item_text = re.sub(r"^[-*]\s+", "", stripped)
            out.append(f"<li>{_render_inline_offline(item_text)}</li>")
            continue
        if re.match(r"^\d+\.\s+", stripped):
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            item_text = re.sub(r"^\d+\.\s+", "", stripped)
            out.append(f"<li>{_render_inline_offline(item_text)}</li>")
            continue
        close_lists()
        out.append(f"<p>{_render_inline_offline(stripped)}</p>")

    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    if in_math:
        out.append('<div class="math-display">' + html.escape("\n".join(math_buf)) + "</div>")
    flush_table()
    close_lists()
    toc_html = ""
    if toc:
        items = "".join(f'<li class="l{lvl}"><a href="#{sid}">{txt}</a></li>' for lvl, sid, txt in toc)
        toc_html = f'<nav class="toc"><h2>目录</h2><ul>{items}</ul></nav>'
    return "\n".join(out), toc_html


def build_html(md_text, title, subtitle, author, offline=False):
    lines = md_text.splitlines()
    meta = []
    for i, line in enumerate(lines):  # 第一个 H1 上封面，紧随其后的 > 行作为封面元信息
        if line.startswith("# "):
            title = title or line[2:].strip()
            j = i + 1
            while j < len(lines) and (not lines[j].strip() or lines[j].lstrip().startswith(">")):
                if lines[j].strip():
                    meta.append(lines[j].lstrip()[1:].strip())
                j += 1
            lines = lines[:i] + lines[j:]
            break
    title = title or "真题横纵分析报告"
    esc = html.escape
    css = CSS % {"mt": MARGIN_MM[0], "mr": MARGIN_MM[1], "mb": MARGIN_MM[2], "ml": MARGIN_MM[3],
                 "header": _sanitize_css_string(f"{title}  |  {subtitle}")}
    meta_html = "".join(f'<div class="meta">{esc(m)}</div>' for m in meta)
    author_html = f'<div class="meta">作者：{esc(author)}</div>' if author else ""
    if offline:
        body_html, toc_html = _md_to_html_offline("\n".join(lines))
        return OFFLINE_PAGE % {
            "title": esc(title), "subtitle": esc(subtitle), "css": css,
            "meta": meta_html, "author": author_html, "toc": toc_html, "body": body_html,
        }
    return PAGE % {
        "cdn": CDN, "title": esc(title), "subtitle": esc(subtitle), "css": css,
        "meta": meta_html, "author": author_html,
        "md": json.dumps("\n".join(lines), ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"),
    }


def print_pdf(browser, html_path, pdf_path):
    if pdf_path.exists() or pdf_path.is_symlink():
        raise FileExistsError(pdf_path)
    q = lambda s: "'" + s.replace("'", "''") + "'"
    for via_shell in ((False, True) if sys.platform == "win32" else (False,)):
        # 每次尝试都换新配置目录：失败的启动会占住旧目录，后续启动随之静默退出
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            args = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                    "--disable-extensions", f"--user-data-dir={profile}", "--no-pdf-header-footer",
                    "--generate-pdf-document-outline", "--virtual-time-budget=30000",
                    f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
            cmd = [browser, *args]
            if via_shell:  # Git Bash/Agent 沙箱里直接派生的浏览器会立即以 0 退出且不出 PDF，经 Start-Process 启动可绕开
                arg_line = " ".join(f'"{a}"' for a in args)
                cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                       f"Start-Process -Wait -WindowStyle Hidden -FilePath {q(browser)} -ArgumentList {q(arg_line)}"]
            r = subprocess.run(cmd, capture_output=True, timeout=240)
        if pdf_path.exists():
            break
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        err = r.stderr.decode("utf-8", "replace").strip()[-800:]
        sys.exit(f"[ERR] 浏览器未生成 PDF：{pdf_path}\n退出码 {r.returncode}；stderr：{err or '（空）'}\n"
                 "可在 PowerShell 中重试，或用 --browser 指定其他浏览器")


# 未渲染的 Markdown/公式残留；美元符号、反斜杠路径等合法内容也会被列出，需人工确认
RESIDUE = re.compile(r"\$|\\[A-Za-z]{2,}|\*\*|^#{1,6}\s|\|\s*:?-{3,}|\ufffd", re.M)


def check_pdf(pdf_path, cover_pt=None):
    """逐页查空白页、未渲染残留、文字越出版心、整体缩放，并导出页面 PNG 供目视验收。返回问题数，未检查时返回 None。"""
    if not pdf_path.is_file():
        sys.exit(f"[ERR] 找不到 PDF：{pdf_path}")
    try:
        import fitz
    except ImportError:
        print("[WARN] 未安装 PyMuPDF，跳过自动检查；必须人工逐页查看 PDF")
        return None
    doc = fitz.open(pdf_path)
    out_dir = pdf_path.with_name(pdf_path.stem + "_pages")
    try:
        out_dir.mkdir()
    except FileExistsError:
        out_dir = Path(tempfile.mkdtemp(prefix=out_dir.name + "-", dir=out_dir.parent))
    top, right, bottom, left = (m * PT_PER_MM for m in MARGIN_MM)
    problems, sizes = [], Counter()
    for no, page in enumerate(doc, 1):
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    sizes[round(span["size"], 1)] += len(span["text"])
        text = page.get_text()
        if no > 1 and len(text.strip()) < 30:
            problems.append(f"第{no}页：近乎空白")
        for m in RESIDUE.finditer(text):
            s = text[max(0, m.start() - 12):m.end() + 12].replace("\n", " ")
            problems.append(f"第{no}页：疑似未渲染「{s}」")
        w, h = page.rect.width, page.rect.height
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            if y1 < top or y0 > h - bottom:  # 页眉页脚区
                continue
            if x0 < left - 4 or x1 > w - right + 4:
                problems.append(f"第{no}页：文字越出版心「{word[:20]}」")
        page.get_pixmap(dpi=110).save(out_dir / f"page-{no:02}.png")
    biggest = max(sizes, default=0)  # 封面标题是全文最大字号；浏览器遇到超宽公式/表格会把全文等比缩小，边距检查看不出来
    if cover_pt and biggest < cover_pt * 0.97:
        problems.insert(0, f"全文被整体缩小到约 {biggest / cover_pt:.0%}（封面标题 {biggest}pt，应为 {cover_pt}pt），通常是某个公式或表格过宽，需拆行或缩窄")
    print(f"[OK] 共 {doc.page_count} 页；页面图片：{out_dir}")
    doc.close()
    for p in problems:
        print("[CHECK]", p)
    print(f"[{'FAIL' if problems else 'OK'}] 自动检查发现 {len(problems)} 处问题；仍须逐页目视检查页面图片")
    return len(problems)


def check_status(pdf, cover_pt=None):
    count = check_pdf(pdf, cover_pt)
    if count is None:
        return 3
    return 1 if count else 0


def main():
    for stream in (sys.stdout, sys.stderr):  # Windows 管道默认 GBK，Agent 按 UTF-8 读会乱码
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="真题横纵分析报告 Markdown → PDF，并逐页自检")
    ap.add_argument("input", help="Markdown 文件；配合 --check 时为 PDF 文件")
    ap.add_argument("-o", "--output", help="输出 PDF，默认与输入同名")
    ap.add_argument("--title", help="封面标题，默认取第一个 # 标题")
    ap.add_argument("--subtitle", default="考研真题横纵分析报告")
    ap.add_argument("--author", default="", help="报告作者；不填则封面不写作者")
    ap.add_argument("--browser", help="Edge/Chrome/Chromium 可执行文件路径（也可设 CHROME_PATH）")
    ap.add_argument("--html-only", action="store_true", help="仅生成独立 HTML，不调用浏览器")
    ap.add_argument("--offline", action="store_true", help="纯标准库零 CDN 离线 HTML 模式（公式保留原文）")
    ap.add_argument("--check", action="store_true", help="只检查已有 PDF")
    a = ap.parse_args()
    src = Path(a.input)
    if a.check:
        sys.exit(check_status(src))
    if a.html_only:
        html_path = (Path(a.output) if a.output else src.with_suffix(".html")).absolute()
        if html_path.suffix.lower() != ".html":
            ap.error("使用 --html-only 时输出文件名应以 .html 结尾")
        if html_path.exists() or html_path.is_symlink():
            ap.error(f"输出已存在，请用 -o 指定新文件名：{html_path}")
        markup = build_html(src.read_text(encoding="utf-8-sig"), a.title, a.subtitle, a.author, offline=a.offline)
        with html_path.open("x", encoding="utf-8") as dst:
            dst.write(markup)
        print(f"[OK] HTML：{html_path}")
        return
    pdf = (Path(a.output) if a.output else src.with_suffix(".pdf")).absolute()
    if pdf.suffix.lower() != ".pdf":
        ap.error("输出文件名应以 .pdf 结尾")
    html_path = pdf.with_suffix(".html")
    for path in (pdf, html_path):
        if path.exists() or path.is_symlink():
            ap.error(f"输出已存在，请用 -o 指定新文件名：{path}")
    browser = find_browser(a.browser)
    markup = build_html(src.read_text(encoding="utf-8-sig"), a.title, a.subtitle, a.author, offline=a.offline)
    with html_path.open("x", encoding="utf-8") as dst:
        dst.write(markup)
    print(f"[OK] HTML：{html_path}")
    # 浏览器只能写本次临时文件，导出时再次排除并发生成的同名文件。
    with tempfile.TemporaryDirectory() as work:
        rendered = Path(work) / "report.pdf"
        print_pdf(browser, html_path, rendered)
        with rendered.open("rb") as tmp, pdf.open("xb") as dst:
            shutil.copyfileobj(tmp, dst)
    print(f"[OK] PDF：{pdf}（{pdf.stat().st_size / 1024:.0f} KB）")
    sys.exit(check_status(pdf, cover_pt=26))


if __name__ == "__main__":
    main()
