"""Auto-sync of an app's data folder with its git remote (DESIGN 7f): the same steps as the data
home's own `sync.sh` (keep big files out, add, commit, pull --rebase, push), in this one place.
`coderstanding sync [<app>]` runs it by hand; the server's `DataSync` runs it a few seconds after
the last viewer write when the user turned `auto_sync` on in the user settings.

Opt-in and local-first: nothing runs unless a save happened; the data folder must sit in a git
repo with a remote that is NOT the app's own code repo; any failure is returned, never raised.
A token is never written to git config or a remote URL: an optional `auto_sync_token_file`
setting is sent as one-off `http.extraHeader` env config for the pull and the push only.
"""

import json
import os
import platform
import subprocess
import threading
from collections import namedtuple
from dataclasses import dataclass, field
from pathlib import Path

from . import userconfig
from .offline import GIT_OFFLINE
from .procs import run_quiet

AUTO_SYNC_SETTING = "auto_sync"
AUTH_FILE_SETTING = "auto_sync_token_file"
LIMIT_MB_ENV = "CODERSTANDING_SYNC_LIMIT_MB"  # the same variable `sync.sh` reads
DEFAULT_LIMIT_MB = 50
DELAY_SECONDS = 5  # one commit + push this long after the last viewer write
NETWORK_TIMEOUT = 120
CONFLICT_MARKER = "coderstanding-sync-conflict"  # in the repo's .git folder: per clone, never synced
# What a changed file is called in the commit message (first matching path part).
KIND_WORDS = {"specs": "specs", "rules": "rules", "glossary": "glossary", "branches": "branches",
              "memos": "memos", "tours": "tours", "notes.jsonl": "notes", "fields.md": "fields",
              "settings.json": "settings", "graph.json": "scan"}


Done = namedtuple("Done", "returncode stdout stderr")  # a git call that could not run


@dataclass
class SyncResult:
    state: str  # "synced" | "skipped" (nothing to do, silent) | "note" (retry on next save) | "conflict"
    text: str = ""
    files: list = field(default_factory=list)

    @property
    def shown(self):
        """What the viewer shows (None: nothing to show)."""
        return {"level": "warning" if self.state == "conflict" else "note", "text": self.text} \
            if self.state in ("note", "conflict") else None


def conflict_text(files):
    return f"Sync stopped: conflict with the remote in {', '.join(files) or 'some files'}. Use git to sort it out."


def conflict_steps(folder, files):
    """What `coderstanding sync` prints for a stopped sync: the files and the plain git steps."""
    return "\n".join([
        conflict_text(files), f"Data folder: {folder}", "Steps:",
        "  1. git pull --rebase   (git stops at each conflicting file)",
        "  2. Fix each file, then `git add <file>` and `git rebase --continue`",
        "  3. Or undo the attempt with `git rebase --abort`",
        "  4. Run `coderstanding sync` again; the warning goes away once it works"])


class GitRepo:
    """The git calls one sync needs, on one repo. Network calls (`pull`, `push`) carry the optional
    token header; local ones never do."""

    def __init__(self, top, token_file=None):
        self.top, self.token_file = Path(top), token_file

    @classmethod
    def around(cls, folder, token_file=None):
        """The repo holding `folder`, or None (not in a repo, or it has no remote)."""
        probe = cls(folder, token_file)
        top = probe.git("rev-parse", "--show-toplevel", cwd=folder).stdout.strip()
        repo = cls(top, token_file) if top else None
        return repo if repo and repo.remote() else None

    def environment(self, network):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        token = self.token() if network else None
        if token:  # one-off config for this process only: never in a config file or a URL
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                       GIT_CONFIG_VALUE_0=f"Authorization: token {token}")
        return env

    def token(self):
        try:
            return Path(self.token_file).expanduser().read_text(encoding="utf-8").strip() or None
        except (OSError, TypeError):
            return None

    def git(self, *args, network=False, cwd=None):
        """Run git (local calls with GIT_OFFLINE: no transport; only `network=True` may reach the remote); returns the CompletedProcess (a failed start counts as returncode 127)."""
        try:
            return run_quiet(["git", *(() if network else GIT_OFFLINE), "-C", str(cwd or self.top), *args], capture_output=True, text=True,
                             env=self.environment(network), timeout=NETWORK_TIMEOUT if network else 30)
        except (OSError, ValueError, subprocess.SubprocessError) as error:  # no git, no folder, a timeout
            return Done(127, "", f"git: {error}")

    def remote(self):
        names = self.git("remote").stdout.split()
        return "origin" if "origin" in names else (names[0] if names else None)

    def branch(self):
        return self.git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip() or None

    def marker(self):
        return Path(self.git("rev-parse", "--absolute-git-dir").stdout.strip()) / CONFLICT_MARKER

    def conflict_files(self):
        """The files a stopped sync left in conflict (empty: no open conflict)."""
        try:
            return json.loads(self.marker().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def keep_big_files_out(self, limit_mb):
        """Files over the limit go into .gitignore (they stay local), as `sync.sh` does."""
        ignore = self.top / ".gitignore"
        listed = set(ignore.read_text(encoding="utf-8").splitlines()) if ignore.exists() else set()
        added = []
        for folder, names, files in os.walk(self.top):
            names[:] = [name for name in names if name != ".git"]
            for name in files:
                path = Path(folder) / name
                rule = "/" + path.relative_to(self.top).as_posix()
                try:
                    big = path.stat().st_size > limit_mb * 1024 * 1024
                except OSError:
                    continue
                if big and rule not in listed:
                    added.append(rule)
        if added:
            with ignore.open("a", encoding="utf-8") as handle:
                handle.writelines(f"{rule}\n" for rule in added)
        return added

    def changed_words(self):
        """What changed, in words (`specs, notes`), from the changed paths."""
        words, changed = set(), False
        for line in self.git("status", "--porcelain", "-uall").stdout.splitlines():
            changed = True
            parts = line[3:].replace('"', "").split("/")
            words.update(KIND_WORDS[part] for part in parts if part in KIND_WORDS)
        words = words or ({"data"} if changed else set())
        return sorted(words)


def write_marker(repo, files):
    try:
        repo.marker().write_text(json.dumps(files), encoding="utf-8")
    except OSError:
        pass


def sync_repo(repo, message, retry_conflict=False):
    """The steps of `sync.sh`: big files out, add, commit, pull --rebase, push. An open conflict
    (earlier stopped sync) only commits unless `retry_conflict`. Never raises; never leaves a
    rebase half done (a conflicting one is aborted: the local commit stays)."""
    try:
        limit = float(os.environ.get(LIMIT_MB_ENV) or DEFAULT_LIMIT_MB)
        repo.keep_big_files_out(limit)
        words = repo.changed_words()
        repo.git("add", "-A")
        if repo.git("diff", "--cached", "--quiet").returncode:
            done = repo.git("commit", "-q", "-m", message(words) if callable(message) else message)
            if done.returncode:
                return SyncResult("note", f"Not synced: {firstline(done.stderr)}")
        open_conflict = repo.conflict_files()
        if open_conflict and not retry_conflict:
            return SyncResult("conflict", conflict_text(open_conflict), open_conflict)
        return pull_and_push(repo)
    except Exception as error:  # a save must never break on the sync
        return SyncResult("note", f"Not synced: {type(error).__name__}: {error}")


def pull_and_push(repo):
    remote, branch = repo.remote(), repo.branch()
    if not branch:
        return SyncResult("skipped")
    pulled = repo.git("pull", "-q", "--rebase", "--no-autostash", remote, branch, network=True)
    if pulled.returncode and "couldn't find remote ref" not in pulled.stderr:  # (a new remote: nothing to pull yet)
        files = repo.git("diff", "--name-only", "--diff-filter=U").stdout.split()
        if files or repo.git("rev-parse", "-q", "--verify", "REBASE_HEAD").returncode == 0:
            repo.git("rebase", "--abort")
            write_marker(repo, files)
            return SyncResult("conflict", conflict_text(files), files)
        return SyncResult("note", f"Not synced: {firstline(pulled.stderr)}")
    pushed = repo.git("push", "-q", remote, branch, network=True)
    if pushed.returncode:
        return SyncResult("note", f"Not synced: {firstline(pushed.stderr)}")
    try:
        repo.marker().unlink()
    except OSError:
        pass
    return SyncResult("synced", repo.git("log", "-1", "--format=%h %s").stdout.strip())


def firstline(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return (lines[0] if lines else "git failed")[:160]


def repo_for(app):
    """The data repo to sync for an app, or None: its data folder must be in a git repo with a
    remote, and that repo must not be the app's own code repo (its commits are not ours to make)."""
    token_file = userconfig.setting(AUTH_FILE_SETTING)
    repo = GitRepo.around(app.data, token_file)
    code = GitRepo.around(app.root) if repo else None
    if repo is None or (code is not None and code.top.resolve() == repo.top.resolve()):
        return None
    return repo


def commit_message(app_name, who):
    return lambda words: f"{app_name}: {', '.join(words) or 'data'} edited ({who})"


def sync_now(app=None, data_home=None):
    """`coderstanding sync [<app>]`: sync by hand, a stopped sync tried again. App: the repo holding
    its data; none: the repo holding the data home. Returns (result, repo folder or None)."""
    folder = app.data if app else (data_home or userconfig.data_home())
    repo = GitRepo.around(folder, userconfig.setting(AUTH_FILE_SETTING))
    if repo is None:
        return SyncResult("skipped", f"{folder} is not in a git repo with a remote"), None
    return sync_repo(repo, f"sync from {platform.node()}",
                     retry_conflict=True), repo.top


class DataSync:
    """The server's one hook: `touch(app, who)` after a viewer write. A short delay after the
    last write (a timer that exists only after a save), then one commit + push per app. Results
    stay until the next sync of that app: the page shows them (`statuses`)."""

    def __init__(self, delay=None):
        self.delay = DELAY_SECONDS if delay is None else delay
        self.lock = threading.Lock()
        self.timers, self.running, self.results = {}, 0, {}

    def enabled(self):
        return bool(userconfig.setting(AUTO_SYNC_SETTING, False))

    def touch(self, app, who):
        if not self.enabled():
            return
        with self.lock:
            if app.name in self.timers:
                self.timers[app.name].cancel()
            timer = threading.Timer(self.delay, self.run, (app, who))
            timer.daemon = True
            self.timers[app.name] = timer
            timer.start()

    def run(self, app, who):
        with self.lock:
            self.timers.pop(app.name, None)
            self.running += 1
        try:
            repo = repo_for(app)
            result = sync_repo(repo, commit_message(app.name, who)) if repo else SyncResult("skipped")
            with self.lock:
                self.results[app.name] = result
        finally:
            with self.lock:
                self.running -= 1

    def pending(self):
        """True while a timer waits or a sync runs (the idle exit waits for it)."""
        with self.lock:
            return bool(self.timers) or self.running > 0

    def statuses(self):
        """{app: {"level", "text"}} for the apps whose last sync needs the user's eye."""
        with self.lock:
            shown = {name: result.shown for name, result in self.results.items()}
        return {name: status for name, status in shown.items() if status}
