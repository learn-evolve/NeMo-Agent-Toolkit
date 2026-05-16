"""Wrap GitPython to manage experiment branches on an innate-os clone (§9.1).

All ops are idempotent: creating a branch that already exists is a no-op,
applying a diff that's already applied is a no-op, reaping a branch that's
already gone is a no-op.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from git import Repo
from git.exc import GitCommandError

from harness_control.errors import HarnessError

from .policies import BranchMeta, PromoteSettings, should_reap

EXPERIMENT_PREFIX = "skill/"


@dataclass
class BranchInfo:
    """Lightweight branch info returned by reap_stale()."""

    name: str
    last_commit_iso: str
    deleted: bool
    reason: str


def _utc_compact(now: datetime | None = None) -> str:
    """Return UTC time as a compact ISO8601 string (matches harness_control.ids)."""
    n = now if now is not None else datetime.now(timezone.utc)
    return n.strftime("%Y%m%dT%H%M%SZ")


def _branch_name(skill: str, exp_id: str) -> str:
    """Compose the canonical experiment-branch name (§9.2)."""
    return f"{EXPERIMENT_PREFIX}{skill}/{exp_id}"


class BranchManager:
    """Idempotent git ops against a single innate-os clone."""

    def __init__(self, repo_path: str | os.PathLike[str], base_branch: str = "main") -> None:
        """Open the GitPython Repo at repo_path; verify it's a valid repo."""
        path = Path(repo_path)
        try:
            self.repo = Repo(str(path))
        except Exception as exc:
            raise HarnessError(f"not a git repo: {path}") from exc
        if self.repo.bare:
            raise HarnessError(f"repo is bare: {path}")
        self.base_branch = base_branch

    # -- creation -------------------------------------------------------------

    def new_experiment_branch(
        self,
        skill: str,
        exp_id: str,
        *,
        from_branch: str | None = None,
    ) -> str:
        """Create skill/<name>/<exp_id> off main; return its name (idempotent)."""
        if "/" in skill:
            raise HarnessError(f"skill must not contain '/': {skill!r}")
        if not exp_id.startswith("exp-"):
            exp_id = f"exp-{exp_id}" if not exp_id else exp_id
        name = _branch_name(skill, exp_id)
        base = from_branch or self.base_branch
        if name in {h.name for h in self.repo.heads}:
            return name
        try:
            self.repo.git.branch(name, base)
        except GitCommandError as exc:
            raise HarnessError(f"failed to create branch {name}: {exc}") from exc
        return name

    # -- diff application -----------------------------------------------------

    def apply_proposal_diff(self, branch: str, diff_path: str | os.PathLike[str]) -> bool:
        """Apply diff_path to `branch`. Returns True on apply, False if already applied."""
        diff = Path(diff_path)
        if not diff.is_file():
            raise HarnessError(f"diff not found: {diff}")
        self._checkout(branch)
        try:
            self.repo.git.apply("--check", str(diff))
        except GitCommandError:
            try:
                self.repo.git.apply("--check", "--reverse", str(diff))
                return False
            except GitCommandError as exc:
                raise HarnessError(
                    f"diff does not apply cleanly to {branch}: {exc}",
                ) from exc
        try:
            self.repo.git.apply(str(diff))
        except GitCommandError as exc:
            raise HarnessError(f"git apply failed: {exc}") from exc
        return True

    # -- commit ---------------------------------------------------------------

    def commit(
        self,
        branch: str,
        message: str,
        *,
        add_paths: Iterable[str | os.PathLike[str]] | None = None,
        allow_empty: bool = False,
    ) -> str | None:
        """Stage changes on `branch`, commit. Returns commit SHA or None if nothing to commit."""
        self._checkout(branch)
        if add_paths is None:
            self.repo.git.add(A=True)
        else:
            for p in add_paths:
                self.repo.git.add(str(p))
        if not allow_empty and not self.repo.is_dirty(
            index=True, working_tree=False, untracked_files=False,
        ):
            return None
        args = ["-m", message]
        if allow_empty:
            args.append("--allow-empty")
        try:
            self.repo.git.commit(*args)
        except GitCommandError as exc:
            raise HarnessError(f"git commit failed: {exc}") from exc
        return self.repo.head.commit.hexsha

    # -- reaping --------------------------------------------------------------

    def reap_stale(
        self,
        retention_days: int = 14,
        *,
        open_pr_branches: Iterable[str] | None = None,
        keep_tagged_branches: Iterable[str] | None = None,
        now: datetime | None = None,
        dry_run: bool = False,
    ) -> list[BranchInfo]:
        """Delete stale experiment branches (§9.5). Returns the decision list."""
        open_set = set(open_pr_branches or [])
        keep_set = set(keep_tagged_branches or [])
        settings = PromoteSettings(branch_retention_days=retention_days)
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
        results: list[BranchInfo] = []
        for head in list(self.repo.heads):
            if not head.name.startswith(EXPERIMENT_PREFIX):
                continue
            if head.name == (self.repo.active_branch.name if not self.repo.head.is_detached else ""):
                results.append(BranchInfo(head.name, "", False, "checked-out branch"))
                continue
            commit_dt = datetime.fromtimestamp(head.commit.committed_date, tz=timezone.utc)
            iso = commit_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            bm = BranchMeta(
                name=head.name,
                last_commit_iso=iso,
                has_open_pr=head.name in open_set,
                keep_tag=head.name in keep_set,
            )
            reap, reason = should_reap(bm, settings, now=now or datetime.now(timezone.utc))
            if reap and commit_dt < cutoff and not dry_run:
                try:
                    self.repo.git.branch("-D", head.name)
                    results.append(BranchInfo(head.name, iso, True, reason))
                    continue
                except GitCommandError as exc:
                    results.append(BranchInfo(head.name, iso, False, f"delete failed: {exc}"))
                    continue
            results.append(BranchInfo(head.name, iso, False, reason))
        return results

    # -- internal -------------------------------------------------------------

    def _checkout(self, branch: str) -> None:
        """Idempotent checkout of `branch`."""
        try:
            current = (
                self.repo.active_branch.name
                if not self.repo.head.is_detached
                else None
            )
        except TypeError:
            current = None
        if current == branch:
            return
        if branch not in {h.name for h in self.repo.heads}:
            raise HarnessError(f"branch does not exist: {branch}")
        try:
            self.repo.git.checkout(branch)
        except GitCommandError as exc:
            raise HarnessError(f"git checkout {branch} failed: {exc}") from exc


__all__ = ["BranchInfo", "BranchManager", "EXPERIMENT_PREFIX"]
