import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.toml"


@dataclass
class GitConfig:
    enabled: bool = False
    repo_path: str = "."
    results_dir: str = "results"
    branch: str = "main"
    week_folder_format: str = "{week}주차"
    auto_push: bool = True


@dataclass
class GitSyncResult:
    ok: bool
    skipped: bool = False
    saved_path: Path | None = None
    pushed: bool = False
    message: str = ""


def load_git_config(path: Path = CONFIG_PATH) -> GitConfig:
    """config.toml에서 [git] 설정을 읽어 반환한다."""
    if not path.exists():
        return GitConfig()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return GitConfig()

    git_cfg = data.get("git", {})
    return GitConfig(
        enabled=bool(git_cfg.get("enabled", False)),
        repo_path=str(git_cfg.get("repo_path", ".")).strip() or ".",
        results_dir=str(git_cfg.get("results_dir", "results")).strip(),
        branch=str(git_cfg.get("branch", "main")).strip() or "main",
        week_folder_format=str(git_cfg.get("week_folder_format", "{week}주차")).strip() or "{week}주차",
        auto_push=bool(git_cfg.get("auto_push", True)),
    )


def _safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("_", "-", " ") else "_" for c in name).strip()
    return cleaned or "unknown"


def _run_git(args: list[str], cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", f"{timeout}초 안에 끝나지 않았습니다. GitHub 로그인 상태를 확인하세요.")
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 1, "", "git 프로그램을 찾을 수 없습니다.")


def _push(repo_dir: Path, branch: str) -> tuple[bool, str]:
    """push한다. GitHub에 먼저 올라간 커밋이 있어 거절되면 합친 뒤 한 번 더 push한다."""
    res = _run_git(["push", "origin", branch], cwd=repo_dir, timeout=120)
    if res.returncode == 0:
        return True, ""
    error = res.stderr.strip() or res.stdout.strip()
    if "rejected" not in error:
        return False, error

    fetch = _run_git(["fetch", "origin", branch], cwd=repo_dir, timeout=120)
    if fetch.returncode != 0:
        return False, fetch.stderr.strip() or fetch.stdout.strip()
    merge = _run_git(["merge", "--no-edit", "FETCH_HEAD"], cwd=repo_dir)
    if merge.returncode != 0:
        _run_git(["merge", "--abort"], cwd=repo_dir)
        detail = merge.stderr.strip() or merge.stdout.strip()
        return False, f"GitHub의 내용과 자동으로 합치지 못했습니다. 직접 합쳐야 합니다: {detail}"

    res = _run_git(["push", "origin", branch], cwd=repo_dir, timeout=120)
    return res.returncode == 0, res.stderr.strip() or res.stdout.strip()


def _repo_dir(cfg: GitConfig) -> Path:
    repo_dir = Path(cfg.repo_path).expanduser()
    return repo_dir if repo_dir.is_absolute() else (CONFIG_PATH.parent / repo_dir).resolve()


def results_folder(week_no: int, candidate: str, config: GitConfig | None = None) -> Path:
    """결과 HTML이 들어갈 '{results_dir}/{주차}주차/{이름}' 폴더 경로를 반환한다."""
    cfg = config or load_git_config()
    base = _repo_dir(cfg) / _safe_name(cfg.results_dir) if cfg.results_dir else _repo_dir(cfg)
    return base / _safe_name(cfg.week_folder_format.format(week=week_no)) / _safe_name(candidate)


def sync_html_to_git(
    html_path: Path,
    week_no: int,
    candidate: str,
    config: GitConfig | None = None,
) -> GitSyncResult:
    """results_folder()에 저장된 HTML 결과 파일을 커밋하고 push한다."""
    cfg = config or load_git_config()
    if not cfg.enabled:
        return GitSyncResult(ok=True, skipped=True, message="Git 자동 저장이 꺼져 있습니다(config.toml).")

    if not cfg.repo_path:
        return GitSyncResult(ok=False, message="config.toml의 repo_path가 비어 있습니다.")

    repo_dir = _repo_dir(cfg)
    if not repo_dir.exists() or not (repo_dir / ".git").exists():
        return GitSyncResult(
            ok=False,
            message=f"Git 저장소를 찾을 수 없습니다(.git 폴더 없음): {repo_dir}",
        )

    week_folder = cfg.week_folder_format.format(week=week_no)
    if not cfg.auto_push:
        return GitSyncResult(
            ok=True,
            saved_path=html_path,
            pushed=False,
            message=f"결과 폴더에 저장 완료 (push 꺼짐): {html_path}",
        )

    rel_path = html_path.relative_to(repo_dir).as_posix()
    add_res = _run_git(["add", rel_path], cwd=repo_dir)
    if add_res.returncode != 0:
        return GitSyncResult(
            ok=False,
            saved_path=html_path,
            message=f"git add 실패: {add_res.stderr.strip() or add_res.stdout.strip()}",
        )

    commit_msg = f"Add {week_folder} {candidate} 모의면접 결과"
    # 바뀐 내용이 있을 때만, 이 결과 파일만 커밋한다(다른 파일의 변경은 건드리지 않음)
    changed = _run_git(["diff", "--cached", "--quiet", "--", rel_path], cwd=repo_dir).returncode != 0
    commit_res = _run_git(["commit", "-m", commit_msg, "--", rel_path], cwd=repo_dir) if changed else None
    if commit_res is not None and commit_res.returncode != 0:
        return GitSyncResult(
            ok=False,
            saved_path=html_path,
            message=f"git commit 실패: {commit_res.stderr.strip() or commit_res.stdout.strip()}",
        )

    pushed, push_error = _push(repo_dir, cfg.branch)
    if not pushed:
        return GitSyncResult(
            ok=False,
            saved_path=html_path,
            message=f"내 PC에는 커밋됐지만 GitHub push에 실패했습니다: {push_error}",
        )

    return GitSyncResult(
        ok=True,
        saved_path=html_path,
        pushed=True,
        message=f"Git 저장소 push 완료: {rel_path}",
    )
