@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
  rem Reads on the graphics card. If this step fails, the app reads with the processor.
  .venv\Scripts\python -m pip install --force-reinstall --no-deps onnxruntime-directml==1.23.0
)
.venv\Scripts\python -m droidtracker
pause
