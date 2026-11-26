"""Install the Doubao search key into an env file without printing it."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def set_value(lines: list[str], name: str, value: str) -> list[str]:
    prefix = f"{name}="
    replacement = f"{prefix}{value}\n"
    output = []
    replaced = False
    for line in lines:
        if line.startswith(prefix):
            if not replaced:
                output.append(replacement)
                replaced = True
            continue
        output.append(line)
    if not replaced:
        if output and not output[-1].endswith("\n"):
            output[-1] += "\n"
        output.append(replacement)
    return output


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    env_path = Path(sys.argv[1])
    key_path = Path(sys.argv[2])
    key = key_path.read_text(encoding="utf-8").strip()
    if len(key) < 20 or any(char.isspace() for char in key):
        raise ValueError("invalid key file")
    lines = env_path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines = set_value(lines, "DOUBAO_SEARCH_API_KEY", key)
    lines = set_value(lines, "DOUBAO_SEARCH_MONTHLY_LIMIT", "480")
    temporary = env_path.with_name(f".{env_path.name}.tmp")
    temporary.write_text("".join(lines), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, env_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
