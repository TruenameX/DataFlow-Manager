set -eu
export UV_CACHE_DIR="$PWD/.uv-cache"
.venv/bin/python scripts/verify_release.py
uv venv --allow-existing --python .venv/bin/python .release_install_verify/v054env
uv export --frozen --all-extras --no-dev --no-emit-project -o .release_install_verify/v054-requirements.txt >/dev/null
uv pip install --python .release_install_verify/v054env/bin/python --reinstall-package dataflow-manager -r .release_install_verify/v054-requirements.txt dist/dataflow_manager-0.5.4.dev0-py3-none-any.whl
.release_install_verify/v054env/bin/python -I -c 'import dataflow_manager.main as m;assert ".release_install_verify/v054env/" in m.__file__ and m.app.version=="0.5.4.dev0"'
