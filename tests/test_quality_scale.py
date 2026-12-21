"""Guard the Gold quality scale claim against drift.

hassfest never opens quality_scale.yaml for a custom integration
(validate_iqs_file() in script/hassfest/quality_scale.py returns immediately
when not integration.core), so this test is the only check on the verdicts.

The Bronze, Silver and Gold rule sets below are hardcoded from home-assistant/core's
own ALL_RULES at the time this file was written. A future HA release that changes
any tier needs a manual bump here; this test's own failure message is
what would surface that drift.
"""

import json
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).parent.parent
QS_PATH = REPO_ROOT / "custom_components" / "leafstream" / "quality_scale.yaml"
MANIFEST_PATH = REPO_ROOT / "custom_components" / "leafstream" / "manifest.json"
README_PATH = REPO_ROOT / "README.md"
ICONS_PATH = REPO_ROOT / "custom_components" / "leafstream" / "icons.json"
EN_PATH = REPO_ROOT / "custom_components" / "leafstream" / "translations" / "en.json"

BRONZE_RULES = frozenset(
    {
        "action-setup",
        "appropriate-polling",
        "brands",
        "common-modules",
        "config-flow",
        "config-flow-test-coverage",
        "dependency-transparency",
        "docs-actions",
        "docs-conditions",
        "docs-high-level-description",
        "docs-installation-instructions",
        "docs-removal-instructions",
        "docs-triggers",
        "entity-event-setup",
        "entity-unique-id",
        "has-entity-name",
        "runtime-data",
        "test-before-configure",
        "test-before-setup",
        "unique-config-entry",
    }
)

SILVER_RULES = BRONZE_RULES | {
    "action-exceptions",
    "config-entry-unloading",
    "docs-configuration-parameters",
    "docs-installation-parameters",
    "entity-unavailable",
    "integration-owner",
    "log-when-unavailable",
    "parallel-updates",
    "reauthentication-flow",
    "test-coverage",
}

GOLD_RULES = SILVER_RULES | {
    "devices",
    "diagnostics",
    "discovery",
    "discovery-update-info",
    "docs-data-update",
    "docs-examples",
    "docs-known-limitations",
    "docs-supported-devices",
    "docs-supported-functions",
    "docs-troubleshooting",
    "docs-use-cases",
    "dynamic-devices",
    "entity-category",
    "entity-device-class",
    "entity-disabled-by-default",
    "entity-translations",
    "exception-translations",
    "icon-translations",
    "reconfiguration-flow",
    "repair-issues",
    "stale-devices",
}


def _rules() -> dict[str, object]:
    """The parsed rules mapping from the committed quality_scale.yaml."""
    return yaml.safe_load(QS_PATH.read_text(encoding="utf-8"))["rules"]


def test_the_rule_key_set_matches_the_gold_tier_exactly() -> None:
    """The file lists exactly the Bronze, Silver and Gold rules, no more and no fewer."""
    rules = _rules()
    assert set(rules) == GOLD_RULES, f"quality_scale.yaml rule keys drifted from the Gold tier: {set(rules) ^ GOLD_RULES}"


def test_every_rule_is_done_or_exempt_with_a_reason_when_exempt() -> None:
    """Every rule is done or exempt; a todo or missing status fails."""
    for name, entry in _rules().items():
        status = entry if isinstance(entry, str) else entry.get("status")
        assert status in ("done", "exempt"), f"{name}: status must be 'done' or 'exempt', got {status!r}"
        if status == "exempt":
            comment = entry.get("comment") if isinstance(entry, dict) else None
            assert comment, f"{name}: an exempt rule needs a non-empty comment"


def test_manifest_claims_the_same_tier_the_yaml_documents() -> None:
    """The manifest claims Gold, and hassfest validates the manifest."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest.get("quality_scale") == "gold"


def test_the_readme_still_carries_the_removal_heading_docs_removal_instructions_relies_on() -> None:
    """The README keeps the Remove heading that docs-removal-instructions points at."""
    lines = README_PATH.read_text(encoding="utf-8").splitlines()
    assert "## Remove" in lines


def test_icons_cover_the_sensors_and_paused_by_their_translation_keys() -> None:
    """icons.json names exactly the sensors and Paused, each under a key en.json translates."""
    icons = json.loads(ICONS_PATH.read_text(encoding="utf-8"))["entity"]
    en = json.loads(EN_PATH.read_text(encoding="utf-8"))["entity"]
    assert {platform: set(keys) for platform, keys in icons.items()} == {
        "sensor": {"frames_per_second", "error_count", "led_count", "led_offset"},
        "switch": {"paused"},
    }
    for platform, keys in icons.items():
        assert set(keys) <= set(en[platform])


def test_the_readme_keeps_the_automation_examples_heading_docs_examples_relies_on() -> None:
    """The README keeps the Automation examples heading that docs-examples points at."""
    lines = README_PATH.read_text(encoding="utf-8").splitlines()
    assert "## Automation examples" in lines


def test_every_readme_section_cited_in_quality_scale_yaml_exists() -> None:
    """Each quoted README section in a quality_scale.yaml comment is still a README heading."""
    cited = {
        name
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if "README" in line
        for name in re.findall(r'"([^"]+)"', line)
    }
    headings = {m.group(1) for m in re.finditer(r"^#+ (.+)$", README_PATH.read_text(encoding="utf-8"), re.M)}
    assert cited, "no README sections cited; the pattern drifted"
    assert cited <= headings, f"cited README sections missing: {cited - headings}"


def test_paused_icon_flips_to_pause_when_on_and_no_entity_overrides_icons_json() -> None:
    """Paused shows pause when on, and no entity hard-codes an icon that would shadow icons.json."""
    paused = json.loads(ICONS_PATH.read_text(encoding="utf-8"))["entity"]["switch"]["paused"]
    assert paused["default"] == "mdi:play"
    assert paused["state"]["on"] == "mdi:pause"
    for path in (REPO_ROOT / "custom_components" / "leafstream").glob("*.py"):
        assert "_attr_icon" not in path.read_text(encoding="utf-8"), path.name


def test_icons_json_keys_match_the_translation_keys_the_entities_use() -> None:
    """A renamed or new entity key without an icons.json entry (or the reverse) fails here."""
    base = REPO_ROOT / "custom_components" / "leafstream"
    icons = json.loads(ICONS_PATH.read_text(encoding="utf-8"))["entity"]
    for platform, module in (("sensor", "sensor.py"), ("switch", "switch.py")):
        used = set(re.findall(r'super\(\).__init__\(entry, "(\w+)"', (base / module).read_text(encoding="utf-8")))
        assert used == set(icons[platform]), f"{platform}: entities use {used}, icons.json has {set(icons[platform])}"


def _leaves(node: object, prefix: str = "") -> dict[str, str]:
    if isinstance(node, dict):
        return {k: v for key, child in node.items() for k, v in _leaves(child, f"{prefix}{key}.").items()}
    assert isinstance(node, str), f"{prefix} must be a string"
    assert node, f"{prefix} must be non-empty"
    return {prefix: node}


LANGUAGES = {"en", "fr", "es"}


def test_the_translation_files_are_the_expected_languages() -> None:
    """Deleting a translation, or adding one without covering it here, fails."""
    assert {p.stem for p in EN_PATH.parent.glob("*.json")} == LANGUAGES


@pytest.mark.parametrize("path", sorted(EN_PATH.parent.glob("*.json")), ids=lambda p: p.stem)
def test_translations_match_english_keys_placeholders_and_markup(path: Path) -> None:
    """Every translation has en.json's keys, and each string keeps its placeholders, line breaks and bold markers."""
    en = _leaves(json.loads(EN_PATH.read_text(encoding="utf-8")))
    translated = _leaves(json.loads(path.read_text(encoding="utf-8")))
    assert set(translated) == set(en), set(translated) ^ set(en)
    for key, text in en.items():
        got = translated[key]
        assert sorted(re.findall(r"\{\w+\}", got)) == sorted(re.findall(r"\{\w+\}", text)), key
        assert got.count("\n") == text.count("\n"), key
        assert got.count("**") == text.count("**"), key
