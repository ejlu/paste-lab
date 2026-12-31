"""Squash-merge tested Dependabot updates under the repository's branch rules."""

import json
import os
import subprocess


def api(path, *args):
    return json.loads(subprocess.check_output(["gh", "api", path, *args]))


def eligible(pr, repo, run):
    head = pr["head"]
    return (
        pr["state"] == "open"
        and not pr["draft"]
        and pr["user"]["login"] == "dependabot[bot]"
        and pr["user"]["type"] == "Bot"
        and pr["base"]["ref"] == "main"
        and (head["repo"] or {}).get("full_name") == repo
        and head["sha"] == run["head_sha"]
        and head["ref"] == run["head_branch"]
        and head["ref"].startswith(("dependabot/npm_and_yarn/", "dependabot/github_actions/"))
    )


def checks_passed(root, sha):
    # A push can finish before the PR workflow even starts.
    runs = api(f"{root}/actions/workflows/check.yml/runs?event=pull_request&head_sha={sha}")
    if not runs["workflow_runs"] or runs["workflow_runs"][0]["conclusion"] != "success":
        return False

    checks = api(f"{root}/commits/{sha}/check-runs?filter=latest&per_page=100")
    if checks["total_count"] != len(checks["check_runs"]):
        return False
    passed = {c["name"] for c in checks["check_runs"] if c["conclusion"] == "success"}
    if not {"fixtures", "package"} <= passed:
        return False
    if any(c["conclusion"] not in ("success", "skipped", "neutral") for c in checks["check_runs"]):
        return False
    status = api(f"{root}/commits/{sha}/status")
    return status["total_count"] == 0 or status["state"] == "success"


def merge_update(repo, run):
    root = f"repos/{repo}"
    sha = run["head_sha"]
    # workflow_run.pull_requests can be empty even for a PR run.
    for pr in api(f"{root}/commits/{sha}/pulls"):
        if not eligible(pr, repo, run):
            continue
        if not checks_passed(root, sha):
            print(f"Waiting for successful checks on PR #{pr['number']}.")
            return

        # GitHub rejects a changed head or any unmet branch protection rule.
        result = api(f"{root}/pulls/{pr['number']}/merge", "--method", "PUT",
                     "-f", f"sha={sha}", "-f", "merge_method=squash")
        if not result["merged"]:
            raise RuntimeError("GitHub did not merge the tested revision")
        # The GITHUB_TOKEN merge doesn't trigger the normal push workflow.
        subprocess.run(["gh", "workflow", "run", "check.yml", "--repo", repo, "--ref", "main"],
                       check=True)
        return


if __name__ == "__main__":
    with open(os.environ["GITHUB_EVENT_PATH"]) as event:
        merge_update(os.environ["GITHUB_REPOSITORY"], json.load(event)["workflow_run"])
