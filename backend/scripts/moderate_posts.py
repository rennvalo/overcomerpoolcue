#!/usr/bin/env python3
"""
Run the auto-moderator over articles already in the database.

By default this is a dry run: it only reports which published posts fail.
With --apply, failing posts are unpublished (is_published = false); nothing
is deleted, and a post can be published again by flipping that flag back.

Usage:
    python scripts/moderate_posts.py                 # rule checks only, report
    python scripts/moderate_posts.py --llm           # rule checks + LLM review, report
    python scripts/moderate_posts.py --llm --apply   # ...and unpublish failures
    python scripts/moderate_posts.py --id 42 --llm   # check one post
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).parent.parent))
import moderator  # noqa: E402
from db import async_session_maker  # noqa: E402
from models import BlogPost  # noqa: E402


async def main_async(args) -> int:
    async with async_session_maker() as db:
        query = select(BlogPost).where(BlogPost.is_published.is_(True)).order_by(BlogPost.id)
        if args.id:
            query = select(BlogPost).where(BlogPost.id == args.id)
        posts = (await db.execute(query)).scalars().all()

        failed = 0
        for post in posts:
            verdict = await moderator.moderate_article(
                post.title, post.body, post.meta_description or "", use_llm=args.llm
            )
            print(f"[{post.id}] {post.title[:70]}\n      {verdict.summary()}")
            if not verdict.approved:
                failed += 1
                if args.apply:
                    post.is_published = False

        if args.apply and failed:
            await db.commit()
            print(f"\nUnpublished {failed} post(s).")
        else:
            print(f"\n{failed} of {len(posts)} post(s) failed."
                  + ("" if args.apply else " Dry run: nothing changed."))
    return 0


def main():
    parser = argparse.ArgumentParser(description="Moderate existing blog posts")
    parser.add_argument("--llm", action="store_true", help="Also run the LLM review")
    parser.add_argument("--apply", action="store_true", help="Unpublish posts that fail")
    parser.add_argument("--id", type=int, help="Only check this post ID")
    sys.exit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()
