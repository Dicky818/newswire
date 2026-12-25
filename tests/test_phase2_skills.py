import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / ".agents" / "skills"


def parse_frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.S)
    assert match, "SKILL.md must start with YAML frontmatter"
    data: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            data[key.strip()] = val.strip()
    return data


@pytest.mark.parametrize(
    "skill_name,resource_rel",
    [
        ("newswire-warroom-ui", "references/design-tokens.md"),
        ("newswire-release-ship", "scripts/preflight.py"),
    ],
)
def test_phase2_skill_structure_frontmatter_and_clean_links(skill_name, resource_rel):
    skill_dir = SKILLS_DIR / skill_name
    skill_md = skill_dir / "SKILL.md"
    resource = skill_dir / resource_rel
    assert skill_md.is_file()
    assert resource.is_file()
    text = skill_md.read_text(encoding="utf-8")
    meta = parse_frontmatter(text)
    assert meta.get("name") == skill_name
    assert len(meta.get("description", "")) >= 40
    assert resource_rel in text
    assert "manus.space" not in text.lower()
    assert "manuscdn.com" not in text.lower()


def test_preflight_passes_real_repo_and_catches_synthetic_leaks(tmp_path):
    script = SKILLS_DIR / "newswire-release-ship" / "scripts" / "preflight.py"
    real_proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(ROOT), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert real_proc.returncode == 0, real_proc.stdout + real_proc.stderr
    report = json.loads(real_proc.stdout)
    assert report["summary"]["CRITICAL"] == 0
    checks = {f["check"]: f["severity"] for f in report["findings"]}
    assert checks["legacy_manus_urls"] == "OK"
    assert checks["secret_scan"] == "OK"
    assert checks["feeds_json"] == "OK"
    assert checks["watchlist_json"] == "OK"
    assert checks["alerts_json"] == "OK"
    assert checks["translation_models"] == "OK"

    # Synthetic broken repo with Manus URL + Discord webhook leak
    (tmp_path / "index.html").write_text('<a href="https://foo.manus.space">old</a>', encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "leak.json").write_text(
        '{"url":"https://discord.com/api/webhooks/123456789/ABCDEFGHIJKLMNOPQRSTUVWXYZ"}',
        encoding="utf-8",
    )
    bad_proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(tmp_path), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad_proc.returncode == 1
    bad_report = json.loads(bad_proc.stdout)
    bad_checks = {f["check"]: f["severity"] for f in bad_report["findings"]}
    assert bad_checks["legacy_manus_urls"] == "CRITICAL"
    assert bad_checks["secret_scan"] == "CRITICAL"
