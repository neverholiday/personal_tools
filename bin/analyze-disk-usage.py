#!/usr/bin/env python3
"""
Tool: analyze-disk-usage.py
Responsibility: Analyzes disk usage in the home directory, identifies common developer caches,
                offers cleanup, and lists the top 5 largest items for potential manual cleanup.

Usage:
    analyze-disk-usage.py            # Measure caches, prompt per cache, list top items
    analyze-disk-usage.py --dry-run  # Measure and show what would be cleaned, change nothing
    analyze-disk-usage.py --yes      # Clean every found cache without prompting
"""

import argparse
import os
import shutil
import subprocess
from dataclasses import dataclass

HOME = os.path.expanduser("~")


def home(*parts: str) -> str:
    return os.path.join(HOME, *parts)


@dataclass(frozen=True)
class Cache:
    """A developer cache: where it lives and how to clean it.

    If `commands` is empty, cleanup removes `paths` directly.
    """

    name: str
    paths: tuple[str, ...]
    commands: tuple[tuple[str, ...], ...] = ()
    note: str = ""


CACHES: list[Cache] = [
    Cache(
        "Go (build + module cache)",
        (home("Library", "Caches", "go-build"), home(".cache", "go-build"), home("go", "pkg", "mod")),
        (("go", "clean", "-cache"), ("go", "clean", "-modcache")),
    ),
    Cache(
        "Docker (system prune)",
        (home("Library", "Containers", "com.docker.docker"),),
        (("docker", "system", "prune", "-f"),),
        "Size is the whole Docker Desktop disk; prune frees only unused data. Docker must be running.",
    ),
    Cache("uv cache", (home(".cache", "uv"), home("Library", "Caches", "uv")), (("uv", "cache", "clean"),)),
    Cache("Gradle caches", (home(".gradle", "caches"),)),
    Cache(
        "Xcode simulators",
        (home("Library", "Developer", "CoreSimulator"),),
        (("xcrun", "simctl", "delete", "unavailable"),),
        "Only unavailable simulators are deleted.",
    ),
    Cache("Chrome cache", (home("Library", "Caches", "Google"),), (), "Quit Chrome first."),
    Cache("Bun cache", (home(".bun", "install", "cache"),)),
    Cache("Node.js (npm cache)", (home(".npm"),), (("npm", "cache", "clean", "--force"),)),
    Cache("Playwright browsers", (home("Library", "Caches", "ms-playwright"), home(".cache", "ms-playwright"))),
    Cache("Puppeteer browsers", (home(".cache", "puppeteer"),)),
    Cache("Homebrew cache", (home("Library", "Caches", "Homebrew"),), (("brew", "cleanup", "--prune=all", "-s"),)),
    Cache("goimports cache", (home("Library", "Caches", "goimports"),)),
    Cache("SwiftPM cache", (home("Library", "Caches", "org.swift.swiftpm"),)),
    Cache(
        "Python (pip cache)", (home("Library", "Caches", "pip"), home(".cache", "pip")), (("pip3", "cache", "purge"),)
    ),
    Cache(
        "Yarn cache",
        (home(".yarn", "berry", "cache"), home("Library", "Caches", "Yarn")),
        (("yarn", "cache", "clean"),),
    ),
    Cache("Cargo (Rust registry)", (home(".cargo", "registry"),)),
]


def get_size(path: str) -> int:
    """Returns the size of a file or directory in bytes."""
    if not os.path.lexists(path):
        return 0
    try:
        if os.path.isfile(path):
            return os.path.getsize(path)
        # du reports allocated blocks, which matches what cleanup actually frees.
        # check=False: du exits non-zero on unreadable entries but still prints a total.
        result = subprocess.run(
            ["du", "-sk", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", check=False
        )
        return int(result.stdout.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        return 0


def format_size(size: float) -> str:
    """Formats bytes into human-readable format."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} PB"


def free_space() -> int:
    return shutil.disk_usage(HOME).free


def describe_action(cache: Cache) -> str:
    if cache.commands:
        return "Runs: " + " && ".join(" ".join(cmd) for cmd in cache.commands)
    return "Removes: " + ", ".join(p for p in cache.paths if os.path.lexists(p))


def confirm(prompt: str) -> bool:
    """Asks a y/N question. No input (EOF) counts as no."""
    try:
        return input(prompt).strip().lower() == "y"
    except EOFError:
        print()
        return False


def missing_tool(cache: Cache) -> str | None:
    for cmd in cache.commands:
        if shutil.which(cmd[0]) is None:
            return cmd[0]
    return None


def clean(cache: Cache) -> None:
    """Cleans a cache with its official command, or by removing its paths."""
    try:
        if cache.commands:
            for cmd in cache.commands:
                print(f"  Running '{' '.join(cmd)}'...")
                subprocess.run(cmd, check=True)
            return
        for path in cache.paths:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
            else:
                continue
            print(f"  Removed: {path}")
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"  Error cleaning {cache.name}: {e}")


def measure_caches() -> list[tuple[Cache, int]]:
    """Returns found caches with their sizes, largest first."""
    found = [(cache, sum(get_size(p) for p in cache.paths)) for cache in CACHES]
    found = [(cache, size) for cache, size in found if size > 0]
    found.sort(key=lambda item: item[1], reverse=True)
    return found


def check_and_clean_caches(dry_run: bool, assume_yes: bool) -> None:
    """Shows sizes of common developer caches and offers cleanup."""
    print("\n--- Developer Cache Usage ---")
    found = measure_caches()
    if not found:
        print("No developer caches found.")
        return

    for cache, size in found:
        print(f"{format_size(size):>10}  {cache.name}")
    print(f"{format_size(sum(size for _, size in found)):>10}  Total (upper bound of reclaimable space)")

    print("\n--- Cache Cleanup ---")
    before = free_space()
    for cache, size in found:
        print(f"\n{cache.name} ({format_size(size)})")
        print(f"  {describe_action(cache)}")
        if cache.note:
            print(f"  Note: {cache.note}")

        tool = missing_tool(cache)
        if tool:
            print(f"  Skipped: '{tool}' is not installed.")
            continue
        if dry_run:
            continue
        if not assume_yes and not confirm("  Clean up? (y/N): "):
            continue
        clean(cache)

    if not dry_run:
        after = free_space()
        print(
            f"\nFree space: {format_size(before)} -> {format_size(after)} (freed {format_size(max(after - before, 0))})"
        )


def list_top_items() -> None:
    """Lists the top 5 largest items in the home directory."""
    print(f"\n--- Top 5 Largest Items in {HOME} ---")
    # -d 1 for max-depth 1. check=False: du exits non-zero if some directories are inaccessible.
    result = subprocess.run(
        ["du", "-k", "-d", "1", HOME], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", check=False
    )

    items = []
    for line in result.stdout.strip().split("\n"):
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        try:
            items.append((int(parts[0]) * 1024, parts[1]))
        except ValueError:
            continue

    # Skip the home directory itself, which is always the largest.
    items = [item for item in items if os.path.abspath(item[1]) != os.path.abspath(HOME)]
    items.sort(key=lambda item: item[0], reverse=True)
    for size, path in items[:5]:
        print(f"{format_size(size):>10}  {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze disk usage and clean developer caches.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="show what would be cleaned without changing anything")
    mode.add_argument("-y", "--yes", action="store_true", help="clean every found cache without prompting")
    args = parser.parse_args()

    print("Disk Usage Analysis & Cleanup Tool")
    print("===================================")
    print(f"Free space: {format_size(free_space())}")

    check_and_clean_caches(dry_run=args.dry_run, assume_yes=args.yes)
    list_top_items()

    print("\nNote: Please review the top items above and handle them manually if needed.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nAborted.")
        raise SystemExit(130) from None
