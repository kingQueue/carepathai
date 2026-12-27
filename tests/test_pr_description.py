import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "describe_pr", ROOT / ".github" / "scripts" / "describe_pr.py"
)
describe_pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(describe_pr)

PULL = {"changed_files": 3, "additions": 20, "deletions": 5, "body": "", "base": {"ref": "release"}}


def commit(message, parents=1, sha="abcdef1234"):
    return {"sha": sha, "parents": [{}] * parents, "commit": {"message": message}}


def test_the_description_is_written_from_the_commits():
    text = describe_pr.describe(
        PULL,
        [
            commit("First change"),
            commit("Merge pull request #1", parents=2),
            commit(
                "Fix costs\n\n- Use the standard\n  rate.\n- Raise limits."
                "\n\nCo-Authored-By: A <a@b.c>"
            ),
        ],
        "Merging this deploys it.",
    )
    assert text.index("### Fix costs") < text.index("### First change")
    assert "- Use the standard rate.\n- Raise limits." in text
    assert "Merge pull request" not in text and "Co-Authored-By" not in text
    assert "3 files changed, 20 lines added, 5 removed." in text
    assert "Merging this deploys it." in text


def test_commit_text_cannot_notify_people_or_change_the_version_or_the_markers():
    text = describe_pr.describe(PULL, [commit(f"[major] hi @someone {describe_pr.END}")])
    assert "[major]" not in text and "@someone" not in text
    assert text.count(describe_pr.END) == 1


def test_only_empty_or_generated_descriptions_change():
    new = describe_pr.describe(PULL, [commit("New")])
    old = describe_pr.describe(PULL, [commit("Old")])
    assert describe_pr.updated(None, new) == new
    assert describe_pr.updated(" \n", new) == new
    assert describe_pr.updated("I wrote this.", new) is None
    assert describe_pr.updated(new, new) is None
    # GitHub stores what a person typed around the generated part with Windows line endings.
    assert describe_pr.updated(new.replace("\n", "\r\n"), new) is None
    assert describe_pr.updated(f"Mine.\n\n{old}\n\nAlso mine.", new) == (
        f"Mine.\n\n{new}\n\nAlso mine."
    )


def test_a_long_history_stays_within_githubs_limit():
    commits = [commit(f"Change {index}\n\n" + "x" * 5000) for index in range(40)]
    text = describe_pr.describe(PULL, commits)
    assert len(text) < 65_536 and text.endswith(describe_pr.END)


@pytest.mark.parametrize("number,expected", [("9", [9]), ("", [8, 9])])
def test_which_pull_requests_are_written(monkeypatch, capsys, number, expected):
    bodies = {7: "Written by hand", 8: None, 9: ""}
    written = []

    def api(path, body=None):
        if body is not None:
            written.append(int(path.split("/")[1]))
            return {}
        if path.startswith("pulls?"):
            return [{"number": key, "body": value} for key, value in bodies.items()]
        if "/commits" in path:
            return [commit("A change")]
        return {**PULL, "body": bodies[int(path.split("/")[1])]}

    monkeypatch.setattr(describe_pr, "api", api)
    monkeypatch.setenv("PR_NUMBER", number)
    describe_pr.main()
    assert written == expected


def test_the_workflow_has_only_the_access_it_needs():
    text = (ROOT / ".github" / "workflows" / "pr-description.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read", "pull-requests": "write"}
    # pull_request_target would run with write access for pull requests from forks.
    assert "pull_request_target" not in text
    assert "head.repo.full_name == github.repository" in workflow["jobs"]["describe"]["if"]
