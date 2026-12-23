#!/usr/bin/env python3
"""Regression suite for kaoyan-hv-analysis/scripts/md_to_pdf.py."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MD_TO_PDF = Path(__file__).with_name("md_to_pdf.py")

EXPECTED_SRI = {
    "katex@0.16.11/dist/katex.min.css": "sha384-nB0miv6/jRmo5UMMR1wu3Gz6NLsoTkbqJghGIsx//Rlm+ZU03BU6SQNC66uf4l5+",
    "katex@0.16.11/dist/katex.min.js": "sha384-7zkQWkzuo3B5mTepMUcHkMB5jZaolc2xDwL6VFqjFALcbeS9Ggm/Yr2r3Dy4lfFg",
    "marked@12.0.2/marked.min.js": "sha384-/TQbtLCAerC3jgaim+N78RZSDYV7ryeoBCVqTuzRrFec2akfBkHS7ACQ3PQhvMVi",
    "marked-katex-extension@5.1.1/lib/index.umd.js": "sha384-XxGEZv9F7hWupeJBnhRjriQyXeFcyOlXo3zlrowvdAwLwShaBaRBTAOUaFCxfO7J",
}


def run_cli(args: list[str]) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", str(MD_TO_PDF), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)

        # 1. CSS breakout via H1 title AND --subtitle in both online and --offline modes
        xss_md = base / "xss.md"
        xss_md.write_text(
            "# 报告标题</style><script>alert('h1')</script>\n\n"
            "> 元信息 <b>bold</b>\n\n"
            "## 章节 <img src=x onerror=alert(2)>\n\n"
            "测试链接：\n\n"
            "- [危险JS](javascript:alert(1))\n"
            "- [危险VBS](vbscript:msgbox(1))\n"
            "- [危险Data](data:text/html,<script>alert(1)</script>)\n"
            "- [实体绕过](java&#x73;cript:alert(1))\n"
            "- [安全外链](https://example.com/path?a=1&b=2)\n"
            "- [安全锚点](#s0)\n"
            "- [安全相对](./notes/demo.md)\n\n"
            "多行公式：\n\n"
            "$$\n"
            "\\int_0^1 x^2 \\, dx\n"
            "= \\frac{1}{3}\n"
            "$$\n\n"
            "内联公式 $a + b = c$ 与原始标签 </script><script>alert('body')</script>。\n",
            encoding="utf-8",
        )
        evil_sub = '副标题"</style><script>alert("sub")</script>'

        # Online mode
        online_html = base / "out-online.html"
        r_on = run_cli([str(xss_md), "--html-only", "--subtitle", evil_sub, "-o", str(online_html)])
        assert r_on.returncode == 0, r_on.stdout + r_on.stderr
        on_text = online_html.read_text(encoding="utf-8")
        assert on_text.count("</style>") == 1, "CSS </style> breakout in online HTML!"
        assert "<script>alert(" not in on_text, "unescaped script injection in online HTML!"
        assert "\\u003c/script\\u003e" in on_text, "missing \\u003c/\\u003e escaping in online md JSON!"
        assert "a.textContent = h.textContent" in on_text, "TOC should use textContent, not innerHTML!"
        assert "a.innerHTML = h.innerHTML" not in on_text
        assert "renderer: safeRenderer" in on_text
        for asset, sri in EXPECTED_SRI.items():
            pat = re.compile(
                rf"{re.escape(asset)}[\"'][^>]*integrity=[\"']{re.escape(sri)}[\"'][^>]*crossorigin=[\"']anonymous[\"']"
            )
            assert pat.search(on_text), f"missing SRI/crossorigin for {asset}"

        # Offline mode
        offline_html = base / "out-offline.html"
        r_off = run_cli([str(xss_md), "--html-only", "--offline", "--subtitle", evil_sub, "-o", str(offline_html)])
        assert r_off.returncode == 0, r_off.stdout + r_off.stderr
        off_text = offline_html.read_text(encoding="utf-8")
        assert off_text.count("</style>") == 1, "CSS </style> breakout in offline HTML!"
        assert "cdn.jsdelivr.net" not in off_text, "CDN leak in offline HTML!"
        assert "<script" not in off_text.lower(), "unexpected <script> tag in offline HTML!"
        assert 'href="javascript:' not in off_text.lower(), "javascript: link allowed in offline HTML!"
        assert 'href="vbscript:' not in off_text.lower(), "vbscript: link allowed in offline HTML!"
        assert 'href="data:' not in off_text.lower(), "data: link allowed in offline HTML!"
        assert 'href="java&#' not in off_text.lower(), "entity-encoded javascript: link allowed in offline HTML!"
        assert '<a href="https://example.com/path?a=1&amp;b=2">安全外链</a>' in off_text
        assert '<a href="#s0">安全锚点</a>' in off_text
        assert '<a href="./notes/demo.md">安全相对</a>' in off_text
        assert "<p>$$</p>" not in off_text, "multi-line $$ block was split into <p>$$</p>!"
        assert '<div class="math-display">\\int_0^1 x^2 \\, dx\n= \\frac{1}{3}</div>' in off_text, off_text

        # 2. Invalid --browser fails cleanly without traceback and leaves NO orphan .html or .pdf
        bad_pdf = base / "no-orphan.pdf"
        bad_html = base / "no-orphan.html"
        r_bad = run_cli([str(xss_md), "--browser", str(base / "nonexistent-browser-bin"), "-o", str(bad_pdf)])
        assert r_bad.returncode != 0, "expected non-zero exit for invalid --browser"
        assert "Traceback" not in r_bad.stderr, f"unexpected traceback:\n{r_bad.stderr}"
        assert not bad_html.exists(), "orphan .html file left behind on invalid --browser!"
        assert not bad_pdf.exists(), "unexpected .pdf file created on invalid --browser!"

        # 3. Node JS syntax check on online mode inline script (when node is on PATH)
        node_bin = shutil.which("node")
        if node_bin:
            inline_scripts = [
                m.group(1)
                for m in re.finditer(r"<script(?:\s[^>]*)?>(.*?)</script>", on_text, re.S | re.I)
                if m.group(1).strip()
            ]
            assert inline_scripts, "expected inline script in online HTML"
            for idx, body in enumerate(inline_scripts):
                js_path = base / f"online_{idx}.js"
                js_path.write_text(body, encoding="utf-8")
                rn = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
                assert rn.returncode == 0, f"online script[{idx}] JS syntax error: {rn.stderr}"

    print("PASS: md_to_pdf (CSS-XSS/link-scheme/SRI/multiline-math/invalid-browser-no-orphan/offline-zero-CDN)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
