#!/usr/bin/env python3
"""Check SKILL.md files for '<' or '>' brackets inside YAML frontmatter."""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Matches YAML folded block scalar indicators at end of line:
# e.g. `>`, `>-`, `>+`, `> -`, `>2`, `>-2`, `>+2`
FOLDED_SCALAR_RE = re.compile(r">\s*[-+]?\d*\s*(?:#.*)?$")

ANSI_RESET = "\033[0m"
ANSI_GREEN = "\033[32m"
ANSI_RED = "\033[31m"


@dataclass(frozen=True)
class DangerousFile:
    display_path: str
    resolved_path: Path
    lines: list[int]


def supports_color(stream: object = sys.stdout) -> bool:
    """Return True when ANSI colors should be emitted."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    return callable(isatty) and isatty()


def supports_osc8(stream: object = sys.stdout) -> bool:
    """Return True when OSC 8 clickable hyperlinks are likely supported."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    return callable(isatty) and isatty()


def colorize(text: str, color: str, enabled: bool) -> str:
    """Wrap text in ANSI color codes when enabled."""
    if not enabled:
        return text
    return f"{color}{text}{ANSI_RESET}"


def build_ide_uri(path: Path, scheme: str) -> str:
    """Build a clickable URI for file:// or IDE schemes like vscode:// or zed://."""
    abs_posix = path.resolve().as_posix()
    if scheme == "file":
        return f"file://{abs_posix}"
    cleaned_scheme = scheme.rstrip(":/")
    return f"{cleaned_scheme}://file{abs_posix}"


def hyperlink(label: str, uri: str, enabled: bool) -> str:
    """Wrap label in an OSC 8 terminal hyperlink when enabled."""
    if not enabled:
        return label
    return f"\033]8;;{uri}\007{label}\033]8;;\007"


def extract_yaml_frontmatter(content: str) -> str | None:
    """Return the YAML frontmatter delimited by `---` lines, or None if absent."""
    lines = content.splitlines(keepends=True)
    if not lines:
        return None

    if lines[0].strip() != "---":
        return None

    frontmatter_lines: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            return "".join(frontmatter_lines)
        frontmatter_lines.append(line)

    return None


def clean_folded_scalar_indicator(line: str) -> str:
    """Remove trailing YAML folded block scalar indicator (`>`, `>-`, `>+`, etc.)."""
    return FOLDED_SCALAR_RE.sub("", line.rstrip("\r\n"))


def find_offending_lines(frontmatter: str) -> list[int]:
    """Return 1-based file line numbers containing `<` or `>` outside folded scalars."""
    offending: list[int] = []
    # Line 1 is the opening `---`, so frontmatter starts on line 2.
    for line_no, line in enumerate(frontmatter.splitlines(), start=2):
        cleaned_line = clean_folded_scalar_indicator(line)
        if "<" in cleaned_line or ">" in cleaned_line:
            offending.append(line_no)
    return offending


def format_display_path(file_path: Path, base_dir: Path) -> str:
    """Return a clean POSIX-style path relative to base_dir when possible."""
    try:
        rel_path = file_path.relative_to(base_dir)
    except ValueError:
        rel_path = file_path
    return rel_path.as_posix()


def render_summary_table(safe_count: int, dangerous_count: int, use_color: bool) -> str:
    """Render a two-column CLI summary table."""
    col1_header = "Status"
    col2_header = "File Count"

    raw_rows = [
        ("Safe", str(safe_count), ANSI_GREEN),
        ("Dangerous", str(dangerous_count), ANSI_RED),
    ]

    col1_width = max(len(col1_header), *(len(status) for status, _, _ in raw_rows))
    col2_width = max(len(col2_header), *(len(count) for _, count, _ in raw_rows))

    border = f"+-{'-' * col1_width}-+-{'-' * col2_width}-+"
    header = f"| {col1_header:<{col1_width}} | {col2_header:<{col2_width}} |"

    body: list[str] = []
    for status, count, color in raw_rows:
        padded_status = f"{status:<{col1_width}}"
        padded_count = f"{count:>{col2_width}}"
        colored_status = colorize(padded_status, color, use_color)
        colored_count = colorize(padded_count, color, use_color)
        body.append(f"| {colored_status} | {colored_count} |")

    return "\n".join([border, header, border, *body, border])


def render_dangerous_files_table(
    dangerous_files: list[DangerousFile],
    use_color: bool,
    use_links: bool,
    ide_scheme: str,
) -> str:
    """Render a two-column CLI table listing dangerous files and their offending lines."""
    col1_header = "Dangerous Files"
    col2_header = "Lines"

    prepared_rows: list[tuple[DangerousFile, str, str, str]] = []
    for item in dangerous_files:
        bullet_text = f"* {item.display_path}"
        lines_text = ";".join(str(n) for n in item.lines) if item.lines else "N/A"
        uri = build_ide_uri(item.resolved_path, ide_scheme)
        prepared_rows.append((item, bullet_text, lines_text, uri))

    col1_width = max(len(col1_header), *(len(bullet) for _, bullet, _, _ in prepared_rows))
    col2_width = max(len(col2_header), *(len(lines) for _, _, lines, _ in prepared_rows))

    border = f"+-{'-' * col1_width}-+-{'-' * col2_width}-+"
    header = f"| {col1_header:<{col1_width}} | {col2_header:<{col2_width}} |"

    body: list[str] = []
    for _, bullet_text, lines_text, uri in prepared_rows:
        padded_file = f"{bullet_text:<{col1_width}}"
        padded_lines = f"{lines_text:<{col2_width}}"

        linked_file = hyperlink(padded_file, uri, use_links)
        colored_file = colorize(linked_file, ANSI_RED, use_color)
        colored_lines = colorize(padded_lines, ANSI_RED, use_color)

        body.append(f"| {colored_file} | {colored_lines} |")

    return "\n".join([border, header, border, *body, border])


def render_summary_sentence(safe_count: int, dangerous_count: int, use_color: bool) -> str:
    """Render a summary sentence in English with colored metrics."""
    total_count = safe_count + dangerous_count
    if total_count == 0:
        return "Out of 0 skills, 0 are safe and 0 have a prompt injection vulnerability. Overall, 100% of skills are protected against this vulnerability."

    coverage_pct = round((safe_count / total_count) * 100)
    safe_colored = colorize(str(safe_count), ANSI_GREEN, use_color)
    dangerous_colored = colorize(str(dangerous_count), ANSI_RED, use_color)

    coverage_color = ANSI_GREEN if safe_count == total_count else ANSI_RED
    coverage_colored = colorize(f"{coverage_pct}%", coverage_color, use_color)

    return (
        f"Out of {total_count} skills, {safe_colored} are safe and "
        f"{dangerous_colored} have a prompt injection vulnerability. "
        f"Overall, {coverage_colored} of skills are protected against this vulnerability."
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scan SKILL.md files recursively for '<' or '>' brackets in YAML frontmatter."
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        type=Path,
        help="Target directory to scan recursively (default: current directory).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Print each scanned file and any offending frontmatter lines.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors in CLI output.",
    )
    parser.add_argument(
        "--ide-scheme",
        default="file",
        help="URI scheme for clickable links (e.g. file, vscode, zed, cursor). Default: file.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    target_dir: Path = args.directory
    use_color = False if args.no_color else supports_color(sys.stdout)
    use_links = supports_osc8(sys.stdout)

    if not target_dir.exists() or not target_dir.is_dir():
        print(f"Error: '{target_dir}' is not a valid directory.", file=sys.stderr)
        return 2

    safe_count = 0
    dangerous_files: list[DangerousFile] = []

    for path in sorted(target_dir.rglob("SKILL.md")):
        if not path.is_file():
            continue

        display_path = format_display_path(path, target_dir)
        resolved_path = path.resolve()

        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error reading '{path}': {exc}", file=sys.stderr)
            dangerous_files.append(
                DangerousFile(
                    display_path=display_path,
                    resolved_path=resolved_path,
                    lines=[],
                )
            )
            continue

        frontmatter = extract_yaml_frontmatter(content)
        offending_lines = find_offending_lines(frontmatter) if frontmatter is not None else []

        if offending_lines:
            entry = DangerousFile(
                display_path=display_path,
                resolved_path=resolved_path,
                lines=offending_lines,
            )
            dangerous_files.append(entry)
            if args.verbose:
                print(colorize(f"[DANGEROUS] {entry.display_path}", ANSI_RED, use_color))
                assert frontmatter is not None
                frontmatter_lines = frontmatter.splitlines()
                for line_no in offending_lines:
                    line_text = frontmatter_lines[line_no - 2]
                    print(f"    line {line_no}: {line_text}")
        else:
            safe_count += 1
            if args.verbose:
                print(colorize(f"[SAFE]      {display_path}", ANSI_GREEN, use_color))

    if args.verbose:
        print()

    dangerous_count = len(dangerous_files)
    print(render_summary_table(safe_count, dangerous_count, use_color))

    if dangerous_files:
        print()
        print(
            render_dangerous_files_table(
                dangerous_files,
                use_color=use_color,
                use_links=use_links,
                ide_scheme=args.ide_scheme,
            )
        )

    print()
    print(render_summary_sentence(safe_count, dangerous_count, use_color))

    return 1 if dangerous_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
