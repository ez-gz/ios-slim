"""What the pages say has to be there: links, headings, files, commands, options, settings and parts."""
import re, unittest
from pathlib import Path

from ios_slim import cli, config, install, xctestrun

ROOT = Path(__file__).resolve().parent.parent
PAGE_PATTERNS = ("*.md", "docs/*.md", "inject/*.md", "skills/*/*.md", "examples/*/*.md")
PAGES = {p: p.read_text() for pattern in PAGE_PATTERNS for p in ROOT.glob(pattern)}


def anchors(text):
    """The name GitHub gives each heading."""
    plain = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    return {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", plain, re.M)}


class TestDocs(unittest.TestCase):
    def each(self, pattern, wrong):
        bad = []
        for page, text in PAGES.items():
            bad.extend(f"{page.relative_to(ROOT)}: {found}" for found in re.findall(pattern, text) if wrong(page, found))
        self.assertFalse(bad, "\n".join(bad))

    def test_links_lead_somewhere(self):
        def broken(page, link):
            path, _, heading = link.partition("#")
            to = (page.parent / path).resolve() if path else page
            return not to.exists() or bool(heading) and heading not in anchors(PAGES[to])
        self.each(r"\]\((?!https?:)([^)\s]+)\)", broken)

    def test_files_named_are_there(self):
        files = r"`((?:ios-slim|ios_slim|inject|kit|bench|tests|examples|docs|skills)/[\w./-]+\.\w+)`"
        self.each(files, lambda _, path: not (ROOT / path).exists())

    def test_commands_exist(self):
        self.each(r"`(?:[\w./~]*/)?ios-slim ([a-z]+)", lambda _, name: name not in {c.split()[0] for c in cli.COMMANDS})

    def test_install_and_the_guide_give_a_project_the_same_line(self):
        line, = re.findall(r"^If this Mac has `ios-slim`.*$", PAGES[ROOT / "docs/setup.md"], re.M)
        self.assertEqual(line, install.GUIDANCE)

    def test_parts_exist(self):
        self.each(r"--without ([a-z,]+)", lambda _, parts: not set(parts.split(",")) <= {*xctestrun.PARTS, "all"})

    def test_settings_exist(self):
        known = {*config.PROJECT, *config.MAC, "up", "down", "idle"}
        self.each(r'`"(\w+)"`|\{"(\w+)":', lambda _, names: not set(filter(None, names)) <= known)
