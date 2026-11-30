"""Preview or apply the exported configuration to a stopped destination site."""

from site_config import main

if __name__ == "__main__":
    raise SystemExit(main(importing=True))
