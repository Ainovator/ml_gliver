@echo off
cd /d "%~dp0"
set "JUPYTER_CONFIG_DIR=%~dp0.jupyter"
set "JUPYTER_RUNTIME_DIR=%~dp0.cache\jupyter_runtime"
set "IPYTHONDIR=%~dp0.cache\ipython"
set "MPLCONFIGDIR=%~dp0.cache\matplotlib"
"%~dp0.venv\Scripts\python.exe" -m jupyterlab "notebooks/02_clean_francuz_upholstery.ipynb" --ServerApp.ip=127.0.0.1
if errorlevel 1 pause
