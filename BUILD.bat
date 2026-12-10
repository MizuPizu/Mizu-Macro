@echo off
cd /d "%~dp0"
py -m pip install pyinstaller dxcam opencv-python numpy pillow
if errorlevel 1 goto fail
py -m PyInstaller --noconfirm --clean --onedir --name "Mizu Macro" --icon app\mizu.ico --add-data "app;app" --paths app --hidden-import mizu --hidden-import engine --hidden-import verifier --hidden-import miku_engine --collect-all dxcam launcher.py
if errorlevel 1 goto fail
echo Built: dist\Mizu Macro\Mizu Macro.exe
pause
exit /b 0
:fail
pause
exit /b 1
