# BRO - Windows Desktop Companion

## 1. Install
Python 3.12+ is required.

From this folder:
    python -m pip install -r requirements.txt

## 2. Run
    python bro.py

Place character stickers in `stickers\denim\` (`idle.png`, `warn.png`, `angry.png`, `happy\`, `water\`). A simple fallback character appears if no image is found.

## 3. Build EXE
    pyinstaller -noconsole -onefile -name Bro bro.py

Output:
    dist\Bro.exe
