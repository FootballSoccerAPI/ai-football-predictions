"""Arrow-key menus, when the terminal allows it.

Falls back to a numbered list whenever raw mode is not available — piped
output, a dumb terminal, Windows without a tty, or anything that raises on
the way in. The fallback is not a lesser path to be embarrassed about: a
script being run from cron should print a list and read a line, not try to
take over the screen.
"""

from __future__ import annotations

import sys
from typing import List, Optional, Sequence, Tuple

RESET = "\033[0m"
BOLD = "\033[1m"
GREEN = "\033[38;5;42m"
GREY = "\033[38;5;245m"


def _can_raw() -> bool:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return False
    try:
        import termios  # noqa: F401
        import tty      # noqa: F401
    except ImportError:
        return False
    return True


def _read_key() -> str:
    """One keypress, including the arrows.

    An arrow arrives as three bytes — escape, bracket, letter — so the escape
    has to be followed rather than treated as a cancel.
    """
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)

    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)

        if ch == "\x1b":
            nxt = sys.stdin.read(2)
            return {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}.get(nxt, "esc")

        if ch in ("\r", "\n"):
            return "enter"
        if ch == "\x03":
            return "quit"
        if ch in ("\x7f", "\b"):
            return "back"

        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def select(title: str, options: Sequence[Tuple[str, str]],
           hint: str = "↑↓ to move · enter to choose · q to quit") -> Optional[str]:
    """Pick one. Returns the option's key, or None if abandoned.

    Typing a letter jumps to the next option starting with it, which matters
    once a list is longer than a screen.
    """
    if not options:
        return None

    if not _can_raw():
        return _numbered(title, options)

    i = 0
    drawn = 0

    while True:
        if drawn:
            sys.stdout.write(f"\033[{drawn}A")

        lines = [f"\n  {BOLD}{title}{RESET}\n"]

        for n, (_, label) in enumerate(options):
            if n == i:
                lines.append(f"  {GREEN}▸ {label}{RESET}\033[K")
            else:
                lines.append(f"    {GREY}{label}{RESET}\033[K")

        lines.append(f"\n  {GREY}{hint}{RESET}\033[K")

        out = "\n".join(lines)
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
        drawn = out.count("\n") + 1

        try:
            key = _read_key()
        except Exception:
            # Any trouble with raw mode and we drop to the list rather than
            # leaving somebody with a half-drawn menu and no way out.
            return _numbered(title, options)

        if key == "up":
            i = (i - 1) % len(options)
        elif key == "down":
            i = (i + 1) % len(options)
        elif key == "enter":
            print()
            return options[i][0]
        elif key in ("quit", "esc", "q"):
            print()
            return None
        elif len(key) == 1 and key.isalnum():
            # Jump to the next option beginning with that character.
            for step in range(1, len(options) + 1):
                n = (i + step) % len(options)
                if options[n][1].lower().lstrip("▸ ").startswith(key.lower()):
                    i = n
                    break


def _numbered(title: str, options: Sequence[Tuple[str, str]]) -> Optional[str]:
    """The fallback, and a perfectly good way to choose something."""
    print(f"\n  {title}")
    print("  " + "-" * 60)

    for n, (_, label) in enumerate(options, 1):
        print(f"    {n}. {label}")

    while True:
        try:
            got = input("\n  Choose [1]: ").strip() or "1"
        except (EOFError, KeyboardInterrupt):
            print()
            return None

        if got.lower() in ("q", "quit"):
            return None
        if got.isdigit() and 1 <= int(got) <= len(options):
            return options[int(got) - 1][0]

        print("  Not one of those.")
