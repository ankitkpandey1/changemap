"""`changemap --plan FILE --watch`: the plan in the browser, and the developer's answers back to the agent.

The same small server as `--watch`, on 127.0.0.1 only. It serves the plan drawn on HEAD and draws it again
when the plan file or HEAD changes. It takes one thing from its own page: the developer's answers, which it
writes to the answers file beside the plan (see answers.py). When the developer presses Send or Approve the
answers are printed for the agent and the command ends, so an agent that runs it gets the answer as the
command's output. The port is worked out from the plan's path, so a page left open finds the next run.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from pathlib import Path
from typing import Any

from changemap import answers, pipeline
from changemap.cache import Cache
from changemap.errors import ChangemapError
from changemap.git import Repo
from changemap.watch import HEARTBEAT, POLL, _Hub, _make_server

Data = dict[str, Any]
FIRST_PORT, PORTS = 49152, 16000  # the range the port for a plan is picked from
TAB_WAIT = 4.0  # seconds an open page is given to find this run before a new tab is opened


def port_for(plan_path: Path) -> int:
    """The same port for the same plan file on every run."""
    name = hashlib.sha1(str(plan_path.resolve()).encode(), usedforsecurity=False).hexdigest()
    return FIRST_PORT + int(name, 16) % PORTS


class PlanWatcher:
    """Serve a plan drawn on HEAD, draw it again when it changes, and take the developer's answers."""

    def __init__(
        self,
        repo: Repo,
        plan_path: Path,
        *,
        port: int = 0,
        interval: float = POLL,
        heartbeat: float = HEARTBEAT,
        use_cache: bool = True,
        stay: bool = False,
    ):
        self.repo, self.plan_path, self.stay = repo, plan_path, stay
        self.answers_path = answers.file_for(plan_path)
        self.interval, self.heartbeat, self.use_cache = interval, heartbeat, use_cache
        self.hub = _Hub()
        self.hub.version = int(time.time() * 1000)  # later than any earlier run's, so an open page takes the new plan
        self.token = secrets.token_urlsafe(24)
        self.said: list[str] = []  # each set of answers sent, as printed
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._failed: ChangemapError | None = None
        self._threads: list[threading.Thread] = []
        self._write = threading.Lock()
        try:
            self._server = _make_server(self, port or port_for(plan_path))
        except OSError:
            if port:
                raise
            self._server = _make_server(self, 0)  # the plan's own port is taken: any free one
        self.port: int = self._server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self) -> None:
        """Make the first drawing, then serve and watch in background threads."""
        for target in (self._poll, lambda: self._server.serve_forever(poll_interval=0.1)):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)
        self._ready.wait()
        if self._failed:
            self.stop()
            raise self._failed

    def stop(self) -> None:
        if self._stop.is_set() and not self._threads:
            return
        self._stop.set()
        with self.hub.cond:
            self.hub.stopping = True
            self.hub.cond.notify_all()
        threads, self._threads = self._threads, []
        if threads:
            self._server.shutdown()
        self._server.server_close()
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join(timeout=5)

    def wait(self) -> None:
        """Block until the answers are sent (unless staying), stop() is called, or Ctrl-C."""
        while not self._stop.wait(0.5):
            pass

    # what the page sends ---------------------------------------------------------------------

    def post(self, path: str, body: bytes, token: str) -> tuple[HTTPStatus, Data]:
        if path != "/answers":
            return HTTPStatus.NOT_FOUND, {}
        if not hmac.compare_digest(token.encode(), self.token.encode()):
            return HTTPStatus.FORBIDDEN, {}
        with self._write:
            with self.hub.cond:
                data = self.hub.data
            try:
                content = answers.take(json.loads(body), data, answers.read(self.answers_path))
            except ValueError:
                return HTTPStatus.BAD_REQUEST, {}
            try:
                answers.write(self.answers_path, content)
            except OSError:
                self._problem(f"Could not write {self.answers_path}. Check that the folder can be written.")
                return HTTPStatus.INTERNAL_SERVER_ERROR, {}
            with self.hub.cond:
                if data is self.hub.data:  # a page opened from now on starts from these answers
                    answers.attach(data, content)
                    self.hub.html = None
            if content["state"] != "draft":
                text = answers.say(content, self.plan_path)
                self.said.append(text)
                print(text, flush=True)
                if not self.stay:
                    threading.Timer(0.3, self._stop.set).start()  # after the page has its reply
        return HTTPStatus.OK, {"state": content["state"], "round": content["round"]}

    # polling ------------------------------------------------------------------------------

    def _stamp(self) -> tuple[object, ...]:
        try:
            info = os.stat(self.plan_path)
            plan: tuple[int, int] | None = (info.st_mtime_ns, info.st_size)
        except OSError:
            plan = None
        return plan, self.repo.commit("HEAD")

    def _poll(self) -> None:
        cache = Cache(enabled=self.use_cache)
        try:
            seen = self._stamp()
            self._rebuild(cache, first=True)
        except ChangemapError as problem:
            self._failed = problem
            return
        finally:
            self._ready.set()
        pending = False
        drawn = seen  # the plan file and the commit of the last drawing that worked or was tried
        while not self._stop.wait(self.interval):
            try:
                now = self._stamp()
            except ChangemapError as problem:
                self._problem(str(problem).split("\n")[0])
                continue
            moved = now != seen
            seen = now
            if pending and not moved:  # a whole tick with no save: the file is whole
                self._rebuild(cache, code_only=now[0] == drawn[0])
                drawn = now
            pending = moved
        cache.close()

    def _rebuild(self, cache: Cache, first: bool = False, code_only: bool = False) -> None:
        hub = self.hub
        try:
            data, warnings = pipeline.draw_plan(self.repo, self.plan_path, cache=cache)
        except ChangemapError as problem:
            if first:
                raise
            # the page keeps the last good plan; the lines go to the agent, who is likely still writing the file
            print(str(problem), file=sys.stderr, flush=True)
            self._problem(
                "The code has a new commit that the plan does not fit, so this is the plan as it was drawn before."
                if code_only
                else "The plan file has problems, so this is the plan as it was. The agent has been told.",
                quiet=True,
            )
            return
        except Exception as crash:  # keep serving the last good page whatever went wrong
            if first:
                raise ChangemapError(f"changemap could not draw the plan ({type(crash).__name__}).") from None
            self._problem(f"changemap could not draw the plan again ({type(crash).__name__}).")
            return
        for line in warnings:
            print(line, file=sys.stderr, flush=True)
        with self._write:
            answers.attach(data, answers.read(self.answers_path))
            with hub.cond:
                hub.version += 1
                # `live` is for a watch of the working tree; `plan` tells the page it can send answers here
                data["watch"] = {"version": hub.version, "live": False, "plan": True, "token": self.token}
                hub.data, hub.html, hub.problem = data, None, None
                hub.events += 1
                hub.cond.notify_all()
        if not first:
            print(f"Drew the plan again (round {data['plan']['round']['n']}).", file=sys.stderr, flush=True)

    def _problem(self, message: str, quiet: bool = False) -> None:
        hub = self.hub
        with hub.cond:
            if hub.problem and hub.problem[1] == message:
                return
            hub.events += 1
            hub.problem = (hub.events, message)
            hub.cond.notify_all()
        if not quiet:
            print(message, file=sys.stderr, flush=True)


def run(
    repo: Repo,
    plan_path: Path,
    *,
    port: int = 0,
    open_browser: bool = False,
    use_cache: bool = True,
    stay: bool = False,
) -> int:
    """`changemap --plan FILE --watch`: serve until the developer answers (or, with --stay, until Ctrl-C)."""
    try:
        watcher = PlanWatcher(repo, plan_path, port=port, use_cache=use_cache, stay=stay)
    except OSError:
        raise ChangemapError(f"Could not use port {port}. Pick another with --port.") from None
    watcher.start()
    rnd = watcher.hub.data["plan"]["round"]
    waiting = "Ctrl-C to stop" if stay else "this command ends when the developer sends an answer"
    print(f"The plan '{watcher.hub.data['title']}' is at {watcher.url}  (round {rnd['n']}; {waiting})", flush=True)
    if rnd["state"] != "draft":
        print(
            "The plan has not changed since the developer answered. The answers again: "
            f"changemap --plan {plan_path} --answers",
            file=sys.stderr,
            flush=True,
        )
    try:
        if open_browser:
            # a page left open from the last round finds this run by itself; a second tab would only be in the way
            known = answers.read(watcher.answers_path) is not None
            deadline = time.monotonic() + (TAB_WAIT if known else 0)
            while time.monotonic() < deadline and not watcher.hub.streams:
                time.sleep(0.1)
            if not watcher.hub.streams:
                webbrowser.open(watcher.url)
        watcher.wait()
    except KeyboardInterrupt:
        pass
    finally:
        watcher.stop()
    if not watcher.said:
        print("Stopped before the developer sent an answer.", file=sys.stderr)
    return 0
