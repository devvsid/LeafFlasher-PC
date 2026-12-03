"""Download and extract Android SDK Platform-Tools r34.0.5 into ./platform-tools."""

import io
import os
import sys
import urllib.request
import zipfile

PLATFORM_TOOLS_VERSION = "34.0.5"


def _platform_tools_url() -> str:
    if sys.platform.startswith("linux"):
        suffix = "linux"
    elif sys.platform == "darwin":
        suffix = "darwin"
    elif os.name == "nt":
        suffix = "windows"
    else:
        raise RuntimeError(f"Unsupported platform: {sys.platform}")
    return f"https://dl.google.com/android/repository/platform-tools_r{PLATFORM_TOOLS_VERSION}-{suffix}.zip"


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target = os.path.join(root, "platform-tools")
    exe = ".exe" if os.name == "nt" else ""
    fastboot_path = os.path.join(target, f"fastboot{exe}")
    if os.path.isfile(fastboot_path):
        print(f"platform-tools already present at: {target}")
        return 0

    url = _platform_tools_url()
    print(f"Downloading {url} ...")
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = resp.read()

    print(f"Downloaded {len(data) / (1024 * 1024):.1f} MB, extracting...")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        zf.extractall(root)

    if os.name != "nt":
        for name in os.listdir(target):
            path = os.path.join(target, name)
            if os.path.isfile(path):
                os.chmod(path, os.stat(path).st_mode | 0o755)

    if not os.path.isfile(fastboot_path):
        print(f"Error: {os.path.basename(fastboot_path)} not found after extraction", file=sys.stderr)
        return 1

    print(f"Ready: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
