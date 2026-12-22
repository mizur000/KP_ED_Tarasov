"""Проверка среды и первый запуск из распакованной папки."""
import os, subprocess, sys
from pathlib import Path

def main():
    os.chdir(Path(__file__).resolve().parent)
    if sys.version_info<(3,11):
        print('Установите Python 3.11 или новее. Рекомендуется Python 3.12.')
        return 1
    import sqlite3
    if not hasattr(sqlite3.Connection,'serialize'):
        print('В сборке SQLite недоступен serialize. Используйте Python 3.12 с python.org.')
        return 1
    venv=Path('.venv')
    python=venv/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    probe=['-c','import fastapi,uvicorn,cryptography; from cryptography.hazmat.primitives.ciphers.aead import AESGCM']
    def ready(cmd):
        return subprocess.run([cmd,*probe],capture_output=True).returncode==0
    if python.exists() and ready(python):cmd=python
    elif ready(sys.executable):cmd=sys.executable
    else:
        print('Подготовка локальной среды. Для установки пакетов требуется интернет.',flush=True)
        if not python.exists():subprocess.run([sys.executable,'-m','venv',venv],check=True)
        subprocess.run([python,'-m','pip','install','-r','requirements.txt'],check=True)
        cmd=python
    try:return subprocess.call([cmd,'app.py',*sys.argv[1:]])
    except KeyboardInterrupt:return 0

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,subprocess.CalledProcessError) as e:
        print('Не удалось подготовить среду. Проверьте Python, pip и доступ в интернет.',e)
        sys.exit(1)
