"""Command-line entry point for Hic Svnt Nexus."""

from importlib.metadata import version


def main() -> None:
    """Display the Nexus application identity."""
    print(f"Hic Svnt Nexus {version('hic-svnt-nexus')}")
    print("Same body. New brain. My rules.")


if __name__ == "__main__":
    main()
