import shutil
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


def _run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def sync_html_to_git(
    html_path: Path,
    week_no: int,
    candidate: str,
    config: GitConfig | None = None,
) -> GitSyncResult:
    """HTML 결과 파일을 Git 저장소의 '{주차}주차/{이름}/' 폴더에 저장하고 필요 시 push한다."""
    cfg = config or load_git_config()
    if not cfg.enabled:
        return GitSyncResult(ok=True, skipped=True, message="Git 자동 저장이 꺼져 있습니다(config.toml).")

    if not cfg.repo_path:
        return GitSyncResult(ok=False, message="config.toml의 repo_path가 비어 있습니다.")

    repo_dir = Path(cfg.repo_path).expanduser()
    if not repo_dir.is_absolute():
        repo_dir = (CONFIG_PATH.parent / repo_dir).resolve()
    if not repo_dir.exists() or not (repo_dir / ".git").exists():
        return GitSyncResult(
            ok=False,
            message=f"Git 저장소를 찾을 수 없습니다(.git 폴더 없음): {repo_dir}",
        )

    week_folder = cfg.week_folder_format.format(week=week_no)
    base_dir = repo_dir / _safe_name(cfg.results_dir) if cfg.results_dir else repo_dir
    target_dir = base_dir / _safe_name(week_folder) / _safe_name(candidate)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / html_path.name
    shutil.copy2(html_path, target_path)

    if not cfg.auto_push:
        return GitSyncResult(
            ok=True,
            saved_path=target_path,
            pushed=False,
            message=f"Git 폴더에 복사 완료 (push 꺼짐): {target_path}",
        )

    rel_path = target_path.relative_to(repo_dir).as_posix()
    add_res = _run_git(["add", rel_path], cwd=repo_dir)
    if add_res.returncode != 0:
        return GitSyncResult(
            ok=False,
            saved_path=target_path,
            message=f"git add 실패: {add_res.stderr.strip() or add_res.stdout.strip()}",
        )

    commit_msg = f"Add {week_folder} {candidate} 모의면접 결과"
    commit_res = _run_git(["commit", "-m", commit_msg], cwd=repo_dir)
    if commit_res.returncode != 0 and "nothing to commit" not in (commit_res.stdout + commit_res.stderr).lower():
        return GitSyncResult(
            ok=False,
            saved_path=target_path,
            message=f"git commit 실패: {commit_res.stderr.strip() or commit_res.stdout.strip()}",
        )

    push_res = _run_git(["push", "origin", cfg.branch], cwd=repo_dir)
    if push_res.returncode != 0:
        return GitSyncResult(
            ok=False,
            saved_path=target_path,
            message=f"git push 실패 (로컬 복사는 완료됨): {push_res.stderr.strip() or push_res.stdout.strip()}",
        )

    return GitSyncResult(
        ok=True,
        saved_path=target_path,
        pushed=True,
        message=f"Git 저장소 push 완료: {rel_path}",
    )
