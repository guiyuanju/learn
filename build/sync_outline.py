"""为 content/investment/outline.md 里列出、但还没有文件的章节创建占位文件。

已存在的章节文件不会被覆盖。用法：npm run sync
"""
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "content" / "investment"

part, chapters = "", []
for line in (DOCS / "outline.md").read_text(encoding="utf-8").splitlines():
    if m := re.match(r"^## (.+)$", line):
        part = m.group(1)
    elif m := re.match(r"^### \[(.+?)\]\((/[^)]+)\)\s*(\S*)", line):
        chapters.append((part, *m.groups(), []))
    elif (m := re.match(r"^- (.+)$", line)) and chapters:
        chapters[-1][4].append(m.group(1))

created = 0
for part, title, link, level, sections in chapters:
    path = DOCS / (link.lstrip("/") + ".md")
    if path.exists():
        continue
    path.parent.mkdir(parents=True, exist_ok=True)
    body = [f"# {title} {level}".rstrip(), "", f"> {part}", "",
            "::: warning 本章正文撰写中", "以下为本章大纲。", ":::", ""]
    for s in sections:
        body += [f"## {s}", "", "*待撰写*", ""]
    path.write_text("\n".join(body), encoding="utf-8")
    created += 1

print(f"{len(chapters)} chapters; created {created} stub files")
