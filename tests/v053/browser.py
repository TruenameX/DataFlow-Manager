"""Managed installed analytical Browser/preview profile, no server bootstrap."""
import argparse,asyncio,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--profile',choices=['gp','vertica','starrocks','bridge'],required=True);p.add_argument('--preview',action='store_true');p.add_argument('--installed',action='store_true');args=p.parse_args()

async def after(h,resources,verifiers,*,profile):
    from preview import serve
    await serve(h,resources,verifiers,preview=args.preview,profile=profile)

async def main():
    if args.profile=='starrocks':
        from starrocks_cross import main
        await main(after=after)
    else:
        from cross_platform import main
        await main(args.profile,after=after)

if __name__=='__main__':asyncio.run(main())
