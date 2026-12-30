"""Short-lived stream URLs. Audio stays in mpv."""

from collections import OrderedDict
from threading import Lock
from time import monotonic, time
from urllib.parse import parse_qs, urlparse

from tplay.models import Stream, Track


def stream_key(track: Track) -> str:
    if track.video_id:
        return "id:" + track.video_id
    return "query:" + (track.query or track.title)


class StreamCache:
    """Shared by the link collector and the UI. Never persist signed URLs."""

    def __init__(self) -> None:
        self._entries: OrderedDict[str, tuple[float, Stream]] = OrderedDict()
        self._lock = Lock()

    def put(self, track: Track, stream: Stream) -> None:
        ttl = 15 * 60
        expiry = parse_qs(urlparse(stream.url).query).get("expire")
        if expiry:
            try:
                ttl = min(ttl, int(expiry[0]) - time() - 60)
            except ValueError:
                return
        if ttl <= 0:
            return
        key = stream_key(track)
        with self._lock:
            self._entries[key] = (monotonic() + ttl, stream)
            self._entries.move_to_end(key)
            if len(self._entries) > 24:
                self._entries.popitem(last=False)

    def get(self, track: Track) -> Stream | None:
        key = stream_key(track)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            deadline, stream = entry
            if monotonic() >= deadline:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return stream

    def discard(self, track: Track) -> None:
        with self._lock:
            self._entries.pop(stream_key(track), None)
