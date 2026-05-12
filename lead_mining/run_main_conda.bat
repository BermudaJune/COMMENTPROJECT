@echo off
setlocal

set "PY311=C:\Users\86155\miniconda3\envs\lead_mining_py311\python.exe"

if not exist "%PY311%" (
  echo [error] python not found: %PY311%
  exit /b 1
)

set "NO_PROXY=*"
set "no_proxy=*"
set "PYTHONPATH=src"

"%PY311%" src\main.py --config config\pipeline.mediacrawler.demo.yaml
