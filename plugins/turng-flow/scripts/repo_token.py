"""The GitHub token of this repository. The owner runs it in a terminal; the token is typed at a hidden prompt.

  repo_token.py set      save a fine-grained token for this repository only, then check it
  repo_token.py check    check the saved token against GitHub
  repo_token.py remove   delete the saved token and the git settings that use it

The token is a file outside the repository, readable only by this account, so it is never committed and a container
that mounts the repository does not get it. Only the local git config of this repository points to it: git uses it for
push and fetch here, merge.py passes it to `gh`, and `gh` itself is never logged in for the whole machine.
It limits which repository can be changed. It does not stop another program of this account from reading the file.
"""
from __future__ import annotations

import getpass
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

KEY = "turng-flow.tokenfile"
HELPER = "credential.https://github.com.helper"
PREFIX = "github_pat_"
READS = {"Metadata": "repos/{slug}", "Actions (read)": "repos/{slug}/actions/runs?per_page=1",
         "Pull requests": "repos/{slug}/pulls?per_page=1", "Contents": "repos/{slug}/commits?per_page=1",
         "Commit statuses (read)": "repos/{slug}/commits/HEAD/status"}


class NoToken(Exception):
    pass


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def token(cwd: Path) -> str:
    """The token of the repository at cwd."""
    name = git(cwd, "config", "--local", "--get", KEY).stdout.strip()
    try:
        value = Path(name).read_text(encoding="utf-8").strip() if name else ""
    except OSError:
        value = ""
    if not value:
        raise NoToken("this repository has no GitHub token; the owner saves one with repo_token.py set")
    return value


def gh_env(cwd: Path) -> dict[str, str]:
    return os.environ | {"GH_TOKEN": token(cwd)}


def slug(cwd: Path) -> str:
    url = git(cwd, "remote", "get-url", "origin").stdout.strip()
    found = re.fullmatch(r"https://(?:[^@/]+@)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?", url)
    if not found:
        sys.exit(f"repo_token.py: origin must be an https://github.com address, not {url or 'empty'}")
    return "/".join(found.groups())


def configure(cwd: Path, path: Path) -> None:
    script = f'f() {{ test "$1" = get && echo username=x-access-token && echo "password=$(cat {shlex.quote(str(path))})"; }}; f'
    git(cwd, "config", "--local", "--unset-all", HELPER)
    # The empty value drops the helpers of the machine, so no other login is used here.
    for args in (("--add", HELPER, ""), ("--add", HELPER, "!" + script), (KEY, str(path))):
        out = git(cwd, "config", "--local", *args)
        if out.returncode != 0:
            sys.exit(f"repo_token.py: git config failed: {out.stderr.strip()}")


def save(cwd: Path, name: str, value: str) -> Path:
    if not re.fullmatch(PREFIX + r"\w+", value):
        sys.exit(f"repo_token.py: not saved. A fine-grained token starts with {PREFIX}; a classic token opens every "
                 "repository of the account.")
    folder = Path.home() / ".config/turng-flow/tokens"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / name.replace("/", "__")
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
        fh.write(value + "\n")
    configure(cwd, path)
    return path


def check(cwd: Path, name: str) -> bool:
    good = True
    for label, address in READS.items():
        try:
            out = subprocess.run(["gh", "api", "--silent", address.format(slug=name)], cwd=cwd, env=gh_env(cwd),
                                 capture_output=True, text=True)
        except FileNotFoundError:
            sys.exit("repo_token.py: the GitHub command line tool `gh` is not installed")
        good &= out.returncode == 0
        print(f"{label}: " + ("ok" if out.returncode == 0 else f"FAILED {out.stderr.strip()}"))
    print("The token can read what merge.py needs. The first push and pull request prove that it can write."
          if good else "Correct the permissions of the token on GitHub, then run repo_token.py check.")
    return good


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("set", "check", "remove"):
        sys.exit(__doc__)
    cwd, name = Path.cwd(), slug(Path.cwd())
    if sys.argv[1] == "remove":
        saved = git(cwd, "config", "--local", "--get", KEY).stdout.strip()
        if saved:
            Path(saved).unlink(missing_ok=True)
        for key in (KEY, HELPER):
            git(cwd, "config", "--local", "--unset-all", key)
        print(f"removed the token of {name} from this machine; also revoke it on GitHub")
        return
    if sys.argv[1] == "set":
        print(f"saved in {save(cwd, name, getpass.getpass(f'Token for {name} (hidden): ').strip())}")
    try:
        sys.exit(0 if check(cwd, name) else 1)
    except NoToken as error:
        sys.exit(f"repo_token.py: {error}")


if __name__ == "__main__":
    main()
