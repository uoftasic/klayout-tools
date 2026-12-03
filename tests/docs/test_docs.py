"""The docs stay navigable: relative links resolve, and every design doc belongs to the roadmap.

Rules from docs/ROADMAP.md, "How this plan works". Plain Python, no KLayout or PDK needed.
"""
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP_DIRS = {".git", "backups", ".pytest_cache", "out", "__pycache__", ".kmp"}
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^\s*(```|~~~)")


def markdown_files():
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".md"):
                yield os.path.join(root, name)


def prose_lines(path):
    """(line number, text) outside fenced code blocks."""
    fenced = False
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if FENCE.match(line):
                fenced = not fenced
                continue
            if not fenced:
                yield n, line


def anchors(path):
    """GitHub-style heading anchors of a Markdown file (duplicates not numbered)."""
    out = set()
    for _, line in prose_lines(path):
        m = re.match(r"^#+\s+(.*?)\s*$", line)
        if m:
            slug = re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
            out.add(slug)
    return out


class Links(unittest.TestCase):
    def test_relative_links_resolve(self):
        broken = []
        for path in markdown_files():
            here = os.path.dirname(path)
            for n, line in prose_lines(path):
                for target in LINK.findall(line):
                    if re.match(r"^[a-z][a-z0-9+.-]*:", target):
                        continue  # http:, https:, mailto: ...
                    file_part, _, anchor = target.partition("#")
                    resolved = os.path.normpath(os.path.join(here, file_part)) if file_part else path
                    where = f"{os.path.relpath(path, REPO)}:{n}"
                    if not os.path.exists(resolved):
                        broken.append(f"{where}: no file {target}")
                    elif anchor and resolved.endswith(".md") and anchor.lower() not in anchors(resolved):
                        broken.append(f"{where}: no heading for {target}")
        self.assertEqual(broken, [], "\n".join(broken))


class Roadmap(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(REPO, "docs", "ROADMAP.md"), encoding="utf-8") as f:
            self.roadmap = f.read()

    def test_every_design_doc_is_cited(self):
        design = os.path.join(REPO, "docs", "design")
        uncited = [name for name in sorted(os.listdir(design))
                   if name.endswith(".md") and f"design/{name}" not in self.roadmap]
        self.assertEqual(uncited, [], "design docs not cited in docs/ROADMAP.md")

    def test_every_design_doc_names_its_items(self):
        design = os.path.join(REPO, "docs", "design")
        item = re.compile(r"\b[A-Z]{3}-\d+\b")
        missing = []
        for name in sorted(os.listdir(design)):
            if name.endswith(".md"):
                with open(os.path.join(design, name), encoding="utf-8") as f:
                    head = "".join(f.readline() for _ in range(12))
                if not item.search(head):
                    missing.append(name)
        self.assertEqual(missing, [], "design docs whose first lines name no roadmap item")

    def test_item_ids_are_unique(self):
        ids = re.findall(r"^\| ([A-Z]{3}-\d+) \|", self.roadmap, re.M)
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dupes, [])
        self.assertTrue(ids)

    def test_cited_items_exist(self):
        """Every item ID cited anywhere in docs/ (outside the archive) is defined in the roadmap."""
        defined = set(re.findall(r"^\| ([A-Z]{3}-\d+|S-\d+) \|", self.roadmap, re.M))
        cite = re.compile(r"\b((?:SCH|PLC|RTE|VER|MAT|GEN|PWR|RTL|SIM|PDK|PLT|REF|DOC)-\d+|S-\d+)\b")
        unknown = []
        for path in markdown_files():
            rel = os.path.relpath(path, REPO)
            if not rel.startswith("docs" + os.sep) or (os.sep + "archive" + os.sep) in rel:
                continue
            for n, line in prose_lines(path):
                for ref in cite.findall(line):
                    if ref not in defined:
                        unknown.append(f"{rel}:{n}: {ref}")
        self.assertEqual(unknown, [], "\n".join(unknown))


if __name__ == "__main__":
    unittest.main()
