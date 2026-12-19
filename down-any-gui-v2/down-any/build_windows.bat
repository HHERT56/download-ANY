@echo off
setlocal
echo === Building standalone single-file "down any.exe" ===
python -m pip install --upgrade pyinstaller

if exist "tools" (
  echo Bundling local tools\ folder inside the single EXE...
  pyinstaller --onefile --windowed --name "down any" --add-data "tools;tools" down_any.py
) else (
  echo Building single EXE with automatic winget tool bootstrapper on first launch...
  pyinstaller --onefile --windowed --name "down any" down_any.py
)

echo.
echo Done! Single executable created at: dist\down any.exe
pause
