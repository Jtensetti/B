"""Optional restart offsets for parallel extraction of standard DEFLATE streams."""
import shutil
import zlib

BLOCK = 1024 * 1024


class _RestartCompressor:
    def __init__(self, encoder, size):
        self.encoder = encoder
        self.remaining = size
        self.compressed = 0
        self.offsets = []

    def compress(self, data):
        block = self.encoder.compress(data)
        self.remaining -= len(data)
        if self.remaining:
            # End the current dictionary at a byte boundary. Ordinary DEFLATE
            # readers consume the next block of the same stream transparently.
            block += self.encoder.flush(zlib.Z_FULL_FLUSH)
            self.compressed += len(block)
            self.offsets.append(self.compressed)
        return block

    def flush(self):
        return self.encoder.flush()


def copy_blob(source, sink, size):
    encoder = getattr(sink, '_compressor', None)
    if size < 2 * BLOCK or not isinstance(encoder, type(zlib.compressobj())):
        shutil.copyfileobj(source, sink, BLOCK)
        return []
    # ZipFile still owns CRC, sizes, headers and the standard final marker.
    # Alternative ZIP writers with no replaceable zlib encoder use ordinary DEFLATE.
    restart = _RestartCompressor(encoder, size)
    try:
        sink._compressor = restart
    except (AttributeError, TypeError):
        shutil.copyfileobj(source, sink, BLOCK)
        return []
    while part := source.read(BLOCK):
        sink.write(part)
    return restart.offsets
