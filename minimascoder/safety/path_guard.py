from __future__ import annotations

from pathlib import Path


SECRET_NAMES = {".env", ".env.local", ".env.production", ".env.development"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}


class PathSafetyError(ValueError):
    pass


def is_secret_path(path: str | Path) -> bool:
    p = Path(str(path).replace("\\", "/"))
    return p.name.lower() in SECRET_NAMES or p.suffix.lower() in SECRET_SUFFIXES


def safe_path(root: str | Path, user_path: str) -> Path:
    """把用户路径限制在 workdir 内，防止 ../ 路径逃逸。"""
    root_path = Path(root).resolve()
    if not user_path or not user_path.strip():
        return root_path

    cleaned = user_path.strip().replace("\\", "/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]

    target = (root_path / cleaned).resolve()
    try:
        target.relative_to(root_path)
    except ValueError as exc:
        raise PathSafetyError(f"禁止访问 workdir 外部路径：{user_path}") from exc

    if is_secret_path(cleaned):
        raise PathSafetyError(f"禁止访问敏感文件：{user_path}")

    return target
