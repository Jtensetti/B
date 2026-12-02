"""The registered writer and ZIP method for each delivery."""
from enum import Enum


class Profile(Enum):
    PORTABLE = (None, None)
    DEFLATE = ("compact", 8)
    ZSTD = ("zstd-small-window", 93)

    @property
    def storage(self):
        return self.value[0]

    @property
    def method(self):
        return self.value[1]


PROFILES = {
    "pure": Profile.PORTABLE,
    "numpy": Profile.ZSTD,
    "scipy": Profile.ZSTD,
    "pandas": Profile.ZSTD,
    "npm": Profile.DEFLATE,
    "go": Profile.ZSTD,
    "rust": Profile.ZSTD,
    "dotnet": Profile.ZSTD,
    "dynamic": Profile.ZSTD,
}
