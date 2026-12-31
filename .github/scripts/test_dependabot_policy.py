import unittest
from unittest.mock import patch

from dependabot_policy import eligible, merge_update


REPO = "owner/project"
RUN = {"head_sha": "tested", "head_branch": "dependabot/npm_and_yarn/dev-patches-123"}
HEAD = {"repo": {"full_name": REPO}, "sha": RUN["head_sha"], "ref": RUN["head_branch"]}
PR = {"number": 23, "state": "open", "draft": False, "base": {"ref": "main"},
      "user": {"login": "dependabot[bot]", "type": "Bot"}, "head": HEAD}
CI = {"workflow_runs": [{"conclusion": "success"}]}
CHECKS = {"total_count": 3, "check_runs": [
    {"name": "fixtures", "conclusion": "success"},
    {"name": "package", "conclusion": "success"},
    {"name": "deploy", "conclusion": "skipped"},
]}


class MergePolicyTest(unittest.TestCase):
    def test_grouped_and_individual_updates(self):
        for ref in (RUN["head_branch"], "dependabot/npm_and_yarn/vite-9.0.0",
                    "dependabot/github_actions/actions/checkout-8"):
            self.assertTrue(eligible(PR | {"head": HEAD | {"ref": ref}}, REPO,
                                     RUN | {"head_branch": ref}))

    def test_rejects_other_pulls_or_changed_heads(self):
        for change in ({"state": "closed"}, {"draft": True}, {"base": {"ref": "release"}},
                       {"user": {"login": "someone", "type": "User"}},
                       {"head": HEAD | {"repo": {"full_name": "fork/project"}}},
                       {"head": HEAD | {"sha": "newer"}}, {"head": HEAD | {"repo": None}}):
            self.assertFalse(eligible(PR | change, REPO, RUN))
        ref = "dependabot/docker/image-3"
        self.assertFalse(eligible(PR | {"head": HEAD | {"ref": ref}}, REPO,
                                  RUN | {"head_branch": ref}))

    @patch("dependabot_policy.subprocess.run")
    @patch("dependabot_policy.api")
    def test_waits_for_pr_ci_checks_and_statuses(self, api, dispatch):
        for responses in (
            [{"workflow_runs": []}],
            [{"workflow_runs": [{"conclusion": "failure"}]}],
            [CI, {"total_count": 1, "check_runs": CHECKS["check_runs"][:1]}],
            [CI, {"total_count": 3, "check_runs": CHECKS["check_runs"][:2] +
                  [{"name": "extra", "conclusion": None}]}],
            [CI, CHECKS, {"total_count": 1, "state": "failure"}],
        ):
            api.side_effect = [[PR], *responses]
            merge_update(REPO, RUN)
        dispatch.assert_not_called()

    @patch("dependabot_policy.subprocess.run")
    @patch("dependabot_policy.api")
    def test_pins_merge_and_only_refreshes_pages_after_success(self, api, dispatch):
        for merged in (False, True):
            api.side_effect = [[PR], CI, CHECKS, {"total_count": 0}, {"merged": merged}]
            if not merged:
                with self.assertRaises(RuntimeError):
                    merge_update(REPO, RUN)
                dispatch.assert_not_called()
                continue
            merge_update(REPO, RUN)
            api.assert_called_with(f"repos/{REPO}/pulls/23/merge", "--method", "PUT",
                                   "-f", "sha=tested", "-f", "merge_method=squash")
            dispatch.assert_called_once_with(
                ["gh", "workflow", "run", "check.yml", "--repo", REPO, "--ref", "main"],
                check=True,
            )
