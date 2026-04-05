import argparse
import logging
import sys

from db import init_db, reset_db
from scrapper.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(description="Joseph Perrier Winery Scraper")
    parser.add_argument("--reset", action="store_true",
                        help="Drop and recreate all tables before scraping")
    parser.add_argument("--discover-only", action="store_true",
                        help="Only discover URLs, don't fetch or parse")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Enable debug logging")
    args = parser.parse_args()

    # Configure logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
        ],
    )

    if args.reset:
        logging.info("Resetting database...")
        reset_db()

    run_pipeline(discover_only=args.discover_only)


if __name__ == "__main__":
    main()
