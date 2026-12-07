"""A single byte stream for Preview text headers and binary payloads."""

import sys


def _decode(data):
    return data.decode(getattr(sys.stdin, "encoding", None) or "utf-8",
                       getattr(sys.stdin, "errors", None) or "strict")


def preview_read_line() -> str:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.readline().rstrip("\r\n")
    return _decode(stream.readline()).rstrip("\r\n")


def b_preview_stdin_text() -> str:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    # read_input is UTF-8 data, even when the host console uses a code page.
    return stream.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def b_stdin_bytes() -> list[int]:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        raise OSError("read_bytes needs a binary standard input stream")
    return list(stream.read())
