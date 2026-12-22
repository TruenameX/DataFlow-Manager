"""Record only pytest case identifiers without parameters, captured logs or paths to temp sites."""
from collections import Counter
import json
from pathlib import Path
import pytest
import re
import sys

class Summary:
    def __init__(self):
        self.passed=Counter()
        self.failures=[]
        self.skipped=0

    def pytest_runtest_logreport(self,report):
        name=report.nodeid.split('[',1)[0]
        if report.failed:self.failures.append(name)
        elif report.skipped:self.skipped+=1
        elif report.when=='call':self.passed[name]+=1

if __name__=='__main__':
    summary=Summary()
    args=['-q','--ignore=tests/integration','--tb=no','--disable-warnings']
    code=pytest.main(args,plugins=[summary])
    Path('tests/v056/regression.json').write_text(json.dumps(dict(arguments=args,returncode=int(code),
        total=sum(summary.passed.values()),skipped=summary.skipped,failures=summary.failures,cases=summary.passed),indent=2)+'\n')
    sys.exit(code)
