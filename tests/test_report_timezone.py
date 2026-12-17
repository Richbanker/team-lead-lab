from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock

from scripts.team_pulse import render_report


class ReportTimezoneTests(TestCase):
    def test_utc_timestamp_is_displayed_in_moscow_time(self):
        github = Mock(web="https://github.com/example/project")
        github.issues.return_value = []
        github.pages.return_value = []
        now = datetime(2026, 12, 16, 22, 30, tzinfo=timezone.utc)

        report = render_report(github, now, "Сводка")

        self.assertTrue(report.startswith("## Сводка · 17.12.2026 01:30 МСК\n"))
        github.issues.assert_any_call(
            state="closed", labels="team:task", since="2026-12-15T22:30:00Z"
        )
