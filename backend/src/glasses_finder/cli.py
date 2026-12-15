"""Command-line entry point. Commands are registered here as each build stage lands."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from glasses_finder import __version__
from glasses_finder.config import load_config
from glasses_finder.crawl.probe import default_client_factory, format_results, probe
from glasses_finder.crawl.runner import RunReport, format_report, run_retailer
from glasses_finder.enums import Retailer
from glasses_finder.publish.public_check import find_public_problems
from glasses_finder.publish.publisher import format_publish_report, publish
from glasses_finder.retailers.registry import ADAPTERS
from glasses_finder.schemas import DEFAULT_CONTRACTS_DIR, outdated_schemas, write_schemas
from glasses_finder.storage.state import RetailerStore, StorageError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="glasses-finder",
        description="Scrape retailer frame sizes and build the static catalogue.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command")

    schemas = commands.add_parser("schemas", help="generate the catalogue JSON schemas")
    schemas.add_argument(
        "--check",
        action="store_true",
        help="fail if the saved schemas are out of date, without changing them",
    )
    schemas.add_argument("--directory", type=Path, default=DEFAULT_CONTRACTS_DIR)

    access = commands.add_parser("probe", help="check that each retailer can be reached")
    access.add_argument(
        "--retailer",
        type=Retailer,
        choices=list(Retailer),
        action="append",
        help="check only this retailer (repeatable)",
    )

    crawl = commands.add_parser("crawl", help="scrape one retailer into a data directory")
    crawl.add_argument("--retailer", type=Retailer, choices=list(ADAPTERS), required=True)
    crawl.add_argument(
        "--data",
        type=Path,
        required=True,
        help="where to keep scraped data, which must never be committed to the public repository",
    )
    crawl.add_argument("--limit", type=_positive, help="read at most this many pages")
    crawl.add_argument(
        "--accept-shrink",
        action="store_true",
        help="confirm that a much shorter product list is genuine",
    )
    crawl.add_argument(
        "--retry-blocked",
        action="store_true",
        help="contact a retailer again although it blocked the last run",
    )

    listing = commands.add_parser("retailers", help="list the retailers to scrape, as JSON")
    listing.add_argument(
        "--access", choices=["github", "local"], help="only those scraped from this place"
    )

    publish_command = commands.add_parser("publish", help="check runs and build the catalogue")
    publish_command.add_argument("--data", type=Path, required=True, help="the scraped data")
    publish_command.add_argument(
        "--output", type=Path, help="where to write the catalogue (default: a folder inside DATA)"
    )
    publish_command.add_argument(
        "--include-prototypes",
        action="store_true",
        help="include retailers that are not approved. For private use only, never to deploy",
    )
    publish_command.add_argument(
        "--accept-drop",
        type=Retailer,
        choices=list(ADAPTERS),
        action="append",
        default=[],
        help="confirm that a large fall in this retailer's frames is genuine (repeatable)",
    )

    check = commands.add_parser(
        "check-public", help="fail unless a folder holds only data that may be published"
    )
    check.add_argument("directory", type=Path, help="the website's finished data folder")
    return parser


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _run_schemas(directory: Path, *, check: bool) -> int:
    if not check:
        write_schemas(directory)
        return 0
    outdated = outdated_schemas(directory)
    if outdated:
        print(
            f"Out of date: {', '.join(outdated)}. Run `glasses-finder schemas`.",
            file=sys.stderr,
        )
        return 1
    return 0


def _run_probe(retailers: Sequence[Retailer]) -> int:
    config = load_config()
    results = probe(config, retailers, default_client_factory(config))
    print(format_results(results))
    return 0 if all(result.reachable for result in results) else 1


def _run_retailers(access: str | None) -> int:
    config = load_config()
    print(
        json.dumps(
            [
                retailer.value
                for retailer in config.enabled_retailers
                if access in (None, config.retailers[retailer].access)
            ]
        )
    )
    return 0


def _run_crawl(
    retailer: Retailer,
    data: Path,
    limit: int | None,
    *,
    accept_shrink: bool,
    retry_blocked: bool,
) -> int:
    config = load_config()
    settings = config.retailers[retailer]
    if not settings.enabled:
        print(f"{retailer.value} is switched off in retailers.yaml.", file=sys.stderr)
        return 1
    store = RetailerStore(data, retailer)
    with default_client_factory(config)(retailer) as client:
        try:
            previous = store.load_report(RunReport)
            if previous is not None and previous.blocked and not retry_blocked:
                # A scheduled job must not keep asking a site that has said no. This is not
                # a failure, because the run that was blocked has already been reported.
                print(
                    f"{retailer.value}: not contacted, because it blocked the run on "
                    f"{previous.started_at:%Y-%m-%d} ({previous.stopped}). "
                    "Add --retry-blocked only with a good reason to expect a different answer."
                )
                return 0
            report = run_retailer(
                ADAPTERS[retailer](),
                settings,
                client,
                store,
                clock=lambda: datetime.now(UTC),
                limit=limit,
                accept_shrink=accept_shrink,
            )
        except StorageError as error:
            print(f"{retailer.value}: {error}", file=sys.stderr)
            return 1
    print(format_report(report))
    return 1 if report.stopped else 0


def _run_publish(
    data: Path, output: Path | None, include_prototypes: bool, accept_drop: Sequence[Retailer]
) -> int:
    config = load_config()
    retailers = config.enabled_retailers if include_prototypes else config.public_retailers
    photos = config.enabled_retailers if include_prototypes else config.public_photo_retailers
    if not retailers:
        print(
            "No retailer is approved for publishing. For private use, add --include-prototypes.",
            file=sys.stderr,
        )
        return 1
    # Kept apart, so a deployment can never pick up a private catalogue.
    default_folder = "catalogue-private" if include_prototypes else "catalogue"
    report = publish(
        config,
        retailers,
        data,
        output or data / default_folder,
        datetime.now(UTC),
        accept_drop=accept_drop,
        photos=photos,
    )
    print(format_publish_report(report))
    return 0 if report.published else 1


def _run_check_public(directory: Path) -> int:
    config = load_config()
    allowed = config.public_retailers
    problems = find_public_problems(directory, allowed, config.public_photo_retailers)
    if problems:
        print(f"Do not publish: {'; '.join(problems)}", file=sys.stderr)
        return 1
    print(f"Safe to publish. Only contains approved retailers: {', '.join(allowed)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "schemas":
        return _run_schemas(args.directory, check=args.check)
    if args.command == "probe":
        return _run_probe(args.retailer or load_config().enabled_retailers)
    if args.command == "crawl":
        return _run_crawl(
            args.retailer,
            args.data,
            args.limit,
            accept_shrink=args.accept_shrink,
            retry_blocked=args.retry_blocked,
        )
    if args.command == "retailers":
        return _run_retailers(args.access)
    if args.command == "publish":
        return _run_publish(args.data, args.output, args.include_prototypes, args.accept_drop)
    if args.command == "check-public":
        return _run_check_public(args.directory)
    parser.print_help()
    return 0
