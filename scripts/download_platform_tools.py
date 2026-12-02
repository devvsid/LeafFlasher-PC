"""Download and extract Android SDK Platform-Tools r34.0.5 into ./platform-tools."""

import io
import os
import sys
import urllib.request
import zipfile

PLATFORM_TOOLS_URL = (
    "https://dl.google.com/android/repository/platform-tools_r34.0.5-windows.zip"
)


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target = os.path.join(root, "platform-tools")
    fastboot_path = os.path.join(target, "fastboot.exe")
    if os.path.isfile(fastboot_path):
        print(f"platform-tools already present at: {target}")
        return 0

    print(f"Downloading {PLATFORM_TOOLS_URL} ...")
    with urllib.request.urlopen(PLATFORM_TOOLS_URL, timeout=60) as resp:
        data = resp.read()

    print(f"Downloaded {len(data) / (1024 * 1024):.1f} MB, extracting...")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        zf.extractall(root)

    if not os.path.isfile(fastboot_path):
        print("Error: fastboot.exe not found after extraction", file=sys.stderr)
        return 1

    print(f"Ready: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
