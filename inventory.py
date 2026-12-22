"""Импорт из фиксированного входящего каталога. Файлы на диске не изменяются."""
from pathlib import Path
from datetime import datetime,timezone
import os,stat
from ecology import add
from store import digest

def iso(timestamp):
    return datetime.fromtimestamp(timestamp,timezone.utc).isoformat(timespec='seconds')

def scan(c,folder,actor,category,dept):
    root=Path(folder)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Создайте папку inbox рядом с app.py и поместите в неё учебные файлы.')
    count=skipped=0
    for p in sorted(root.iterdir()):
        info=p.lstat()
        if not stat.S_ISREG(info.st_mode) or p.is_symlink() or getattr(info,'st_file_attributes',0)&1024:
            continue
        if info.st_size>8*1024**2:raise ValueError('Файл больше 8 МиБ: '+p.name)
        if count+skipped>=80:raise ValueError('За один раз можно прочитать до 80 файлов.')
        content=p.read_bytes()
        if c.execute('SELECT 1 FROM objects WHERE owner=? AND name=? AND sha=?',(actor,p.name,digest(content))).fetchone():
            skipped+=1
            continue
        born=getattr(info,'st_birthtime',info.st_ctime if os.name=='nt' else None)
        add(c,p.name,content,actor,category,dept,iso(info.st_mtime),iso(born) if born else None,iso(info.st_atime))
        count+=1
    if not count+skipped:raise ValueError('В inbox нет обычных файлов. Вложенные папки не сканируются.')
    return count,skipped
