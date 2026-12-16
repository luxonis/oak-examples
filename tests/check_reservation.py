"""Fail unless a testbed matching the HIL query is already reserved under the given name.

hil_runner reserves a new testbed when the named reservation is gone. Run this first
so a caller-provided reservation is never silently replaced. Unknown HIL options are
ignored, so the same option string as for hil_runner can be passed.
"""

import argparse
import logging
import sys

from hil_framework.lib_testbed.utils.ConfigFinder import ConfigFinder
from hil_framework.lib_testbed.utils.Reservation import Reservation

logger = logging.getLogger(__name__)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--reservation-name", required=True)
    parser.add_argument("--models", "-m", nargs="*")
    parser.add_argument("--capabilities", nargs="*")
    parser.add_argument("--server_os", "-os")
    parser.add_argument("--scope", "-s")
    args, _ = parser.parse_known_args()

    finder = ConfigFinder(
        models=args.models,
        capabilities=args.capabilities,
        server_os=args.server_os,
        scope=args.scope,
        reservation_name=args.reservation_name,
    )
    for config in finder.search_for_config():
        if Reservation(config, args.reservation_name).is_reserved_by_me():
            logger.info(
                f"Reservation {args.reservation_name!r} holds testbed {config.name}"
            )
            return 0

    logger.error(
        f"No testbed matching models={args.models} os={args.server_os or 'linux'} "
        f"is reserved as {args.reservation_name!r}"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
