"""Holds a live channel's video on disk while the browser is not reading it.

A paused browser soon stops reading. A broadcast does not wait, so without this what was shown during a long
pause would be lost. It is kept in temporary files, each deleted once it has been read.
"""
import tempfile
import threading
from collections import deque

SEGMENT_SIZE = 16 * 1024 * 1024
READ_SIZE = 64 * 1024


class _Segment:
    def __init__(self):
        self.file = tempfile.TemporaryFile()
        self.written = 0
        self.read = 0


class LiveBuffer:
    """Bytes in order, written by one thread and read by another. Holds at most about `limit` unread bytes: a
    writer then waits for the reader."""

    def __init__(self, limit: int, segment_size: int = SEGMENT_SIZE):
        self._limit = limit
        self._segment_size = segment_size
        self._segments = deque()
        self._unread = 0
        self._finished = False
        self._closed = False
        self._changed = threading.Condition()

    def write(self, data: bytes) -> bool:
        """Adds data, waiting for room. False once the buffer is closed."""
        with self._changed:
            self._changed.wait_for(lambda: self._closed or self._unread < self._limit)
            if self._closed:
                return False
            if not self._segments or self._segments[-1].written >= self._segment_size:
                self._segments.append(_Segment())
            segment = self._segments[-1]
            segment.file.seek(segment.written)
            segment.file.write(data)
            segment.written += len(data)
            self._unread += len(data)
            self._changed.notify_all()
            return True

    def finish(self):
        """Nothing more will be written: a reader gets what is left, then b''"""
        with self._changed:
            self._finished = True
            self._changed.notify_all()

    def read(self, size: int = READ_SIZE) -> bytes:
        """The next bytes, waiting for some. b'' at the end."""
        with self._changed:
            self._changed.wait_for(lambda: self._unread or self._finished or self._closed)
            if self._closed or not self._unread:
                return b''
            segment = self._segments[0]
            if segment.read == segment.written:  # read to its end, and there is a later one
                self._segments.popleft().file.close()
                segment = self._segments[0]
            segment.file.seek(segment.read)
            data = segment.file.read(min(size, segment.written - segment.read))
            segment.read += len(data)
            self._unread -= len(data)
            self._changed.notify_all()
            return data

    def close(self):
        """Lets go of everything held, and of a waiting reader or writer"""
        with self._changed:
            self._closed = True
            self._unread = 0
            while self._segments:
                self._segments.popleft().file.close()
            self._changed.notify_all()
