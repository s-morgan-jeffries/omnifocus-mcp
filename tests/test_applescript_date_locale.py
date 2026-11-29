"""Tests for locale-independent AppleScript date generation (#601).

Verifies that _iso_to_applescript_date() emits Apple Events `isot` raw data
coercions (`(«data isot...» as date)`) rather than locale-dependent
`date "..."` string literals that fail with error -30720 on non-English
macOS locales (e.g., German, Korean, Japanese).
"""

import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from omnifocus_mcp.omnifocus_connector import OmniFocusConnector


@pytest.fixture
def client():
    return OmniFocusConnector(enable_safety_checks=False)


class TestIsoToApplescriptDate:
    """Unit tests for locale-independent _iso_to_applescript_date()."""

    def test_date_only_encodes_midnight_isot(self, client):
        """Date-only ISO string encodes YYYY-MM-DDT00:00:00 as isot hex."""
        expr = client._iso_to_applescript_date("2026-08-09")
        expected_hex = "2026-08-09T00:00:00".encode("ascii").hex().upper()
        assert expr == f"(«data isot{expected_hex}» as date)"

    def test_datetime_encodes_exact_time_isot(self, client):
        """ISO datetime encodes exact hours, minutes, and seconds."""
        expr = client._iso_to_applescript_date("2027-11-30T17:05:09")
        expected_hex = "2027-11-30T17:05:09".encode("ascii").hex().upper()
        assert expr == f"(«data isot{expected_hex}» as date)"

    def test_z_suffix_accepted(self, client):
        """ISO datetime with Z suffix is accepted and normalized."""
        expr = client._iso_to_applescript_date("2026-04-01T00:00:00Z")
        expected_hex = "2026-04-01T00:00:00".encode("ascii").hex().upper()
        assert expr == f"(«data isot{expected_hex}» as date)"

    def test_leap_day_encoded(self, client):
        """Leap day (Feb 29) encodes without error."""
        expr = client._iso_to_applescript_date("2028-02-29T23:59:59")
        expected_hex = "2028-02-29T23:59:59".encode("ascii").hex().upper()
        assert expr == f"(«data isot{expected_hex}» as date)"

    def test_invalid_date_raises_value_error(self, client):
        """Malformed date string raises ValueError."""
        with pytest.raises(ValueError, match="Invalid date format"):
            client._iso_to_applescript_date("not-a-date")

    def test_no_locale_dependent_date_literals_in_connector(self):
        """Regression guard: connector must never emit AppleScript `date "..."` literals."""
        connector_path = Path(__file__).parent.parent / "src" / "omnifocus_mcp" / "omnifocus_connector.py"
        content = connector_path.read_text(encoding="utf-8")
        # Look for AppleScript `date "{...}"` patterns in generated scripts (excluding comments/docstrings)
        offenders = [
            (idx, line.strip())
            for idx, line in enumerate(content.splitlines(), 1)
            if re.search(r'\bdate\s+"\{', line)
        ]
        assert not offenders, f"Found locale-dependent AppleScript date literals: {offenders}"

    def test_all_write_and_filter_sites_omit_date_literal_wrapper(self, client):
        """Write operations and whose clauses embed isot expression directly without `date "..."`."""
        scripts = []
        with mock.patch("omnifocus_mcp.omnifocus_connector.run_applescript", side_effect=lambda s, *a, **kw: (scripts.append(s), "2")[1]):
            client.create_task("T", due_date="2027-05-31T17:00:00", defer_date="2027-05-15", planned_date="2027-05-15T09:00:00")
            client.update_task("t1", due_date="2027-11-30T17:00:00", defer_date="2027-07-19", planned_date="2027-07-19T09:00:00")
            client.update_tasks(["t1", "t2"], due_date="2027-11-30", defer_date="2027-07-19", planned_date="2027-07-19")
            client.create_project("P", due_date="2027-11-30", defer_date="2027-07-19", planned_date="2027-07-19")
            client.update_project("p1", due_date="2027-11-30", last_reviewed="2026-11-29", next_review_date="2026-12-06")
            client.update_projects(["p1", "p2"], due_date="2027-11-30", last_reviewed="2026-11-29", next_review_date="2026-12-06")

        source, _ = client._build_task_source(
            task_id=None, parent_task_id=None, inbox_only=False,
            project_id=None, include_completed=False, flagged_only=False,
            next_only=False, dropped_only=False, blocked_only=False,
            overdue=False, query=None, tag_prefiltered_ids=None,
            planned_after="2026-04-01", planned_before="2026-04-02",
            due_after="2026-05-01", due_before="2026-05-02",
            defer_after="2026-06-01", defer_before="2026-06-02",
        )
        scripts.append(source)

        for script in scripts:
            assert "«data isot" in script
            assert 'date "(«data isot' not in script
            assert 'to date "' not in script

    @pytest.mark.skipif(sys.platform != "darwin", reason="Requires macOS osascript")
    @pytest.mark.parametrize(
        "iso_input,expected_iso",
        [
            ("2026-01-05", "2026-01-05T00:00:00"),
            ("2026-08-09", "2026-08-09T00:00:00"),
            ("2027-05-31T17:00:00", "2027-05-31T17:00:00"),
            ("2027-07-19T09:30:45", "2027-07-19T09:30:45"),
            ("2027-11-30T17:00:00", "2027-11-30T17:00:00"),
            ("2028-02-29T23:59:59", "2028-02-29T23:59:59"),
        ],
    )
    def test_osascript_round_trip(self, client, iso_input, expected_iso):
        """macOS osascript evaluates the generated isot expression to the exact date."""
        expr = client._iso_to_applescript_date(iso_input)
        result = subprocess.run(
            ["osascript", "-e", f"return ({expr}) as «class isot» as string"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip() == expected_iso
