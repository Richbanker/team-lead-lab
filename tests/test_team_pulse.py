from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, call
from urllib.parse import urlencode

from scripts.team_pulse import ROW_LIMIT, GitHub, markdown_text, render_report, task_status


def issue(number, *labels, assignees=(), **fields):
    return {
        "number": number,
        "title": f"Задача {number}",
        "labels": [{"name": label} for label in labels],
        "assignees": [{"login": login} for login in assignees],
        "updated_at": "2026-11-19T10:00:00Z",
        **fields,
    }


class ReportTests(TestCase):
    def assert_attention_links(self, report, repo, blockers, review):
        filters = 'is:issue is:open label:"team:task"'
        blocker_query = urlencode({"q": f'{filters} label:"status:blocked"'})
        review_query = urlencode({"q": f'{filters} -label:"status:blocked" label:"status:in-review"'})
        self.assertEqual(
            report.split("\n\n", 2)[1],
            f"- [Блокеры · **{blockers}**]({repo}/issues?{blocker_query})\n"
            f"- [На ревью · **{review}**]({repo}/issues?{review_query})\n"
            f"- [История запусков]({repo}/actions/workflows/team-pulse.yml)",
        )

    def test_blockers_take_precedence_when_labels_overlap(self):
        task = issue(1, "status:in-review", "status:blocked", assignees=("Richbanker",))
        self.assertEqual(task_status(task), "Блокеры")
        self.assertEqual(task_status(issue(2, assignees=("Richbanker",))), "Назначены")
        self.assertEqual(task_status(issue(3)), "Без исполнителя")
        self.assertEqual(task_status(issue(4, "status:ready")), "Готовы к запуску")

    def test_attention_counts_follow_the_report_status_priority(self):
        github = Mock(web="https://github.com/Richbanker/team-lead-lab")
        tasks = [
            issue(1, "status:in-review", "status:blocked"),
            issue(2, "status:blocked"),
            issue(3, "status:in-review"),
            issue(4, "status:ready"),
        ]
        github.issues.side_effect = [[], tasks, []]
        github.pages.return_value = []
        now = datetime(2026, 11, 24, 13, tzinfo=timezone(timedelta(hours=3)))
        report = render_report(github, now, "Сводка")

        self.assert_attention_links(report, github.web, 2, 1)
        self.assertIn("### Блокеры (2)", report)
        self.assertIn("### На ревью (1)", report)

    def test_attention_counts_show_zero_without_tasks(self):
        github = Mock(web="https://github.com/example/other-project")
        github.issues.return_value = []
        github.pages.return_value = []
        now = datetime(2026, 11, 24, 13, tzinfo=timezone(timedelta(hours=3)))
        report = render_report(github, now, "Сводка")

        self.assert_attention_links(report, github.web, 0, 0)
        self.assertIn("### Блокеры (0)", report)
        self.assertIn("### На ревью (0)", report)

    def test_only_recent_completed_tasks_count_as_accepted(self):
        github = Mock(web="https://github.com/Richbanker/team-lead-lab")
        github.issues.side_effect = [
            [issue(1)],
            [issue(2, "status:in-review")],
            [
                issue(3, closed_at="2026-11-18T10:00:00Z", state_reason="completed"),
                issue(4, closed_at="2026-11-18T09:59:59Z", state_reason="completed"),
                issue(5, closed_at="2026-11-19T09:00:00Z", state_reason="not_planned"),
                issue(7, closed_at="2026-11-19T10:00:01Z", state_reason="completed"),
            ],
        ]
        github.pages.return_value = [{"number": 6, "title": "Проверка", "draft": True}]
        midday = datetime(2026, 11, 19, 13, tzinfo=timezone(timedelta(hours=3)))
        report = render_report(github, midday, "Обеденная сводка")
        self.assertIn("принято за 24 часа **1**", report)
        self.assertIn("### На ревью (1)", report)
        self.assertIn("/issues/3", report)
        self.assertIn("/pull/6) Проверка (черновик)", report)
        self.assertNotIn("/issues/4", report)
        self.assertNotIn("/issues/5", report)
        self.assertNotIn("/issues/7", report)

    def test_title_formatting_neutralizes_markup_and_mentions(self):
        self.assertEqual(markdown_text("@someone\n**wow** <img>"), r"&#64;someone \*\*wow\*\* &lt;img&gt;")

    def test_inactive_tasks_include_exact_cutoff_and_show_oldest_first(self):
        repo_url = "https://github.com/Richbanker/team-lead-lab"
        github = Mock(web=repo_url)
        github.issues.side_effect = [
            [],
            [
                issue(1, updated_at="2026-11-17T10:00:01Z"),
                issue(2, updated_at="2026-11-17T10:00:00Z", assignees=("Richbanker",)),
                issue(3, updated_at="2026-11-17T09:59:59Z"),
            ],
            [],
        ]
        github.pages.return_value = []
        midday = datetime(2026, 11, 19, 13, tzinfo=timezone(timedelta(hours=3)))
        report = render_report(github, midday, "Обеденная сводка")
        self.assertIn(
            "### Без движения 48 часов (2)\n\n"
            f"- [#3]({repo_url}/issues/3) Задача 3\n"
            f"- [#2]({repo_url}/issues/2) Задача 2 · Richbanker\n\n"
            "### Открытые PR",
            report,
        )

    def test_inactive_section_limits_rows_but_shows_total(self):
        repo_url = "https://github.com/Richbanker/team-lead-lab"
        github = Mock(web=repo_url)
        total = ROW_LIMIT + 1
        tasks = [issue(number, updated_at="2026-11-17T09:00:00Z") for number in range(1, total + 1)]
        github.issues.side_effect = [[], tasks, []]
        github.pages.return_value = []
        now = datetime(2026, 11, 19, 10, tzinfo=timezone.utc)
        report = render_report(github, now, "Обеденная сводка")
        heading = f"### Без движения 48 часов ({total})\n\n"
        self.assertIn(heading, report)
        inactive_section = report.partition(heading)[2].partition("\n\n### ")[0]
        self.assertEqual(inactive_section.count(f"]({repo_url}/issues/"), ROW_LIMIT)
        self.assertIn(f"[Открыть полный список]({repo_url}/issues)", inactive_section)


    def test_open_pull_section_limits_rows_and_preserves_total(self):
        repo_url = "https://github.com/Richbanker/team-lead-lab"
        github = Mock(web=repo_url)
        github.issues.return_value = []
        total = ROW_LIMIT + 1
        github.pages.return_value = [
            {"number": number, "title": f"PR {number}", "draft": number == 1}
            for number in range(1, total + 1)
        ]
        now = datetime(2026, 11, 19, 13, tzinfo=timezone(timedelta(hours=3)))
        report = render_report(github, now, "Сводка")
        heading = f"### Открытые PR ({total})\n\n"
        self.assertIn(heading, report)
        pull_section = report.partition(heading)[2].partition("\n\n### ")[0]
        self.assertEqual(pull_section.count(f"]({repo_url}/pull/"), ROW_LIMIT)
        self.assertIn(f"[#1]({repo_url}/pull/1) PR 1 (черновик)", pull_section)
        self.assertIn(f"[#{ROW_LIMIT}]({repo_url}/pull/{ROW_LIMIT}) PR {ROW_LIMIT}", pull_section)
        self.assertNotIn(f"[#{total}](", pull_section)
        self.assertIn(f"[Открыть полный список]({repo_url}/pulls)", pull_section)


class GitHubTests(TestCase):
    def setUp(self):
        self.github = GitHub("Richbanker/team-lead-lab", "test-token")
        self.github.request = Mock()

    def test_accepts_repository_id_pagination(self):
        next_page = "https://api.github.com/repositories/1/issues?page=2"
        self.github.request.side_effect = [([issue(1)], f'<{next_page}>; rel="next"'), ([issue(2)], "")]
        self.assertEqual([item["number"] for item in self.github.issues()], [1, 2])
        self.github.request.assert_called_with(next_page)

    def test_report_retry_updates_existing_bot_comment_only(self):
        marker = "<!-- team-pulse:2026-11-19:morning -->"
        day_start = "2026-11-18T21:00:00Z"
        self.github.pages = Mock(return_value=[
            {"id": 1, "user": {"login": "visitor"}, "body": f"{marker}\nVisitor text"},
            {"id": 2, "user": {"login": "github-actions[bot]"}, "body": f"{marker}\nOld report"},
        ])
        self.github.request.return_value = ({"html_url": "https://github.com/example#issuecomment-2"}, "")
        body = f"{marker}\nNew report"
        report_url = self.github.publish(1, marker, body, day_start)
        self.assertTrue(report_url.endswith("#issuecomment-2"))
        self.github.pages.assert_called_once_with("issues/1/comments", since=day_start)
        self.github.request.assert_called_once_with(f"{self.github.api}/issues/comments/2", "PATCH", {"body": body})


class GitHubPublishTests(TestCase):
    def setUp(self):
        self.github = GitHub("Richbanker/team-lead-lab", "test-token")
        self.github.request = Mock()
        self.marker = "<!-- team-pulse:2026-11-23:morning -->"
        self.report = f"{self.marker}\nУтренняя сводка"
        self.day_start = "2026-11-22T21:00:00Z"
        self.comments_url = f"{self.github.api}/issues/1/comments"
        query = urlencode({"per_page": 100, "since": self.day_start})
        self.read_comments = call(f"{self.comments_url}?{query}")
        self.comment_url = "https://github.com/Richbanker/team-lead-lab/issues/1#issuecomment-2"

    def test_first_publication_posts_once_and_returns_the_new_url(self):
        self.github.request.side_effect = [([], ""), ({"html_url": self.comment_url}, "")]

        url = self.github.publish(1, self.marker, self.report, self.day_start)

        self.assertEqual(url, self.comment_url)
        self.assertEqual(self.github.request.call_args_list, [
            self.read_comments,
            call(self.comments_url, "POST", {"body": self.report}),
        ])

    def test_unchanged_report_reuses_the_existing_url_without_writing(self):
        comment = {
            "id": 2,
            "user": {"login": "github-actions[bot]"},
            "body": self.report,
            "html_url": self.comment_url,
        }
        self.github.request.return_value = ([comment], "")

        url = self.github.publish(1, self.marker, self.report, self.day_start)

        self.assertEqual(url, self.comment_url)
        self.assertEqual(self.github.request.call_args_list, [self.read_comments])

    def test_comment_from_another_window_is_preserved(self):
        comment = {
            "id": 1,
            "user": {"login": "github-actions[bot]"},
            "body": "<!-- team-pulse:2026-11-23:noon -->\nОбеденная сводка",
            "html_url": "https://github.com/Richbanker/team-lead-lab/issues/1#issuecomment-1",
        }
        self.github.request.side_effect = [([comment], ""), ({"html_url": self.comment_url}, "")]

        url = self.github.publish(1, self.marker, self.report, self.day_start)

        self.assertEqual(url, self.comment_url)
        self.assertEqual(self.github.request.call_args_list, [
            self.read_comments,
            call(self.comments_url, "POST", {"body": self.report}),
        ])

    def test_existing_report_on_second_page_is_not_duplicated(self):
        next_page = f"{self.comments_url}?page=2&per_page=100"
        existing = {
            "id": 2,
            "user": {"login": "github-actions[bot]"},
            "body": self.report,
            "html_url": self.comment_url,
        }
        unrelated = {
            "id": 1,
            "user": {"login": "visitor"},
            "body": self.report,
        }
        self.github.request.side_effect = [
            ([unrelated], f'<{next_page}>; rel="next"'),
            ([existing], ""),
        ]

        self.assertEqual(self.github.publish(1, self.marker, self.report, self.day_start), self.comment_url)
        self.assertEqual(self.github.request.call_args_list, [self.read_comments, call(next_page)])
