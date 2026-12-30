"""Spotify-style terminal widgets: sidebar, lists, transport, and help."""

from __future__ import annotations

from dataclasses import replace
from math import ceil

from rich.color import Color
from rich.segment import Segment, Segments
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult, RenderResult
from textual.containers import Horizontal, Vertical
from textual.events import Click, Key, MouseScrollDown, MouseScrollUp
from textual.message import Message
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.scrollbar import ScrollBar, ScrollBarRender
from textual.widget import Widget
from textual.widgets import Input, ListItem, ListView, Static

from tplay import glyphs
from tplay.models import Track

# Short enough that holding j/k stays with the highlight, long enough to glide.
_SCROLL_GLIDE = 0.12


class ThinScrollBarRender(ScrollBarRender):
    """One hairline thumb. The library bar is a reversed cell plus stepped caps."""

    @classmethod
    def render_bar(
        cls,
        size: int = 25,
        virtual_size: float = 50,
        window_size: float = 20,
        position: float = 0,
        thickness: int = 1,
        vertical: bool = True,
        back_color: Color = Color.parse("#555555"),
        bar_color: Color = Color.parse("bright_magenta"),
    ) -> Segments:
        width = thickness if vertical else 1
        blank = " " * width
        # A box-drawing stroke, the same on every row, so the thumb is one line.
        stroke = (glyphs.glyph("│", "|") if vertical else glyphs.glyph("─", "-")) * width
        size_i = max(0, int(size))
        if (
            size_i
            and window_size
            and virtual_size
            and size != virtual_size
            and virtual_size > window_size
        ):
            thumb_cells = max(1, min(size_i, ceil(window_size * size_i / virtual_size)))
            room = virtual_size - window_size
            start = int((size_i - thumb_cells) * (position / room))
            start = max(0, min(start, size_i - thumb_cells))
            end = start + thumb_cells
            upper = {"@mouse.down": "scroll_up"}
            lower = {"@mouse.down": "scroll_down"}
            grab = {"@mouse.down": "grab"}
            above = Segment(blank, Style(bgcolor=back_color, meta=upper))
            below = Segment(blank, Style(bgcolor=back_color, meta=lower))
            thumb = Segment(
                stroke,
                Style(color=bar_color, bgcolor=back_color, meta=grab),
            )
            segments = [above] * start + [thumb] * (end - start) + [below] * (size_i - end)
        else:
            segments = [Segment(blank, Style(bgcolor=back_color))] * size_i
        if vertical:
            return Segments(segments, new_lines=True)
        return Segments((segments + [Segment.line()]) * thickness, new_lines=False)


ScrollBar.renderer = ThinScrollBarRender


def _glide_scroll(widget: Widget, event: MouseScrollDown | MouseScrollUp, *, down: bool) -> None:
    """Wheel movement eases to the next rows instead of jumping."""

    horizontal = bool(getattr(event, "ctrl", False) or getattr(event, "shift", False))
    if horizontal:
        if not widget.allow_horizontal_scroll:
            return
        moved = (
            widget._scroll_right_for_pointer(animate=True, duration=_SCROLL_GLIDE, easing="out_cubic")
            if down
            else widget._scroll_left_for_pointer(animate=True, duration=_SCROLL_GLIDE, easing="out_cubic")
        )
    else:
        if not widget.allow_vertical_scroll:
            return
        moved = (
            widget._scroll_down_for_pointer(animate=True, duration=_SCROLL_GLIDE, easing="out_cubic")
            if down
            else widget._scroll_up_for_pointer(animate=True, duration=_SCROLL_GLIDE, easing="out_cubic")
        )
    if moved:
        event.stop()


class _GlideScroll:
    """Mouse-wheel scrolling that glides. Keyboard lists override the highlight scroll."""

    def _on_mouse_scroll_down(self, event: MouseScrollDown) -> None:
        _glide_scroll(self, event, down=True)  # type: ignore[arg-type]

    def _on_mouse_scroll_up(self, event: MouseScrollUp) -> None:
        _glide_scroll(self, event, down=False)  # type: ignore[arg-type]


class SmoothList(_GlideScroll, ListView):
    """A list whose highlight glides into view."""

    def watch_index(self, old_index: int | None, new_index: int | None) -> None:
        if new_index is not None and 0 <= new_index < len(self._nodes):
            selected = self._nodes[new_index]
            if selected.region:
                self.scroll_to_widget(
                    selected,
                    animate=True,
                    duration=_SCROLL_GLIDE,
                    easing="out_cubic",
                )
            else:
                self.call_after_refresh(
                    self.scroll_to_widget,
                    selected,
                    animate=True,
                    duration=_SCROLL_GLIDE,
                    easing="out_cubic",
                )

        if self._is_valid_index(old_index):
            self._nodes[old_index].highlighted = False

        if (
            new_index is not None
            and self._is_valid_index(new_index)
            and not self._nodes[new_index].disabled
        ):
            child = self._nodes[new_index]
            child.highlighted = True
            self.post_message(self.Highlighted(self, child))
        else:
            self.post_message(self.Highlighted(self, None))


class SmoothPane(_GlideScroll, Vertical):
    """A vertical pane whose wheel scroll glides."""

# Shown on the search page before anyone types. A song row has an empty video
# id and is resolved with a YouTube search. A playlist row stores the link in
# query and is opened through the normal playlist collector.
RECOMMENDED: tuple[Track, ...] = (
    Track("", "Never Gonna Give You Up", "Rick Astley", 213, "Rick Astley - Never Gonna Give You Up"),
    Track("", "Bohemian Rhapsody", "Queen", 355, "Queen - Bohemian Rhapsody"),
    Track("", "Blinding Lights", "The Weeknd", 200, "The Weeknd - Blinding Lights"),
    Track("", "Levitating", "Dua Lipa", 203, "Dua Lipa - Levitating"),
    Track("", "As It Was", "Harry Styles", 167, "Harry Styles - As It Was"),
    Track("", "Sweater Weather", "The Neighbourhood", 240, "The Neighbourhood - Sweater Weather"),
    Track("", "Today's Top Hits", "Playlist · Spotify", None, "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"),
    Track("", "RapCaviar", "Playlist · Spotify", None, "https://open.spotify.com/playlist/37i9dQZF1DX0XUsuxWHRQd"),
    Track("", "Peaceful Piano", "Playlist · Spotify", None, "https://open.spotify.com/playlist/37i9dQZF1DX4sWSpwq3LiO"),
)

SIDEBAR_KEYS = """\
/ search     enter play
a queue      space pause
n next       p previous
s shuffle    r repeat
arrows 10s   shift 30s
+ - volume   m mute
1 2 3 pages  j k move
? help       ctrl+c quit"""

HELP_TEXT = """\
Keyboard                                          esc closes

  /              focus search
  enter          search or play the highlighted song
  ctrl+enter     play the first search match
  down           move from search to the list
  paste a link   queue a YouTube or Spotify playlist
  a              add the highlighted song to the queue
  space          play or pause
  n / p          next / previous
  s              shuffle
  r              repeat queue, then the song
  left / right   seek 10 seconds
  shift+arrows   seek 30 seconds
  + / -          volume
  m              mute
  1 / 2 / 3      search / queue / now playing
  j / k          move through the list
  ?              this help
  ctrl+c         quit

Click a row to play it.
Click the progress bar to seek.
Scroll or click the volume bar to change volume.

Audio streams directly. Nothing is written to disk.
"""


class ActionLabel(Static):
    """A borderless click target that runs an app action."""

    def __init__(self, label: str, action: str, **kwargs: object) -> None:
        super().__init__(label, markup=False, **kwargs)  # type: ignore[arg-type]
        self.action_name = action

    def on_click(self, event: Click) -> None:
        event.stop()
        callback = getattr(self.app, f"action_{self.action_name}", None)
        if callback is not None:
            callback()


class PlayButton(ActionLabel):
    """A one-line control with a three-row mouse target."""

    def render(self) -> Text:
        mint = "#99ffcd" if self.is_mouse_over else "#55e6ad"
        return Text(str(self.content).center(7), style=f"bold #081923 on {mint}")


class TrackItem(ListItem):
    """One row in the search results or the queue."""

    def __init__(self, track: Track, number: int, playing: bool = False) -> None:
        super().__init__(classes="playing" if playing else "")
        self.track = track
        self.number = number
        self._playing = playing

    class Hovered(Message):
        def __init__(self, item: TrackItem) -> None:
            super().__init__()
            self.item = item

    def on_enter(self) -> None:
        self.post_message(self.Hovered(self))

    def render(self) -> Text:
        # One renderable per song keeps long playlists cheap to mount.
        width = self.size.width
        mark = glyphs.glyph("▶", ">") if self._playing else str(self.number)
        color = "#55e6ad" if self._playing else "#edf5ff"
        marker = f"{mark:^5}" if width >= 38 else f"{mark:>2} "
        length = self.track.duration_text.rjust(8)
        title_width = max(1, width - len(marker + length))
        title = Text(self.track.title, style=f"bold {color}")
        title.truncate(title_width, overflow="ellipsis", pad=True)
        artist = Text(self.track.artist, style="#98abc3")
        artist.truncate(title_width + len(length), overflow="ellipsis")
        row = Text(no_wrap=True)
        row.append(marker, style=color if self._playing else "#89a1ba")
        row.append(title)
        row.append(length, style="#98abc3")
        row.append("\n" + " " * len(marker))
        row.append(artist)
        return row

    def set_playing(self, playing: bool) -> None:
        if self._playing == playing:
            return
        self._playing = playing
        self.set_class(playing, "playing")
        self.refresh()

    def set_duration(self, seconds: int) -> None:
        """Fill a length that was unknown when the row was built."""

        if self.track.duration or seconds <= 0:
            return
        self.track = replace(self.track, duration=seconds)
        self.refresh()


class SeekBar(Static):
    """Clickable progress bar. Played audio is green, the rest is gray."""

    fraction = reactive(0.0)
    active = reactive(False)

    class Sought(Message):
        def __init__(self, ratio: float) -> None:
            super().__init__()
            self.ratio = ratio

    def render(self) -> RenderResult:
        width = max(1, self.size.width)
        bar = glyphs.glyph("━", "-")
        if not self.active:
            return Text(bar * width, style="#364359")
        pos = round(min(1.0, max(0.0, self.fraction)) * (width - 1))
        pos = min(width - 1, max(0, pos))
        text = Text()
        text.append(bar * pos, style="#55e6ad")
        text.append(glyphs.glyph("●", "o"), style="#ffffff")
        text.append(bar * (width - pos - 1), style="#445267")
        return text

    def on_click(self, event: Click) -> None:
        width = max(1, self.size.width)
        offset = event.get_content_offset(self)
        cell = offset.x if offset is not None else event.x
        ratio = min(1.0, max(0.0, cell / width))
        self.post_message(self.Sought(ratio))


class VolumeBar(Static):
    """Clickable volume meter."""

    level = reactive(80)
    muted = reactive(False)

    class Changed(Message):
        def __init__(self, level: int) -> None:
            super().__init__()
            self.level = level

    def render(self) -> RenderResult:
        width = max(1, self.size.width)
        amount = 0 if self.muted else max(0, min(100, int(self.level)))
        filled = round(amount / 100 * width)
        filled = min(width, max(0, filled))
        color = "#4d4d4d" if self.muted else "#55e6ad"
        text = Text()
        text.append(glyphs.glyph("█", "#") * filled, style=color)
        text.append(glyphs.glyph("░", ".") * (width - filled), style="#364359")
        return text

    def on_click(self, event: Click) -> None:
        width = max(1, self.size.width)
        offset = event.get_content_offset(self)
        cell = offset.x if offset is not None else event.x
        level = round(min(1.0, max(0.0, cell / max(1, width - 1))) * 100)
        self.post_message(self.Changed(max(0, min(100, level))))


class VolumeBox(Horizontal):
    """Volume controls. The mouse wheel adjusts the level."""

    def compose(self) -> ComposeResult:
        yield ActionLabel(glyphs.glyph("−", "-"), "volume_down", id="btn-vol-down", classes="vol-btn")
        yield VolumeBar(id="volume-bar")
        yield ActionLabel("+", "volume_up", id="btn-vol-up", classes="vol-btn")
        yield Static(" 80", id="volume-readout", markup=False)

    def on_mouse_scroll_up(self, event: object) -> None:
        self.app.action_volume_up()

    def on_mouse_scroll_down(self, event: object) -> None:
        self.app.action_volume_down()


class Sidebar(Vertical):
    def __init__(self) -> None:
        super().__init__(id="sidebar")

    def compose(self) -> ComposeResult:
        mark = glyphs.glyph("╱╱╱", "///")
        yield Static(f"[#55e6ad]{mark}[/]  tplay", id="logo")
        yield Static("LIBRARY", id="tagline", markup=False)
        yield ActionLabel("1  Search", "show_search", id="nav-search", classes="nav active")
        yield ActionLabel("2  Queue", "show_queue", id="nav-queue", classes="nav")
        yield ActionLabel("3  Now playing", "show_now", id="nav-now", classes="nav")
        keys = Text(SIDEBAR_KEYS)
        keys.highlight_regex(r"(?m)(?:^|  +)(\S+(?: -| 2 3)?)", style="bold #a1c6cf")
        yield Static(keys, id="sidebar-keys")


class SearchView(Vertical):
    def __init__(self) -> None:
        super().__init__(id="view-search", classes="view visible")

    def compose(self) -> ComposeResult:
        with Horizontal(id="search-header"):
            yield Static("Search", classes="page-title", markup=False)
            yield ActionLabel("Ctrl+Enter  Quick play", "quick_play", id="quick-play")
        yield Input(
            placeholder="Song, artist, YouTube or Spotify link",
            id="search-input",
            select_on_focus=False,
        )
        yield Static("", id="status", markup=False)
        yield Static("RECOMMENDED", id="recommend-label", markup=False)
        yield SmoothList(id="recommendations", classes="show")
        yield SmoothList(id="results")


class QueueView(Vertical):
    def __init__(self) -> None:
        super().__init__(id="view-queue", classes="view")

    def compose(self) -> ComposeResult:
        yield Static("Queue", classes="page-title", markup=False)
        yield Static("No tracks queued", id="queue-hint", markup=False)
        yield SmoothList(id="queue-list")
        yield Static(
            "Your queue is empty\n\nPress / to search, then a to add a song.",
            id="empty-queue",
            classes="show",
            markup=False,
        )


class NowView(Vertical):
    def __init__(self) -> None:
        super().__init__(id="view-now", classes="view")

    def compose(self) -> ComposeResult:
        yield Static("Now playing", classes="page-title", markup=False)
        with SmoothPane(id="now-body"):
            yield Static("Nothing playing", id="now-title", markup=False)
            yield Static("Search for a song and press enter", id="now-artist", markup=False)
            yield Static("Ready", id="now-note", markup=False)
            yield Static("Up next", id="up-next-label", markup=False)
            yield Static("", id="up-next", markup=False)


class PlayerBar(Vertical):
    def __init__(self) -> None:
        super().__init__(id="player")

    def compose(self) -> ComposeResult:
        with Horizontal(id="player-top"):
            with Vertical(id="player-meta"):
                yield Static("Nothing playing", id="track-title", markup=False)
                yield Static("Search for a song to start", id="track-artist", markup=False)
            with Horizontal(id="transport"):
                yield ActionLabel(glyphs.glyph("⇄", "SH"), "toggle_shuffle", id="btn-shuffle", classes="transport-btn")
                yield ActionLabel(glyphs.glyph("┃◀◀", "|<<"), "previous_track", id="btn-prev", classes="transport-btn")
                yield PlayButton(glyphs.glyph("▶", ">"), "toggle_pause", id="btn-play", classes="transport-btn play")
                yield ActionLabel(glyphs.glyph("▶▶┃", ">>|"), "next_track", id="btn-next", classes="transport-btn")
                yield ActionLabel(glyphs.glyph("↻", "RP"), "toggle_loop", id="btn-loop", classes="transport-btn")
            with Horizontal(id="player-right"):
                yield VolumeBox(id="volume-box")
        with Horizontal(id="player-bottom"):
            yield Static("0:00", id="time-pos", markup=False)
            yield SeekBar(id="seek-bar")
            yield Static("--:--", id="time-dur", markup=False)


class HelpScreen(ModalScreen[None]):
    """Shortcut card. Any key or click closes it."""

    def compose(self) -> ComposeResult:
        yield Static(HELP_TEXT, id="help-card", markup=False)

    def on_key(self, event: Key) -> None:
        event.stop()
        self.dismiss()

    def on_click(self, event: Click) -> None:
        self.dismiss()
