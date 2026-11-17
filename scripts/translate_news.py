#!/usr/bin/env python3
"""Finite offline cache population; stdout contains no original article texts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.translation_cache import populate_translations


def main(argv=None):
    parser = argparse.ArgumentParser(description='Populate offline bilingual news cache without altering source news')
    parser.add_argument('--limit', type=int, default=500, help='Maximum work articles, 1–500 (source scan is also capped at 500)')
    parser.add_argument('--after-id', type=int, default=0, help='Only consider processed source articles whose ID exceeds this value')
    parser.add_argument('--budget-seconds', type=float, default=0, help='Check deadline between articles; 0 means no deadline')
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.limit <= 500 or args.after_id < 0:
            raise ValueError
        result = populate_translations(args.limit, after_id=args.after_id,
                                       budget_seconds=args.budget_seconds or None)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 1 if result['failed'] else 0
    except ValueError:
        print('Invalid limits: limit must be 1–500, after-id nonnegative, and budget-seconds finite/nonnegative.', file=sys.stderr)
        return 2
    except Exception:
        print('Translation cache job failed; check server-side database configuration and installed offline model artifacts. No credentials or news text are logged.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
