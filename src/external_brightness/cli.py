"""Command-line entry point for external monitor brightness control."""

from .core import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
