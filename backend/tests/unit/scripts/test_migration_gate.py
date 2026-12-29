import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[4] / ".github/workflows/migration-tests.yml"


def workflow():
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


def test_migration_required_check_exists_for_unrelated_prs():
    definition = workflow()
    assert "paths" not in definition["on"]["pull_request"]
    assert "paths" in definition["on"]["push"]
    push_paths = set(definition["on"]["push"]["paths"])
    assert "backend/packages/harness/deerflow/persistence/**" in push_paths
    assert "backend/app/agentplatform/persistence/**" in push_paths
    assert definition["jobs"]["migration-gate"]["name"] == "Migration Gate"


def test_migration_workflow_runs_both_sqlite_and_postgres_16():
    definition = workflow()
    jobs = definition["jobs"]
    assert "migration-sqlite" in jobs
    assert "migration-postgres" in jobs

    pg_job = jobs["migration-postgres"]
    pg_service = pg_job["services"]["postgres"]
    assert pg_service["image"].startswith("postgres:16")

    pg_yaml = str(pg_job)
    assert "--extra postgres" in pg_yaml
    assert "DEERFLOW_TEST_POSTGRES_URL" in pg_yaml
    assert "downgrade" in pg_yaml
    assert "heads" in pg_yaml

    sqlite_yaml = str(jobs["migration-sqlite"])
    assert "downgrade" in sqlite_yaml
    assert "heads" in sqlite_yaml
    assert "TestSqliteWalPragma" in sqlite_yaml

    assert set(jobs["migration-gate"]["needs"]) == {
        "select-migration",
        "migration-sqlite",
        "migration-postgres",
    }


@pytest.mark.parametrize(
    "selected,sqlite_result,postgres_result,selection_result,expected",
    [
        ("false", "skipped", "skipped", "success", 0),
        ("true", "success", "success", "success", 0),
        ("true", "failure", "success", "success", 1),
        ("true", "success", "failure", "success", 1),
        ("true", "cancelled", "success", "success", 1),
        ("true", "success", "cancelled", "success", 1),
        ("true", "skipped", "success", "success", 1),
        ("true", "success", "skipped", "success", 1),
        ("true", "", "success", "success", 1),
        ("true", "success", "", "success", 1),
        ("false", "skipped", "skipped", "failure", 1),
        ("", "skipped", "skipped", "success", 1),
    ],
)
def test_migration_gate_requires_selected_success(selected, sqlite_result, postgres_result, selection_result, expected):
    script = workflow()["jobs"]["migration-gate"]["steps"][0]["run"]
    output = subprocess.run(
        ["bash", "-e", "-c", script],
        env={
            **os.environ,
            "RUN_MIGRATION": selected,
            "SQLITE_RESULT": sqlite_result,
            "POSTGRES_RESULT": postgres_result,
            "SELECT_RESULT": selection_result,
        },
        capture_output=True,
        text=True,
    )
    assert (output.returncode == 0) == (expected == 0), output.stderr


def test_migration_selector_detects_control_plane_and_deletion_and_rejects_invalid_refs(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    migration = tmp_path / "backend/packages/harness/deerflow/persistence/example.py"
    migration.parent.mkdir(parents=True)
    migration.write_text("example = 1\n")
    git("add", ".")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("rm", str(migration.relative_to(tmp_path)))
    git("commit", "-m", "delete migration input")
    head = git("rev-parse", "HEAD")
    selector = workflow()["jobs"]["select-migration"]["steps"][1]["run"]
    output_file = tmp_path / "github-output"

    def select(base_sha, head_sha, draft="false"):
        output_file.write_text("")
        result = subprocess.run(
            ["bash", "-e", "-c", selector],
            cwd=tmp_path,
            env={
                **os.environ,
                "EVENT_NAME": "pull_request",
                "IS_DRAFT": draft,
                "BASE_SHA": base_sha,
                "HEAD_SHA": head_sha,
                "GITHUB_OUTPUT": str(output_file),
            },
            capture_output=True,
            text=True,
        )
        return result.returncode, output_file.read_text()

    assert select(base, head) == (0, "required=true\n")

    # Control-plane migration tree change MUST trigger migration CI (was blind spot!)
    cp_migration = tmp_path / "backend/app/agentplatform/persistence/migrations/versions/20261226_probe.py"
    cp_migration.parent.mkdir(parents=True)
    cp_migration.write_text("revision = '20261226_probe'\n")
    git("add", ".")
    git("commit", "-m", "add control-plane migration")
    cp_head = git("rev-parse", "HEAD")
    assert select(head, cp_head) == (0, "required=true\n")

    (tmp_path / "README.md").write_text("Documentation\n")
    git("add", ".")
    git("commit", "-m", "unrelated documentation")
    assert select(cp_head, "HEAD") == (0, "required=false\n")
    assert select("invalid-ref", "HEAD")[0] != 0
    assert select(base, "HEAD", draft="true") == (0, "required=false\n")
