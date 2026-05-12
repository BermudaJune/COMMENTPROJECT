# Conda Quick Start (Python 3.11)

## 1. Create environment

```powershell
C:\Users\86155\miniconda3\Scripts\conda.exe create -y -n lead_mining_py311 python=3.11
```

## 2. Install dependencies

```powershell
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && set NO_PROXY=* && set no_proxy=* && cd /d d:\A实习A\CommentProject\lead_mining && python -m pip install -r requirements.txt"
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && set NO_PROXY=* && set no_proxy=* && python -m pip install redis~=4.6.0 aiofiles~=23.2.1 aiomysql==0.2.0 parsel==1.9.1 pyexecjs==1.5.1 pyhumps==3.8.0 aiosqlite==0.21.0 motor>=3.3.0 asyncmy>=0.2.10 xhshow>=0.1.9 httpx==0.28.1 tenacity==8.2.2 typer>=0.12.3 pydantic==2.5.2 python-dotenv==1.0.1 cryptography>=45.0.7 sqlalchemy>=2.0.43 pillow==12.1.0 fastapi==0.110.2 uvicorn==0.29.0 opencv-python"
cmd /c "call C:\Users\86155\miniconda3\condabin\conda.bat activate lead_mining_py311 && python -m playwright install chromium"
```

## 3. Run

```powershell
cd d:\A实习A\CommentProject\lead_mining
run_main_conda.bat
```

Web app:

```powershell
cd d:\A实习A\CommentProject\lead_mining
run_web_conda.bat
```

