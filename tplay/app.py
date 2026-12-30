"""Spotify-style terminal player. Search, queue, volume, and streamed playback."""

from __future__ import annotations

import asyncio
import json
import os
import random
from functools import partial
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.timer import Timer
from textual.widgets import Input, ListView, Static

from tplay import glyphs
from tplay.models import Stream, Track, format_duration, short_error
from tplay.player import DeadPlayer, MpvPlayer, PlaybackSnapshot
from tplay.source import YouTubeSource, classify_query
from tplay.streams import StreamCache, stream_key
from tplay.widgets import (
    HelpScreen,
    NowView,
    PlayerBar,
    QueueView,
    SearchView,
    SeekBar,
    Sidebar,
    RECOMMENDED,
    TrackItem,
    VolumeBar,
)


VOLUME_STEP = 5
SKIP_LIMIT = 5


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    root = Path(xdg) if xdg else Path.home() / ".config"
    return root / "tplay" / "state.json"


def load_volume(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = int(data["volume"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return 80
    return max(0, min(100, value))


def save_volume(path: Path, volume: int) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"volume": int(volume)}) + "\n", encoding="utf-8")
    except OSError:
        return


class TPlayApp(App[None]):
    """Full-screen terminal player. Audio is streamed and never saved."""

    TITLE = "tplay"
    ENABLE_COMMAND_PALETTE = False
    NOTIFICATION_TIMEOUT = 3

    HORIZONTAL_BREAKPOINTS = [(0, "tiny"), (48, "compact"), (76, "desktop"), (105, "wide")]
    VERTICAL_BREAKPOINTS = [(0, "short"), (27, "regular"), (40, "tall")]

    CSS = """
    $canvas: #0e1521;
    $panel: #141f2f;
    $mint: #55e6ad;
    $muted: #98abc3;
    $ink: #edf5ff;
    Screen {
        layout: vertical;
        background: $canvas;
        color: $ink;
    }
    #body, #main { height: 1fr; width: 1fr; }
    #sidebar {
        width: 28;
        height: 100%;
        background: #0a101a;
        padding-top: 1;
    }
    #logo {
        height: 2;
        padding: 0 2;
        text-style: bold;
    }
    #tagline {
        height: 2;
        margin-top: 1;
        padding: 0 2;
        color: $muted;
        text-style: bold;
    }
    .nav {
        height: 3;
        width: 100%;
        padding: 0 1;
        color: $muted;
        content-align: left middle;
        border-left: tall transparent;
    }
    .nav.active {
        color: $mint;
        text-style: bold;
        border-left: tall $mint;
        background: #123331;
    }
    .nav:hover { color: $ink; background: #1d3041; }
    #sidebar-keys {
        height: 1fr;
        padding: 0 1 1 2;
        content-align: left bottom;
        color: #899eb6;
        overflow-y: auto;
    }
    .view {
        display: none;
        height: 1fr;
        padding: 1 2 0 2;
    }
    .view.visible { display: block; }
    #search-header { height: 1; }
    .page-title {
        height: 1;
        width: 1fr;
        text-style: bold;
    }
    #quick-play {
        width: auto;
        height: 1;
        color: $mint;
        text-style: bold;
    }
    #quick-play:hover { color: $ink; text-style: underline; }
    #search-input {
        margin: 1 0;
        height: 3;
        border: round #384962;
        background: $panel;
        color: $ink;
        padding: 0 1;
    }
    #search-input:focus { border: round $mint; background: #142633; }
    #search-input .input--placeholder { color: $muted; }
    #search-input .input--cursor { background: $mint; color: $canvas; }
    #status {
        height: auto;
        max-height: 8;
        color: $muted;
        text-wrap: wrap;
        text-overflow: fold;
    }
    #status.error { color: #ff948e; }
    #queue-hint, #recommend-label {
        height: 1;
        margin-bottom: 1;
        color: $mint;
        text-style: bold;
    }
    #queue-hint { margin-top: 1; }
    #results, #queue-list, #recommendations, #empty-queue {
        display: none;
        height: 1fr;
    }
    #results.show, #queue-list.show, #recommendations.show, #empty-queue.show {
        display: block;
    }
    #empty-queue { color: $muted; content-align: center middle; text-align: center; }
    ListView, #sidebar-keys, #now-body {
        scrollbar-color: #57718e;
        scrollbar-color-hover: $mint;
        scrollbar-color-active: $ink;
        scrollbar-background: transparent;
        scrollbar-background-hover: transparent;
        scrollbar-background-active: transparent;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
    }
    ListView { background: $canvas; border: none; padding: 0; }
    ListView:focus { background-tint: transparent !important; }
    ListView > TrackItem {
        layout: horizontal;
        height: 2;
        padding: 0 1 0 0;
        background: $canvas;
        overflow: hidden hidden;
        border-left: tall transparent;
    }
    #now-title, #now-artist, #track-title, #track-artist {
        height: 1;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    #now-title, #track-title { color: $ink; text-style: bold; }
    #now-artist, #track-artist { color: $muted; }
    ListView > TrackItem.-hovered { background: #182435; }
    ListView > TrackItem.-highlight, ListView:focus > TrackItem.-highlight {
        background: #203449 !important;
        border-left: tall #70bfff;
        color: $ink !important;
        text-style: none !important;
    }
    ListView > TrackItem.playing { border-left: tall $mint; }
    #now-body {
        height: 1fr;
        overflow-x: hidden;
        overflow-y: auto;
        align: center middle;
    }
    #now-title, #now-artist, #now-note, #up-next-label, #up-next {
        width: 100%;
        height: 1;
        text-align: center;
    }
    #now-note { margin-top: 1; color: $mint; }
    #up-next-label { margin: 2 0 1 0; text-style: bold; }
    #up-next { height: auto; max-height: 3; color: $muted; text-wrap: nowrap; text-overflow: ellipsis; }
    #player {
        height: 5;
        width: 100%;
        background: $panel;
        border-top: solid #2a394e;
        padding: 0 1;
        overflow: hidden hidden;
    }
    #player-top { height: 3; align: center middle; }
    #player-bottom { height: 1; }
    #player-meta { width: 1fr; height: 2; padding: 0 1; }
    #transport { width: 27; height: 3; align: center middle; }
    .wide #transport { width: 31; }
    .wide #btn-prev, .wide #btn-next { width: 7; }
    .compact #transport, .tiny #transport { width: 25; }
    .compact #btn-shuffle, .compact #btn-loop,
    .tiny #btn-shuffle, .tiny #btn-loop { width: 4; }
    .transport-btn, .vol-btn {
        width: 5;
        height: 3;
        content-align: center middle;
        color: $ink;
        background: transparent;
    }
    .transport-btn:hover, .vol-btn:hover { color: $mint; }
    .transport-btn { text-style: bold; }
    #btn-play { width: 7; }
    #btn-play:hover { color: #99ffcd; }
    .transport-btn.dim { color: #627792; }
    #btn-shuffle, #btn-loop { height: 1; margin-top: 1; color: #c0cfe1; }
    #btn-shuffle.on, #btn-loop.on {
        background: #1db954;
        color: #061a10;
        text-style: bold;
    }
    #btn-shuffle.on:hover, #btn-loop.on:hover { background: $mint; }
    #player-right { width: 1fr; min-width: 20; height: 3; align: right middle; }
    #volume-box { width: 20; height: 3; align: right middle; }
    .vol-btn { width: 3; color: $muted; }
    #volume-bar, #volume-readout { margin-top: 1; }
    #volume-bar { width: 10; height: 1; }
    #volume-readout { width: 4; height: 1; content-align: right middle; color: $muted; }
    #time-pos, #time-dur { width: 8; height: 1; content-align: center middle; color: $muted; }
    #seek-bar { width: 1fr; height: 1; }
    HelpScreen { align: center middle; }
    #help-card {
        width: 68;
        max-width: 100%;
        height: auto;
        max-height: 100%;
        overflow-y: auto;
        background: $panel;
        color: $ink;
        border: round $mint;
        padding: 1 2;
    }
    .tall TrackItem { margin-bottom: 1; }
    .wide .view { padding: 1 4 0 4; }
    .short #tagline { display: none; }
    .short .nav { height: 2; }
    .short #search-input { margin: 0 0 1 0; }
    .short #recommend-label { margin-bottom: 0; }
    .compact #body, .tiny #body { layout: vertical; }
    .compact #sidebar, .tiny #sidebar {
        layout: horizontal;
        width: 100%;
        height: 2;
        padding: 0;
    }
    .compact #tagline, .tiny #tagline, .compact #sidebar-keys, .tiny #sidebar-keys,
    .tiny #logo { display: none; }
    .compact #logo { width: 12; height: 2; padding: 0 1; }
    .compact .nav, .tiny .nav {
        height: 2;
        width: 1fr;
        padding: 0;
        border: none;
        content-align: center middle;
    }
    .compact #nav-now, .tiny #nav-now { width: 15; }
    .compact .view, .tiny .view { padding: 1 1 0 1; }
    .compact #player, .tiny #player { height: 7; }
    .compact #player-top, .tiny #player-top {
        layout: grid;
        grid-size: 2 2;
        grid-columns: 25 1fr;
        grid-rows: 2 3;
        height: 5;
    }
    .tiny #player-right { display: none; }
    .compact #player-meta, .tiny #player-meta { column-span: 2; }
    .tiny #transport { column-span: 2; width: 100%; }
    """

    BINDINGS = [
        Binding("ctrl+c", "quit", "Quit", show=False, priority=True),
        Binding("question_mark", "help", "Help", show=False),
        Binding("slash", "focus_search", "Search", show=False),
        Binding("ctrl+enter", "quick_play", show=False),
        Binding("down", "browse_tracks", show=False),
        Binding("space", "toggle_pause", "Play/Pause", show=False),
        Binding("n", "next_track", "Next", show=False),
        Binding("p", "previous_track", "Previous", show=False),
        Binding("s", "toggle_shuffle", "Shuffle", show=False),
        Binding("r", "toggle_loop", "Repeat", show=False),
        Binding("plus,equals,right_square_bracket", "volume_up", "Volume up", show=False),
        Binding("minus,left_square_bracket", "volume_down", "Volume down", show=False),
        Binding("m", "toggle_mute", "Mute", show=False),
        Binding("a", "add_to_queue", "Queue", show=False),
        Binding("left", "seek_back", "Seek back", show=False),
        Binding("right", "seek_forward", "Seek forward", show=False),
        Binding("shift+left", "seek_back_long", show=False),
        Binding("shift+right", "seek_forward_long", show=False),
        Binding("1", "show_search", show=False),
        Binding("2", "show_queue", show=False),
        Binding("3", "show_now", show=False),
        Binding("j", "cursor_down", show=False),
        Binding("k", "cursor_up", show=False),
    ]

    def __init__(
        self,
        source: YouTubeSource | None = None,
        player: object | None = None,
        config_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.source = source or YouTubeSource()
        self._streams = self.source.streams if isinstance(self.source, YouTubeSource) else StreamCache()
        # None marks a speculative lookup. Play can claim it without waiting
        # for a second worker or blocking the UI thread.
        self._resolving: dict[str, int | None] = {}
        self._pending_prefetch: list[Track] = []
        self._highlight_timer: Timer | None = None
        self._using_cached_stream = False
        self.player = player
        self.config_path = config_path or default_config_path()
        self.volume = load_volume(self.config_path)
        self.muted = False
        self._volume_before_mute = self.volume or 40
        self.results: list[Track] = []
        self.queue: list[Track] = []
        self.queue_index: int | None = None
        self.shuffle = False
        self.loop = "off"
        self._loop_label = glyphs.glyph("↻", "RP")
        self._order: list[int] = []
        self.current: Track | None = None
        self.loading = False
        self._search_generation = 0
        self._quick_generation: int | None = None
        self._results_query = ""
        self._preview_query = ""
        self._submitted_query = ""
        self._last_quick: tuple[str, Track] | None = None
        self._search_timer: Timer | None = None
        self._live_search = os.environ.get("TPLAY_LIVE_SEARCH", "1") != "0"
        self._play_generation = 0
        self._play_label = ""
        self._entry_id: object | None = None
        self._skip_burst = 0
        self._ui_lock = asyncio.Lock()

    def compose(self) -> ComposeResult:
        with Horizontal(id="body"):
            yield Sidebar()
            with Vertical(id="main"):
                yield SearchView()
                yield QueueView()
                yield NowView()
        yield PlayerBar()

    def on_mount(self) -> None:
        self.theme = "textual-dark"
        if self._live_search:
            self.query_one("#search-header .page-title", Static).update("Live search")
        self._set_status("")
        self._boot_player()
        self._paint_identity()
        self._paint_volume()
        self._update_empty_states()
        self.call_later(self._mount_recommendations)
        self.set_interval(0.25, self._tick)
        self.query_one("#search-input", Input).focus()

    def on_unmount(self) -> None:
        self._shutdown_player()

    def action_help_quit(self) -> None:
        self.action_quit()

    def action_quit(self) -> None:
        self._shutdown_player()
        self.exit()

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_focus_search(self) -> None:
        self._show_view("search")
        self.query_one("#search-input", Input).focus()

    def action_browse_tracks(self) -> None:
        if isinstance(self.focused, Input):
            view = self.query_one("#results" if self.results else "#recommendations", ListView)
            if view.index is None and view.children:
                view.index = 0
            view.focus()

    def action_quick_play(self) -> None:
        if isinstance(self.screen, HelpScreen) or not self.query_one("#view-search").has_class("visible"):
            return
        field = self.query_one("#search-input", Input)
        if field.value.strip():
            self._start_search(field.value, quick=True)
        else:
            field.focus()

    def action_show_search(self) -> None:
        self._show_view("search")

    def action_show_queue(self) -> None:
        self._show_view("queue")

    def action_show_now(self) -> None:
        self._show_view("now")

    def action_toggle_pause(self) -> None:
        if self.player is None or self.loading:
            return
        if self.current is None:
            self.action_quick_play()
        elif self.player.snapshot().idle:
            self._replay_current()
        else:
            self.player.toggle_pause()

    def action_volume_up(self) -> None:
        if self.muted:
            self.muted = False
        self._set_volume(self.volume + VOLUME_STEP)

    def action_volume_down(self) -> None:
        self._set_volume(self.volume - VOLUME_STEP)
        if self.volume == 0:
            self.muted = True
            self._paint_volume()

    def action_toggle_mute(self) -> None:
        if self.muted or self.volume == 0:
            self.muted = False
            if self.volume == 0:
                self.volume = self._volume_before_mute or 40
            self._apply_volume()
        else:
            self._volume_before_mute = self.volume
            self.muted = True
            if self.player is not None:
                self.player.set_volume(0)
        self._paint_volume()

    def action_seek_back(self) -> None:
        self._seek(-10)

    def action_seek_forward(self) -> None:
        self._seek(10)

    def action_seek_back_long(self) -> None:
        self._seek(-30)

    def action_seek_forward_long(self) -> None:
        self._seek(30)

    def action_toggle_shuffle(self) -> None:
        self.shuffle = not self.shuffle
        if self.shuffle:
            self._build_order(self.queue_index)
        else:
            self._order = []
        try:
            self._paint_shuffle()
            self._prepare_next()
            if self.current is not None:
                self._paint_up_next()
            if self.player is not None:
                self._paint_skip_buttons(self.player.snapshot())
        except NoMatches:
            return

    def action_toggle_loop(self) -> None:
        """Cycle off, then the whole queue, then the current song."""

        order = ("off", "all", "one")
        self.loop = order[(order.index(self.loop) + 1) % len(order)]
        try:
            self._paint_loop()
            self._prepare_next()
            if self.player is not None:
                self._paint_skip_buttons(self.player.snapshot())
        except NoMatches:
            return

    def action_next_track(self) -> None:
        self._skip_burst = 0
        self._advance(1, auto=False)

    def action_previous_track(self) -> None:
        if self.player is None:
            return
        snapshot = self.player.snapshot()
        if snapshot.position and snapshot.position > 3 and self.current is not None:
            self.player.seek_ratio(0)
            return
        self._advance(-1, auto=False)

    def action_add_to_queue(self) -> None:
        track = self._highlighted_track()
        if track is None:
            return
        if classify_query(track.query) != "search":
            self._start_search(track.query)
            return
        self.queue.append(track)
        added = len(self.queue) - 1
        self.notify(f"Added to queue: {track.title[:80]}")
        if self.current is None:
            self.queue_index = added
            if self.shuffle:
                self._build_order(added)
            self._begin_playback(track)
        elif self.shuffle:
            self._insert_upcoming(added, 1)
        self._schedule_queue_refresh()

    def action_cursor_down(self) -> None:
        focused = self.focused
        if isinstance(focused, ListView):
            focused.action_cursor_down()

    def action_cursor_up(self) -> None:
        focused = self.focused
        if isinstance(focused, ListView):
            focused.action_cursor_up()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "search-input" or not self._live_search:
            return
        query = " ".join(event.value.split())
        if self._search_timer:
            self._search_timer.stop()
        # A queued Changed event can arrive after Enter was handled.
        if query and query == self._submitted_query:
            return
        if self._preview_query or self._submitted_query:
            self._submitted_query = ""
            self._search_generation += 1
            self._preview_query = ""
            self._set_status("")
        # Only preview ordinary song searches. A pasted link must wait for Enter.
        if (
            not 3 <= len(query) <= 100
            or any(c in query for c in ":/.@?=")
            or classify_query(query) != "search"
            or isinstance(self.player, DeadPlayer)
        ):
            return
        self._search_timer = event.input.set_timer(0.35, partial(self._preview, query))

    def _preview(self, query: str) -> None:
        if not self.screen_stack or not isinstance(self.focused, Input):
            return
        if query == " ".join(self.focused.value.split()) and query not in {
            self._results_query, self._submitted_query
        }:
            self._start_search(query, preview=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "search-input":
            return
        event.stop()
        self._start_search(event.value)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, TrackItem) and event.list_view.has_focus:
            self._schedule_highlight(event.item, hover=False)

    def on_track_item_hovered(self, event: TrackItem.Hovered) -> None:
        self._schedule_highlight(event.item, hover=True)

    def _schedule_highlight(self, item: TrackItem, *, hover: bool) -> None:
        if self._highlight_timer:
            self._highlight_timer.stop()
        self._highlight_timer = item.set_timer(
            0.12, partial(self._prepare_highlight, item, hover)
        )

    def _prepare_highlight(self, item: TrackItem, hover: bool) -> None:
        if not self.screen_stack or not item.is_mounted or not item.region:
            return
        track = item.track
        selected = item.is_mouse_over if hover else self._highlighted_track() == track
        if selected and not self._same_track(track) and classify_query(track.query) == "search":
            self._prefetch(track)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if not isinstance(event.item, TrackItem):
            return
        if event.list_view.id == "results":
            self.play_at(self.results, event.index)
        elif event.list_view.id == "recommendations":
            self._open_recommendation(event.item.track)
        elif event.list_view.id == "queue-list":
            self.play_at(list(self.queue), event.index)

    def _open_recommendation(self, track: Track) -> None:
        """Play a recommended song, or queue a recommended playlist."""

        if classify_query(track.query) != "search":
            self._start_search(track.query)
            return
        songs = self._recommended_songs()
        try:
            index = songs.index(track)
        except ValueError:
            return
        self.play_at(songs, index)

    def _recommended_songs(self) -> list[Track]:
        return [item for item in RECOMMENDED if classify_query(item.query) == "search"]

    def on_seek_bar_sought(self, event: SeekBar.Sought) -> None:
        event.stop()
        if self.player is None:
            return
        snapshot = self.player.snapshot()
        if snapshot.duration and snapshot.duration > 0:
            self.player.seek_ratio(event.ratio)
            return
        duration = self._known_duration(snapshot)
        if duration is None:
            return
        bounded = min(1.0, max(0.0, event.ratio))
        target = min(max(0.0, duration - 0.25), bounded * duration)
        self.player.seek_relative(target - (snapshot.position or 0.0))

    def _known_duration(self, snapshot: PlaybackSnapshot) -> float | None:
        """Prefer the stream length, then the length already stored on the song."""

        reported = snapshot.duration
        if reported is not None and reported > 0:
            return float(reported)
        track = self.current
        if track is not None and track.duration is not None and track.duration > 0:
            return float(track.duration)
        return None

    def on_volume_bar_changed(self, event: VolumeBar.Changed) -> None:
        event.stop()
        self.muted = event.level == 0
        self._set_volume(event.level)

    def play_at(self, tracks: list[Track], index: int) -> None:
        if not tracks or index < 0 or index >= len(tracks):
            return
        self.queue = list(tracks)
        self.queue_index = index
        if self.shuffle:
            self._build_order(index)
        else:
            self._order = []
        self._begin_playback(self.queue[index])
        self._schedule_queue_refresh()

    def _boot_player(self) -> None:
        if self.player is None:
            try:
                self.player = MpvPlayer(on_event=self._from_mpv, volume=self.volume)
                self.player.start()
            except Exception as exc:
                message = str(exc).strip() or exc.__class__.__name__
                if "\n" not in message:
                    message = short_error(exc)
                self.player = DeadPlayer(message)
                self._set_status(message, error=True)
                self.call_after_refresh(self.notify, message, severity="error", timeout=12)
                return
        else:
            self.player.start()
        self.player.set_volume(0 if self.muted else self.volume)

    def _shutdown_player(self) -> None:
        player = self.player
        if player is not None:
            player.shutdown()

    def _from_mpv(self, event: dict[str, object]) -> None:
        try:
            self.call_from_thread(self._on_mpv, event)
        except Exception:
            return

    def _on_mpv(self, event: dict[str, object]) -> None:
        name = event.get("event")
        if name == "start-file":
            # Only this file's end may move the queue. The one we replaced must not.
            self._entry_id = event.get("playlist_entry_id")
            return
        if name == "playback-restart":
            self._using_cached_stream = False
            self.loading = False
            self._skip_burst = 0
            self._paint_identity()
            return
        if name != "end-file":
            return
        reason = str(event.get("reason") or "")
        if reason in {"stop", "redirect", "quit"}:
            return
        if not self._same_entry(event):
            return
        self._entry_id = None
        if reason == "eof":
            if self.loop == "one":
                self._replay_current()
                return
            self._advance(1, auto=True)
            return
        if reason == "error":
            if self.current is not None:
                self._streams.discard(self.current)
                if self._using_cached_stream:
                    # A signed URL can stop working before its stated expiry.
                    self._begin_playback(self.current)
                    return
            self.loading = False
            detail = str(event.get("file_error") or "")
            if not detail and self.player is not None:
                detail = self.player.log_tail()
            self._fail_forward(detail or "Playback failed")

    def _same_entry(self, event: dict[str, object]) -> bool:
        if self._entry_id is None:
            return False
        incoming = event.get("playlist_entry_id")
        if incoming is None:
            return True
        return incoming == self._entry_id

    def _fail_forward(self, message: str) -> None:
        """A dead stream should not stop the rest of the queue."""

        self._skip_burst += 1
        if self._skip_burst > SKIP_LIMIT or not self._has_next():
            self._set_status(message or "Playback failed", error=True)
            self._paint_identity()
            self.notify(message or "Playback failed")
            return
        self._advance(1, auto=True)

    def _start_search(self, query: str, *, quick: bool = False, preview: bool = False) -> None:
        query = " ".join(query.split())
        if not query:
            return
        if self._search_timer:
            self._search_timer.stop()
            self._search_timer = None
        if query == self._submitted_query:
            if quick and classify_query(query) == "search":
                self._quick_generation = self._play_generation
            return
        self._submitted_query = "" if preview else query
        self._quick_generation = self._play_generation if quick else None
        if query == self._preview_query:
            # Enter or Quick play claims the live request already in flight.
            self._preview_query = ""
            return
        self._search_generation += 1
        generation = self._search_generation
        self._preview_query = query if preview else ""
        kind = classify_query(query)
        if quick and self._last_quick and query == self._last_quick[0]:
            track = self._last_quick[1]
            if self._streams.get(track):
                self._submitted_query = ""
                self._quick_finished(generation, [track])
                return
        if self.results and query == self._results_query:
            self._submitted_query = ""
            if quick:
                self._quick_finished(generation, self.results)
            else:
                self.query_one("#results", ListView).focus()
            return
        if kind == "search":
            self._set_status(f"Searching{glyphs.glyph('…', '...')}")
            work = partial(self._search_worker, query, generation, quick)
            name = "search"
        else:
            self._set_status(f"Opening link{glyphs.glyph('…', '...')}")
            work = partial(self._link_worker, query, generation, kind)
            name = "link"
        self.run_worker(
            work,
            thread=True,
            exclusive=False,
            group="search",
            exit_on_error=False,
            name=name,
        )

    def _search_worker(self, query: str, generation: int, quick: bool) -> None:
        try:
            tracks = self.source.search(query, limit=1) if quick else self.source.search(query)
        except Exception as exc:
            self._deliver(self._search_failed, generation, exc)
            return
        self._deliver(self._search_finished, generation, (query, tracks))

    def _quick_finished(self, generation: int, tracks: list[Track]) -> None:
        if generation != self._search_generation or self._quick_generation != self._play_generation:
            return
        if not tracks:
            self._set_status("No matches")
            return
        self.play_at(tracks[:1], 0)
        self._show_view("now")

    def _search_failed(self, generation: int, exc: BaseException) -> None:
        if generation != self._search_generation:
            return
        self._preview_query = self._submitted_query = ""
        self._set_status(short_error(exc), error=True)

    def _search_finished(self, generation: int, result: tuple[str, list[Track]]) -> None:
        if generation != self._search_generation:
            return
        self._submitted_query = ""
        query, tracks = result
        if self._quick_generation is not None:
            if tracks:
                self._last_quick = (query, tracks[0])
            self._quick_finished(generation, tracks)
            return
        preview = bool(self._preview_query)
        self._preview_query = ""
        if preview and not isinstance(self.focused, Input):
            return
        self._results_query = query
        self.results = tracks
        if tracks:
            for track in tracks[:2]:
                self._prefetch(track)
            dot = glyphs.glyph("·", ".")
            self._set_status(f"{len(tracks)} results  {dot}  streamed, nothing saved")
        else:
            self._set_status("No matches")
        self.call_later(self._show_search_results, generation, not preview)

    def _link_worker(self, query: str, generation: int, kind: str) -> None:
        try:
            title, tracks, total = self.source.collect(query, kind)
        except Exception as exc:
            self._deliver(self._search_failed, generation, exc)
            return
        self._deliver(self._link_finished, generation, (title, tracks, total, kind))

    def _link_finished(
        self,
        generation: int,
        payload: tuple[str, list[Track], int | None, str],
    ) -> None:
        if generation != self._search_generation:
            return
        self._submitted_query = ""
        title, tracks, total, kind = payload
        self._queue_tracks(title, tracks, total, kind)

    def _queue_tracks(
        self,
        title: str,
        tracks: list[Track],
        total: int | None,
        kind: str,
    ) -> None:
        """Append a video or playlist. Start it when nothing is already playing."""

        if not tracks:
            self._set_status("That link has no playable songs", error=True)
            return
        start = len(self.queue)
        self.queue.extend(tracks)
        count = len(tracks)
        if kind == "playlist":
            if total and total > count:
                note = f"Queued {count} of {total} from {title}"
            else:
                note = f"Queued {count} from {title}"
        else:
            note = f"Queued {tracks[0].title}"
        if tracks[0].query and not tracks[0].video_id:
            note += f"  {glyphs.glyph('·', '.')}  streaming from YouTube"
        if not self._playback_active():
            pick = start
            if self.shuffle and count > 1:
                pick = random.randrange(start, start + count)
            if self.shuffle:
                self._build_order(pick)
            self.queue_index = pick
            self._begin_playback(self.queue[pick])
            note = f"Playing {glyphs.glyph('·', '.')} " + note
        elif self.shuffle:
            self._insert_upcoming(start, count)
        self._set_status(note)
        self.notify(note)
        try:
            self.query_one("#search-input", Input).value = ""
        except NoMatches:
            pass
        self._schedule_queue_refresh()
        self._show_view("queue")

    def _playback_active(self) -> bool:
        if self.current is None or self.queue_index is None:
            return False
        if self.loading:
            return True
        if self.player is None:
            return False
        return not self.player.snapshot().idle

    async def _show_search_results(self, generation: int, focus: bool) -> None:
        await self._mount_tracks("#results", self.results)
        if generation != self._search_generation:
            return
        if self.results and focus:
            results = self.query_one("#results", ListView)
            results.index = 0
            results.focus()

    def _begin_playback(self, track: Track) -> None:
        self.current = track
        self._entry_id = None
        self._pending_prefetch.clear()
        self._play_generation += 1
        generation = self._play_generation
        self._set_status("")
        if isinstance(self.player, DeadPlayer):
            self.loading = False
            self._set_status(self.player.message, error=True)
            self.notify(self.player.message, severity="error", timeout=8)
            try:
                self._paint_identity()
                self._mark_playing()
            except NoMatches:
                return
            return
        if self.player is not None:
            self.player.stop()
        self.loading = True
        stream = self._streams.get(track)
        self._using_cached_stream = stream is not None
        if stream is not None:
            self._resolve_ready(generation, stream)
        else:
            self._request_stream(track, generation)
        try:
            self._paint_identity()
            self._mark_playing()
        except NoMatches:
            return

    def _prepare_next(self) -> None:
        if self.queue_index is None or not self.queue or self.loop == "one":
            return
        for step in (1, 2):
            index = self._neighbor(step)
            if index >= len(self.queue) and self.loop == "all" and not self.shuffle:
                index %= len(self.queue)
            if 0 <= index < len(self.queue) and index != self.queue_index:
                self._prefetch(self.queue[index])

    def _prefetch(self, track: Track) -> None:
        if isinstance(self.player, DeadPlayer) or self._streams.get(track) is not None:
            return
        if stream_key(track) in self._resolving:
            return
        # Two background slots, plus the latest two candidates while scrolling.
        # Explicit Play always gets to start immediately or claim an active lookup.
        if len(self._resolving) >= 2:
            if track not in self._pending_prefetch:
                self._pending_prefetch = [*self._pending_prefetch[-1:], track]
            return
        self._request_stream(track, None)

    def _request_stream(self, track: Track, generation: int | None) -> None:
        key = stream_key(track)
        running = key in self._resolving
        self._resolving[key] = generation
        if not running:
            self.run_worker(self._resolve_worker(track), group="play", name="resolve")

    async def _resolve_worker(self, track: Track) -> None:
        key = stream_key(track)
        try:
            stream = await asyncio.to_thread(self.source.resolve, track)
        except Exception as exc:
            generation = self._resolving.pop(key)
            if generation is not None:
                self._resolve_failed(generation, exc)
        else:
            self._streams.put(track, stream)
            generation = self._resolving.pop(key)
            if generation is not None:
                self._resolve_ready(generation, stream)
        while self._pending_prefetch and len(self._resolving) < 2:
            self._prefetch(self._pending_prefetch.pop(0))

    def _resolve_failed(self, generation: int, exc: BaseException) -> None:
        if generation != self._play_generation:
            return
        self.loading = False
        self._fail_forward(short_error(exc))

    def _resolve_ready(self, generation: int, stream: Stream) -> None:
        if generation != self._play_generation or self.player is None:
            return
        try:
            self.player.load(stream)
        except Exception as exc:
            self.loading = False
            self._set_status(short_error(exc), error=True)
            self._paint_identity()
        else:
            self._prepare_next()
            self.query_one("#track-artist", Static).update(f"Buffering{glyphs.glyph('…', '...')}")

    def _build_order(self, start: int | None) -> None:
        """Current song first, then the rest of the queue in random order."""

        rest = [index for index in range(len(self.queue)) if index != start]
        random.shuffle(rest)
        if start is None or not 0 <= start < len(self.queue):
            self._order = rest
            return
        self._order = [start, *rest]

    def _insert_upcoming(self, start: int, count: int) -> None:
        """Drop newly queued songs into the remaining shuffle, after the current one."""

        if count <= 0:
            return
        new = list(range(start, start + count))
        random.shuffle(new)
        if self.queue_index in self._order:
            at = self._order.index(self.queue_index)
            head = self._order[: at + 1]
            tail = [index for index in self._order[at + 1 :] if index < start]
        else:
            head = [index for index in self._order if index < start]
            tail = []
        for index in new:
            tail.insert(random.randint(0, len(tail)), index)
        self._order = head + tail

    def _ensure_order(self) -> None:
        expected = list(range(len(self.queue)))
        if sorted(self._order) != expected:
            current = self.queue_index if self.queue_index in expected else None
            self._build_order(current)

    def _neighbor(self, step: int) -> int:
        """Queue index `step` songs away. Out of range means the end or the start."""

        if self.queue_index is None:
            return -1
        if not self.shuffle:
            return self.queue_index + step
        self._ensure_order()
        if self.queue_index in self._order:
            at = self._order.index(self.queue_index)
        else:
            at = -1
        target = at + step
        if target < 0:
            return -1
        if target >= len(self._order):
            return len(self.queue)
        return self._order[target]

    def _has_next(self) -> bool:
        if self.queue_index is None or not self.queue:
            return False
        if self.loop == "all":
            return True
        nxt = self._neighbor(1)
        return 0 <= nxt < len(self.queue)

    def _wrap_index(self, step: int) -> int:
        """First song after the queue ends, or the last song before it starts."""

        if self.shuffle:
            self._ensure_order()
            if step > 0:
                self._build_order(None)
                return self._order[0] if self._order else 0
            return self._order[-1] if self._order else len(self.queue) - 1
        if step > 0:
            return 0
        return len(self.queue) - 1

    def _replay_current(self) -> None:
        if self.queue_index is None or not self.queue:
            return
        self._begin_playback(self.queue[self.queue_index])
        self._schedule_queue_refresh()

    def _advance(self, step: int, auto: bool) -> None:
        if self.queue_index is None or not self.queue:
            return
        nxt = self._neighbor(step)
        if nxt < 0 or nxt >= len(self.queue):
            if self.loop == "all":
                nxt = self._wrap_index(step)
            elif nxt < 0:
                if self.player is not None:
                    self.player.seek_ratio(0)
                return
            else:
                self.loading = False
                self._set_status("End of queue")
                self._paint_identity()
                if not auto:
                    self.notify("End of queue")
                return
        self.queue_index = nxt
        self._begin_playback(self.queue[nxt])
        self._schedule_queue_refresh()

    def _deliver(self, callback: object, generation: int, payload: object) -> None:
        try:
            self.call_from_thread(callback, generation, payload)  # type: ignore[arg-type]
        except Exception:
            return

    def _tick(self) -> None:
        if self.player is None:
            return
        try:
            snapshot = self.player.snapshot()
            if (
                self.loading
                and snapshot.position
                and snapshot.position > 0.15
                and not snapshot.idle
            ):
                self.loading = False
                self._using_cached_stream = False
                self._paint_identity()
            self._paint_progress(snapshot)
            self._paint_play_button(snapshot)
            self._paint_skip_buttons(snapshot)
        except NoMatches:
            return

    def _paint_identity(self) -> None:
        title = self.query_one("#track-title", Static)
        artist = self.query_one("#track-artist", Static)
        now_title = self.query_one("#now-title", Static)
        now_artist = self.query_one("#now-artist", Static)
        if self.current is None:
            title.update("Nothing playing")
            artist.update("Search for a song to start")
            now_title.update("Nothing playing")
            now_artist.update("Search for a song and press enter")
            self.query_one("#up-next", Static).update("Nothing queued yet")
            return
        track = self.current
        title.update(track.title)
        if self.loading:
            phase = "Finding stream" if stream_key(track) in self._resolving else "Buffering"
            artist.update(f"{phase}{glyphs.glyph('…', '...')}")
        else:
            position = ""
            if self.queue_index is not None and self.queue:
                position = f"   {glyphs.glyph('·', '.')}   {self.queue_index + 1} of {len(self.queue)}"
            artist.update(f"{track.artist}{position}")
        now_title.update(track.title)
        now_artist.update(track.artist)
        self._paint_up_next()

    def _paint_up_next(self) -> None:
        label = self.query_one("#up-next", Static)
        if self.queue_index is None:
            label.update("")
            return
        if self.shuffle:
            self._ensure_order()
            if self.queue_index in self._order:
                at = self._order.index(self.queue_index)
            else:
                at = -1
            indexes = self._order[at + 1 : at + 4]
        else:
            indexes = list(range(self.queue_index + 1, min(len(self.queue), self.queue_index + 4)))
        if not indexes:
            label.update("Nothing else in the queue")
            return
        dot = glyphs.glyph("·", "-")
        lines = [
            f"{index + 1:>2}   {self.queue[index].title}  {dot}  {self.queue[index].artist}"
            for index in indexes
        ]
        label.update("\n".join(lines))

    def _paint_progress(self, snapshot: PlaybackSnapshot) -> None:
        position = snapshot.position or 0.0
        duration = self._known_duration(snapshot)
        active = self.current is not None and duration is not None and duration > 0
        fraction = 0.0
        if active and duration:
            fraction = min(1.0, max(0.0, position / duration))
        bar = self.query_one("#seek-bar", SeekBar)
        bar.active = active
        bar.fraction = fraction
        self.query_one("#time-pos", Static).update(format_duration(position if active else 0))
        self.query_one("#time-dur", Static).update(
            format_duration(duration) if active else "--:--"
        )

    def _paint_play_button(self, snapshot: PlaybackSnapshot) -> None:
        playing = (
            self.current is not None
            and not self.loading
            and not snapshot.paused
            and not snapshot.idle
        )
        label = glyphs.glyph("▮ ▮", "| |") if playing else glyphs.glyph("▶", ">")
        state = "Playing" if playing else "Paused" if not snapshot.idle else "Ready"
        if self.loading:
            label = glyphs.glyph("…", "...")
            state = "Loading"
        if label == self._play_label:
            return
        self._play_label = label
        self.query_one("#now-note", Static).update(state)
        self.query_one("#btn-play", Static).update(label)

    def _paint_shuffle(self) -> None:
        self.query_one("#btn-shuffle").set_class(self.shuffle, "on")

    def _paint_loop(self) -> None:
        button = self.query_one("#btn-loop", Static)
        button.set_class(self.loop != "off", "on")
        label = "1" if self.loop == "one" else glyphs.glyph("↻", "RP")
        if label != self._loop_label:
            self._loop_label = label
            button.update(label)

    def _paint_skip_buttons(self, snapshot: PlaybackSnapshot) -> None:
        has_prev = self.loop == "all" or self._neighbor(-1) >= 0 or bool(
            snapshot.position and snapshot.position > 3 and self.current is not None
        )
        self.query_one("#btn-prev").set_class(not has_prev, "dim")
        self.query_one("#btn-next").set_class(not self._has_next(), "dim")
        self._paint_shuffle()
        self._paint_loop()

    def _paint_volume(self) -> None:
        bar = self.query_one("#volume-bar", VolumeBar)
        bar.muted = self.muted
        bar.level = self.volume
        readout = "off" if self.muted else f"{self.volume:>3}"
        self.query_one("#volume-readout", Static).update(readout)

    def _set_volume(self, value: int) -> None:
        self.volume = max(0, min(100, int(value)))
        if self.volume > 0:
            self.muted = False
        self._apply_volume()
        self._paint_volume()

    def _apply_volume(self) -> None:
        save_volume(self.config_path, self.volume)
        if self.player is not None:
            self.player.set_volume(0 if self.muted else self.volume)

    def _seek(self, seconds: float) -> None:
        if self.player is None or self.current is None:
            return
        self.player.seek_relative(seconds)

    def _show_view(self, name: str) -> None:
        for view_name in ("search", "queue", "now"):
            shown = view_name == name
            self.query_one(f"#view-{view_name}").set_class(shown, "visible")
            self.query_one(f"#nav-{view_name}").set_class(shown, "active")
        self._focus_view(name)

    def _focus_view(self, name: str) -> None:
        """Move focus onto the visible view so keys are not stuck in a hidden list."""

        if name == "search" and self.results:
            self.query_one("#results", ListView).focus()
            return
        if name == "search":
            self.query_one("#search-input", Input).focus()
            return
        if name == "queue" and self.queue:
            self.query_one("#queue-list", ListView).focus()
            return
        self.screen.set_focus(None)

    def _set_status(self, text: str, error: bool = False) -> None:
        try:
            status = self.query_one("#status", Static)
        except NoMatches:
            return
        status.display = bool(text)
        status.update(text)
        status.set_class(error, "error")

    def _highlighted_track(self) -> Track | None:
        focused = self.focused
        if not isinstance(focused, ListView):
            return None
        item = focused.highlighted_child
        if isinstance(item, TrackItem):
            return item.track
        return None

    def _mark_playing(self) -> None:
        for item in self.query(TrackItem):
            item.set_playing(self._same_track(item.track))

    def _update_empty_states(self) -> None:
        show_results = bool(self.results)
        self.query_one("#results").set_class(show_results, "show")
        self.query_one("#recommendations").set_class(not show_results, "show")
        self.query_one("#recommend-label", Static).update(
            "SEARCH RESULTS" if show_results else "RECOMMENDED"
        )
        if self.queue:
            count = len(self.queue)
            hint = f"{count} track" + ("s" if count != 1 else "")
            if all(track.duration for track in self.queue):
                length = sum(track.duration or 0 for track in self.queue)
                hint += f"  {glyphs.glyph('·', '.')}  {format_duration(length)}"
            self.query_one("#queue-hint", Static).update(hint)
        self.query_one("#queue-list").set_class(bool(self.queue), "show")
        self.query_one("#empty-queue").set_class(not self.queue, "show")

    def _same_track(self, track: Track) -> bool:
        current = self.current
        if current is None:
            return False
        if current.video_id and track.video_id:
            return track.video_id == current.video_id
        return (
            track.title == current.title
            and track.artist == current.artist
            and track.query == current.query
        )

    def _schedule_queue_refresh(self) -> None:
        self.call_later(self._mount_queue_list)

    async def _mount_recommendations(self) -> None:
        async with self._ui_lock:
            view = self.query_one("#recommendations", ListView)
            await view.clear()
            items = [
                TrackItem(track, index + 1, playing=self._same_track(track))
                for index, track in enumerate(RECOMMENDED)
            ]
            if items:
                await view.extend(items)
            self._update_empty_states()
        self._fill_recommendation_lengths()

    def _fill_recommendation_lengths(self) -> None:
        """Playlist rows have no single-song length until the page is read."""

        reader = getattr(self.source, "list_duration", None)
        if reader is None:
            return
        queries = [
            track.query
            for track in RECOMMENDED
            if not track.duration and classify_query(track.query) != "search" and track.query
        ]
        if not queries:
            return
        self.run_worker(
            partial(self._recommendation_length_worker, queries),
            thread=True,
            exclusive=False,
            group="recommend-length",
            exit_on_error=False,
            name="recommend-length",
        )

    def _recommendation_length_worker(self, queries: list[str]) -> None:
        reader = getattr(self.source, "list_duration", None)
        if reader is None:
            return
        found: list[tuple[str, int]] = []
        for query in queries:
            try:
                seconds = reader(query)
            except Exception:
                continue
            if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
                continue
            found.append((query, seconds))
        if found:
            self._deliver(self._apply_recommendation_lengths, 0, found)

    def _apply_recommendation_lengths(self, _generation: int, found: list[tuple[str, int]]) -> None:
        by_query = dict(found)
        for item in self.query("#recommendations TrackItem"):
            seconds = by_query.get(item.track.query)
            if seconds:
                item.set_duration(seconds)

    async def _mount_queue_list(self) -> None:
        view = self.query_one("#queue-list", ListView)
        rows = view.children
        # A skip only moves the cursor. Appending a song only needs one row.
        if len(rows) > len(self.queue) or any(
            row.track != track for row, track in zip(rows, self.queue)
        ):
            await view.clear()
        start = len(rows)
        if start < len(self.queue):
            if start and not self.loading:
                self._prepare_next()
            await view.extend([
                TrackItem(track, index + 1, playing=self._same_track(track))
                for index, track in enumerate(self.queue[start:], start)
            ])
        self._update_empty_states()
        if not self.queue or self.queue_index is None:
            return
        view.index = min(self.queue_index, len(self.queue) - 1)

    async def _mount_tracks(self, list_id: str, tracks: list[Track]) -> None:
        async with self._ui_lock:
            view = self.query_one(list_id, ListView)
            await view.clear()
            items = [
                TrackItem(track, index + 1, playing=self._same_track(track))
                for index, track in enumerate(tracks)
            ]
            if items:
                await view.extend(items)
            self._update_empty_states()
