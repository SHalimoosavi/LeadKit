#!/usr/bin/env python3
"""Fail CI when tracked text files contain high-confidence credentials."""
from leadkit.secret_guard import scan_tracked_files


def main() -> int:
    findings = scan_tracked_files()
    if findings:
        for path, label in findings:
            print("Possible {} in {}".format(label, path))
        print("Secret scan failed; rotate exposed credentials and remove them from history.")
        return 1
    print("Secret scan passed: no high-confidence credentials in tracked text files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
