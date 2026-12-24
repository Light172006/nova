"""Compatibility entry point for Nova's voice mode."""

from nova.__main__ import main as run_nova


def main() -> None:
    run_nova(voice_default=True)


if __name__ == "__main__":
    main()
