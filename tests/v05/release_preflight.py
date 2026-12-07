"""Addressed v0.5.0 release verification, separate from accepted evidence."""
import asyncio
from live_support import Harness,require
from scenarios import INPUT,all_nodes
async def main():
    h=Harness('release-preflight')
    try:
        await h.start()
        left=h.fixture(h.pg14,INPUT);right=h.fixture(h.pg18,INPUT)
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'],write=True)
        result=await h.run(all_nodes(left['bindings']['a'],right['bindings']['b'],target['bindings']['result']))
        require(result['state']=='SUCCEEDED','RELEASE_RUN')
        require(h.rows(target,'SELECT category,total,n FROM etl.result ORDER BY category')==[('x',16,4),('y',12,2)],'RELEASE_EXACT_VALUES')
        h.passed('synthetic_cross_source_all13_exact_values',expected=[['x',16,4],['y',12,2]],owner_ui_acceptance_claimed=False)
    finally:await h.close()
    print('PASS release synthetic ETL / exact values / cleanup')
if __name__=='__main__':asyncio.run(main())
