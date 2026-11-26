"""Qt sync engine: debounced incremental upload, periodic pulls, merging.

All wordbook mutations emit ``book_updated``/``books_changed`` from the UI
thread.  The engine reacts after a short debounce, diffs the books against the
last synced snapshot and uploads only the changed entries.  Pulls happen on
startup, on demand and every few minutes; applying a remote change sets
``_applying`` so the resulting signals do not bounce back to the server.
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from .cloud import CLOUD_SERVER, client_for
from .sync import (
    PULL_LIMIT,
    SyncError,
    SyncStore,
    avatar_fingerprint,
    collect_changes,
    collect_profile_change,
    entry_fingerprint,
    entry_payload,
    normalize_server_url,
    now_iso,
)
from .wordbook import WordEntry

PULL_INTERVAL_MS = 180_000
DEBOUNCE_MS = 700


class _Task(QThread):
    ok = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, fn: Callable[[], object], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D102 - Qt entry point
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001 - surface every failure
            self.fail.emit(str(exc) or exc.__class__.__name__)
            return
        self.ok.emit(result)


class SyncEngine(QObject):
    status_changed = pyqtSignal(str)
    state_changed = pyqtSignal()

    def __init__(self, context: Any) -> None:
        super().__init__(context)
        self.context = context
        self.store = SyncStore(context.config.sync_path)
        self._tasks: list[_Task] = []
        self._busy = False
        self._pending = False
        self._applying = False
        self._closed = False
        self._retry_delay = 20
        self._message = ""
        if self.state.server_url != CLOUD_SERVER:
            self.state.server_url = CLOUD_SERVER

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(DEBOUNCE_MS)
        self._debounce.timeout.connect(self._push_pending)

        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.sync_now)

        self._periodic = QTimer(self)
        self._periodic.setInterval(PULL_INTERVAL_MS)
        self._periodic.timeout.connect(self.sync_now)

        self._profile_timer = QTimer(self)
        self._profile_timer.setInterval(PULL_INTERVAL_MS)
        self._profile_timer.timeout.connect(self.refresh_profile)

        context.book_updated.connect(self.schedule)
        context.books_changed.connect(self.schedule)
        context.account_changed.connect(self._on_account_changed)

        if self._ready():
            QTimer.singleShot(1800, self.sync_now)
            self._periodic.start()
        if self.state.token and self.state.server_url:
            QTimer.singleShot(1200, self.refresh_profile)
            self._profile_timer.start()

    # -- state -------------------------------------------------------------
    @property
    def state(self):
        return self.store.state

    @property
    def busy(self) -> bool:
        return self._busy

    def _ready(self) -> bool:
        state = self.state
        return bool(state.enabled and state.token and state.server_url)

    def status_text(self) -> str:
        state = self.state
        if not state.server_url:
            return "未配置服务器"
        if not state.token:
            return "未连接账号"
        if not state.enabled:
            return "已关闭"
        if self._busy:
            return "同步中…"
        if self._pending:
            return "有改动待上传"
        if state.last_sync:
            return f"已开启 · 上次同步 {state.last_sync}"
        return "已开启 · 尚未同步"

    def _emit(self, message: str = "") -> None:
        if message:
            self._message = message
        self.status_changed.emit(message or self.status_text())

    # -- configuration -----------------------------------------------------
    def set_credentials(self, server_url: str, username: str, token: str) -> None:
        server = normalize_server_url(server_url)
        self.store.reset_for(server, username.strip())
        state = self.state
        state.server_url = server
        state.username = username.strip()
        state.token = token
        self.store.save()
        self.state_changed.emit()
        self._emit()

    def disconnect(self) -> None:
        token = self.state.token
        server = self.state.server_url
        self.store.clear_credentials()
        self.store.save()
        self._debounce.stop()
        self._retry.stop()
        self._periodic.stop()
        self._profile_timer.stop()
        self._pending = False
        self.state_changed.emit()
        self._emit("已断开同步账号")
        if token and server:
            self._run(
                lambda: client_for(server, token).logout(),
                lambda _result: None,
                lambda _message: None,
            )

    def set_enabled(self, enabled: bool) -> None:
        state = self.state
        if enabled and not (state.token and state.server_url):
            raise SyncError("请先连接同步账号")
        state.enabled = enabled
        self.store.save()
        if enabled:
            self._periodic.start()
            self._retry_delay = 20
            self.sync_now()
        else:
            self._debounce.stop()
            self._retry.stop()
            self._periodic.stop()
            self._pending = False
            self._emit("同步已关闭")

    def schedule(self) -> None:
        if self._closed or self._applying or not self._ready():
            return
        self._pending = True
        self._debounce.start()
        self._emit("有改动，等待上传…")

    def _on_account_changed(self) -> None:
        if self._closed or self._applying:
            return
        if self._apply_cached_avatar():
            self._applying = True
            try:
                self.context.account_changed.emit()
            finally:
                self._applying = False
        self.schedule()

    def _apply_cached_avatar(self) -> bool:
        state = self.state
        account = self.context.account.account
        if account is None or not state.remote_avatar:
            return False
        local_ts = account.avatar_updated_at or account.updated_at
        adopt = bool(state.remote_avatar) and not account.avatar
        if not adopt and state.remote_avatar_updated_at <= local_ts:
            return False
        if account.avatar == state.remote_avatar:
            state.snapshot["profile"] = {
                "fingerprint": avatar_fingerprint(account.avatar),
                "updated_at": state.remote_avatar_updated_at,
            }
            return False
        self.context.account.apply_remote_avatar(state.remote_avatar, state.remote_avatar_updated_at)
        state.snapshot["profile"] = {
            "fingerprint": avatar_fingerprint(state.remote_avatar),
            "updated_at": state.remote_avatar_updated_at,
        }
        self.store.save()
        return True

    def sync_now(self) -> None:
        if self._closed:
            return
        if not self._ready():
            self._emit()
            return
        self._debounce.stop()
        if self._busy:
            self._pending = True
            return
        self._pull()

    def shutdown(self) -> None:
        self._closed = True
        self._debounce.stop()
        self._retry.stop()
        self._periodic.stop()
        self._profile_timer.stop()

    # -- workers -----------------------------------------------------------
    def _run(
        self,
        fn: Callable[[], object],
        on_ok: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        task = _Task(fn, self)
        self._tasks.append(task)

        def cleanup() -> None:
            if task in self._tasks:
                self._tasks.remove(task)

        task.ok.connect(on_ok)
        task.fail.connect(on_error)
        task.finished.connect(cleanup)
        task.start()

    def _fail(self, message: str) -> None:
        self._busy = False
        self._pending = True
        self._emit(f"同步失败：{message}")
        if self._ready():
            self._retry.start(self._retry_delay * 1000)
            self._retry_delay = min(self._retry_delay * 2, 300)

    def _succeed(self, message: str) -> None:
        self._busy = False
        self._pending = False
        self._retry_delay = 20
        self._retry.stop()
        self._emit(message)

    # -- pull --------------------------------------------------------------
    def _pull(self) -> None:
        state = self.state
        since = state.cursor
        server = state.server_url
        token = state.token
        self._busy = True
        self._emit("正在检查云端改动…")

        def job() -> dict[str, Any]:
            client = client_for(server, token)
            changes: list[dict[str, Any]] = []
            cursor = since
            pages = 0
            has_more = True
            while has_more and pages < 100:
                data = client.pull(cursor, PULL_LIMIT)
                batch = data.get("changes") or []
                changes.extend(batch)
                cursor = max(cursor, int(data.get("rev") or cursor))
                has_more = bool(data.get("has_more")) and bool(batch)
                pages += 1
            return {"changes": changes, "cursor": cursor}

        def ok(result: object) -> None:
            self._busy = False
            data = result if isinstance(result, dict) else {}
            try:
                self._apply_remote(data.get("changes") or [], int(data.get("cursor") or since))
            except Exception as exc:  # noqa: BLE001
                self._fail(f"应用云端改动失败：{exc}")
                return
            self._push_pending()

        self._run(job, ok, self._fail)

    def _apply_remote(self, changes: list[dict[str, Any]], cursor: int) -> None:
        state = self.state
        initial = state.cursor == 0
        if changes:
            books = {book.id: book for book in self.context.store.all_books()}
            touched: set[str] = set()
            structural = False
            account_changed = False
            server_ids = {str(change.get("id")) for change in changes if change.get("type") == "book"}
            snap_books = state.snapshot.setdefault("books", {})
            if not isinstance(snap_books, dict):
                snap_books = {}
                state.snapshot["books"] = snap_books

            self._applying = True
            try:
                for change in changes:
                    kind = change.get("type")
                    if kind == "book":
                        book_id = str(change.get("id") or "")
                        if not book_id:
                            continue
                        book = books.get(book_id) or self.context.store.get_by_id(book_id)
                        if change.get("deleted"):
                            if book is not None:
                                self.context.store.delete(book.name)
                                books.pop(book_id, None)
                                structural = True
                            snap_books.pop(book_id, None)
                            continue
                        name = str(change.get("name") or "").strip()
                        if book is None:
                            candidate = self.context.store.get(name) if initial and name else None
                            if candidate is not None and candidate.id not in server_ids:
                                try:
                                    self.context.store.set_book_id(candidate, book_id)
                                    book = candidate
                                except Exception:  # noqa: BLE001 - fall back to a new book
                                    book = None
                            if book is None:
                                book = self.context.store.create(
                                    self.context.store.unique_name(name or "云端词库"),
                                    book_id=book_id,
                                )
                                structural = True
                            books[book_id] = book
                            snap_books[book_id] = {"name": book.name, "entries": {}}
                        elif name and book.name != name:
                            try:
                                book = self.context.store.rename(book.name, name)
                            except Exception:  # noqa: BLE001 - keep local name
                                pass
                            books[book_id] = book
                            structural = True
                            if not self._pending:
                                snap_books.setdefault(book_id, {"name": book.name, "entries": {}})[
                                    "name"
                                ] = book.name
                        continue

                    if kind == "profile":
                        avatar = str(change.get("avatar") or "")
                        incoming_ts = str(change.get("updated_at") or "")
                        state.remote_avatar = avatar
                        state.remote_avatar_updated_at = incoming_ts
                        account = self.context.account.account
                        if account is None:
                            continue
                        local_ts = account.avatar_updated_at or account.updated_at
                        adopt = bool(avatar) and not account.avatar
                        if adopt or incoming_ts > local_ts:
                            if account.avatar != avatar:
                                self.context.account.apply_remote_avatar(avatar, incoming_ts)
                                account_changed = True
                            state.snapshot["profile"] = {
                                "fingerprint": avatar_fingerprint(avatar),
                                "updated_at": incoming_ts,
                            }
                        continue

                    if kind != "entry":
                        continue
                    book_id = str(change.get("book_id") or "")
                    book = books.get(book_id) or self.context.store.get_by_id(book_id)
                    if book is None:
                        continue
                    word = str(change.get("word") or "").strip()
                    if not word:
                        continue
                    incoming_ts = str(change.get("updated_at") or "")
                    local = book.get_entry(word)
                    if local is not None and local.updated_at > incoming_ts:
                        # A newer local edit wins even when it was made before
                        # sync was enabled; the diff below will upload it.
                        continue
                    record = snap_books.setdefault(book_id, {"name": book.name, "entries": {}})
                    entries_snap = record.setdefault("entries", {})
                    if change.get("deleted"):
                        if local is not None:
                            book.remove(local.word)
                            touched.add(book_id)
                        entries_snap.pop(word.lower(), None)
                        continue
                    payload = change.get("payload")
                    if not isinstance(payload, dict):
                        continue
                    entry = WordEntry.from_dict(payload)
                    if incoming_ts:
                        entry.updated_at = incoming_ts
                    book.add(entry, overwrite=True)
                    touched.add(book_id)
                    entries_snap[entry.key] = entry_fingerprint(entry_payload(entry))

                for book_id in touched:
                    books[book_id].save()
                # Keep _applying set while emitting so the UI refreshes without
                # scheduling another upload for rows we just received.
                if touched:
                    self.context.book_updated.emit()
                if structural:
                    self.context.ensure_current_book()
                    self.context.books_changed.emit()
                if account_changed:
                    self.context.account_changed.emit()
            finally:
                self._applying = False

        state.cursor = max(state.cursor, cursor)
        state.last_sync = now_iso()
        self.store.save()
        self.state_changed.emit()

    # -- push --------------------------------------------------------------
    def _push_pending(self) -> None:
        if self._closed or not self._ready():
            return
        if self._busy:
            self._pending = True
            return
        state = self.state
        books = self.context.store.all_books()
        book_rows, entry_rows, new_snapshot, count = collect_changes(books, state.snapshot)
        profile_row, profile_snapshot, profile_count = collect_profile_change(
            self.context.account.account, state.snapshot
        )
        count += profile_count
        if profile_snapshot is not None:
            new_snapshot["profile"] = profile_snapshot
        if count == 0:
            self._pending = False
            state.last_sync = now_iso()
            self.store.save()
            self._emit("已同步，没有需要上传的改动")
            return

        server = state.server_url
        token = state.token
        device = state.device_id
        self._busy = True
        self._emit(f"正在上传 {count} 项改动…")

        def job() -> dict[str, Any]:
            return client_for(server, token).push(book_rows, entry_rows, device, profile_row)

        def ok(result: object) -> None:
            data = result if isinstance(result, dict) else {}
            state.snapshot = new_snapshot
            state.last_sync = now_iso()
            self.store.save()
            self.state_changed.emit()
            accepted = data.get("accepted") if isinstance(data.get("accepted"), dict) else {}
            uploaded = (
                int(accepted.get("books") or 0)
                + int(accepted.get("entries") or 0)
                + int(accepted.get("profile") or 0)
            )
            self._succeed(f"已上传 {uploaded or count} 项改动")
            # A change may have arrived while the request was in flight.  The
            # snapshot only covers the rows we sent, so diff again.
            remaining = collect_changes(self.context.store.all_books(), new_snapshot)[3]
            if remaining:
                self._pending = True
                self._debounce.start(120)

        self._run(job, ok, self._fail)

    def refresh_profile(self) -> None:
        """Fetch the cloud avatar even when wordbook sync is switched off."""
        if self._closed or not self.state.token or not self.state.server_url:
            return
        server = self.state.server_url
        token = self.state.token

        def job() -> dict[str, Any]:
            return client_for(server, token).me()

        def ok(result: object) -> None:
            data = result if isinstance(result, dict) else {}
            avatar = str(data.get("avatar") or "")
            updated_at = str(data.get("avatar_updated_at") or "")
            self.state.remote_avatar = avatar
            self.state.remote_avatar_updated_at = updated_at
            changed = self._apply_cached_avatar()
            admin_changed = False
            if "is_admin" in data:
                admin_changed = self.context.account.set_admin(bool(data.get("is_admin")))
            self.store.save()
            self.upload_profile()
            if changed or admin_changed:
                self._applying = True
                try:
                    self.context.account_changed.emit()
                finally:
                    self._applying = False
                self._emit("账号资料已从云端更新")

        self._run(job, ok, self._profile_failed)

    def _profile_failed(self, message: str) -> None:
        if any(token in message for token in ("401", "登录已失效", "unauthorized")):
            self.store.clear_credentials()
            self.store.save()
            self._profile_timer.stop()
            self._periodic.stop()
            self.context.account.logout()
            self.context.account_changed.emit()
            self._emit("登录已失效，请重新登录")

    def upload_profile(self) -> None:
        """Upload the local avatar immediately, independent of wordbook sync."""
        if self._closed or not self.state.token or not self.state.server_url:
            return
        state = self.state
        account = self.context.account.account
        row, profile_snapshot, count = collect_profile_change(account, state.snapshot)
        if not row:
            return
        server = state.server_url
        token = state.token
        device = state.device_id

        def job() -> dict[str, Any]:
            return client_for(server, token).push([], [], device, row)

        def ok(_result: object) -> None:
            if profile_snapshot is not None:
                state.snapshot["profile"] = profile_snapshot
            state.remote_avatar = str((account.avatar if account else "") or "")
            state.remote_avatar_updated_at = str(row.get("updated_at") or "")
            self.store.save()
            self.state_changed.emit()
            self._emit("头像已同步")

        self._run(job, ok, lambda message: self._emit(f"头像同步失败：{message}"))

    def flush(self, timeout: float = 3.0) -> bool:
        """Best-effort synchronous upload used when the window closes."""
        if self._busy or not self._ready():
            return False
        books = self.context.store.all_books()
        book_rows, entry_rows, snapshot, count = collect_changes(books, self.state.snapshot)
        profile_row, profile_snapshot, profile_count = collect_profile_change(
            self.context.account.account, self.state.snapshot
        )
        count += profile_count
        if profile_snapshot is not None:
            snapshot["profile"] = profile_snapshot
        if not count:
            return True
        try:
            client_for(self.state.server_url, self.state.token).push(
                book_rows, entry_rows, self.state.device_id, profile_row
            )
        except Exception:  # noqa: BLE001 - best effort on exit
            return False
        self.state.snapshot = snapshot
        self.state.last_sync = now_iso()
        self.store.save()
        return True

