@echo off
REM Build AutoWing.exe with PyInstaller. Run this on Windows, inside a venv
REM where requirements.txt has been installed and SolidWorks/pywin32 are set up.

pip install -r requirements.txt

pyinstaller --noconfirm --onefile --windowed ^
    --name AutoWing ^
    --collect-all matplotlib ^
    main.py

echo.
echo Build complete: dist\AutoWing.exe
pause
