from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Condition, Event


class MJPEGServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int]) -> None:
        self.requested = Event()
        self._ready = Condition()
        self._jpeg = b""
        self._sequence = 0
        self._closed = False
        super().__init__(address, VideoStreamHandler)

    def publish(self, jpeg: bytes) -> None:
        with self._ready:
            self._jpeg = jpeg
            self._sequence += 1
            self.requested.clear()
            self._ready.notify_all()

    def next_frame(self) -> bytes | None:
        with self._ready:
            previous = self._sequence
            self.requested.set()
            self._ready.wait_for(lambda: self._closed or self._sequence != previous)
            return None if self._closed else self._jpeg

    def server_close(self) -> None:
        with self._ready:
            self._closed = True
            self._ready.notify_all()
        super().server_close()


class VideoStreamHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        assert isinstance(self.server, MJPEGServer)
        try:
            self.send_response(200)
            self.send_header(
                "Content-Type", "multipart/x-mixed-replace; boundary=jpgboundary"
            )
            self.end_headers()
            while jpeg := self.server.next_frame():
                # Slow clients can skip frames without blocking the producer.
                self.wfile.write(b"--jpgboundary\r\n")
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.end_headers()
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
        except ConnectionError:
            # Browsers close the connection when the tab is closed or refreshed.
            return
