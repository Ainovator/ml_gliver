from pathlib import Path
import os
import sys
import nbformat
from nbclient import NotebookClient

root = Path(__file__).resolve().parents[1]
for key, directory in {'IPYTHONDIR': '.cache/ipython', 'JUPYTER_RUNTIME_DIR': '.cache/jupyter_runtime',
                       'JUPYTER_CONFIG_DIR': '.jupyter', 'MPLCONFIGDIR': '.cache/matplotlib'}.items():
    location = root / directory
    location.mkdir(parents=True, exist_ok=True)
    os.environ[key] = str(location)
path = root / 'notebooks' / (sys.argv[1] if len(sys.argv) > 1 else '01_explore_products.ipynb')
nb = nbformat.read(path, as_version=4)
nbformat.validate(nb)
NotebookClient(nb, timeout=120, kernel_name='fabric', resources={'metadata': {'path': str(path.parent)}}).execute()
nbformat.write(nb, path)
print('Executed code cells:', sum(c.cell_type == 'code' for c in nb.cells))
print('Saved executed notebook:', path.name)
