"""Reuse v05 owned fixtures while keeping v051 evidence separate."""
import json
from live_support import Harness as PreviousHarness,ROOT


class Harness(PreviousHarness):
    def save(self):
        self.report['source_ids']=[str(v) for v in self.source_ids]
        self.report['pipeline_ids']=[str(v) for v in self.pipeline_ids]
        self.report['run_ids']=[str(v) for v in self.run_ids]
        self.report['fixtures']=[{'server_run':f['stand'].state['run_id'],'version':f['stand'].version,
            'database':f['database'],'role':f['role'],'database_exists':f['db_created'],'role_exists':f['role_created']} for f in self.fixtures]
        (ROOT/'tests/v052'/(self.name+'-results.json')).write_text(json.dumps(self.report,indent=2)+'\n')
