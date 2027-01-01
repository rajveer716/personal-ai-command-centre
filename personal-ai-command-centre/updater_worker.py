"""Windows helper process: installs a verified release after the dashboard exits."""
import argparse, os, shutil, sqlite3, sys, time, zipfile
from pathlib import Path

PERSISTENT = {"data", ".updates", "local-config.json", ".env"}

def wait_for_pid(pid, timeout=180):
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return True
        try:
            result = ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout * 1000))
            return result == 0
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try: os.kill(pid, 0)
        except OSError: return True
        time.sleep(1)
    return False

def backup_database(source, target):
    source, target = Path(source), Path(target)
    if not source.exists(): return
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(source), timeout=20)
    dst = sqlite3.connect(str(target))
    try: src.backup(dst)
    finally: dst.close(); src.close()

def safe_extract(archive, stage):
    stage = Path(stage); stage.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename
            parts = Path(name).parts
            if not parts or parts[0] != "personal-ai-command-centre" or ".." in parts or Path(name).is_absolute() or "\\" in name:
                raise RuntimeError("Unsafe path in update archive: " + name)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError("Symbolic links are not allowed in update archives.")
        zf.extractall(stage)
    app_root = stage / "personal-ai-command-centre"
    if not (app_root / "server.py").is_file() or not (app_root / "static" / "index.html").is_file():
        raise RuntimeError("The update archive does not contain a valid application.")
    return app_root

def copy_tree_contents(source, destination, exclude_names=()):
    for item in Path(source).iterdir():
        if item.name in exclude_names: continue
        target = Path(destination) / item.name
        if item.is_dir():
            if target.exists() and not target.is_dir(): target.unlink()
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)

def main():
    parser=argparse.ArgumentParser()
    for name in ("pid","base","archive","db","backup"): parser.add_argument("--"+name, required=True)
    args=parser.parse_args(); base=Path(args.base).resolve(); updates=base/".updates"
    stage=updates/"staging"; rollback=updates/"rollback"
    log=updates/"update-worker.log"
    try:
        with log.open("a",encoding="utf-8") as out:
            out.write("\\nWaiting for dashboard process to stop...\\n")
        if not wait_for_pid(int(args.pid)):
            raise RuntimeError("Dashboard process did not stop within 180 seconds.")
        backup_database(args.db,args.backup)
        shutil.rmtree(stage,ignore_errors=True); shutil.rmtree(rollback,ignore_errors=True)
        app_source=safe_extract(args.archive,stage)
        copy_tree_contents(base,rollback,PERSISTENT)
        try:
            shutil.rmtree(base/"__pycache__",ignore_errors=True)
            copy_tree_contents(app_source,base,PERSISTENT)
        except Exception:
            for item in list(base.iterdir()):
                if item.name not in PERSISTENT:
                    shutil.rmtree(item,ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
            copy_tree_contents(rollback,base,PERSISTENT)
            raise
        with log.open("a",encoding="utf-8") as out: out.write("Update files installed. Starting dashboard...\\n")
        os.startfile(str(base/"run-dashboard.bat"))
    except Exception as exc:
        with log.open("a",encoding="utf-8") as out: out.write("UPDATE FAILED: "+repr(exc)+"\\n")
        try:
            if rollback.exists():
                for item in list(base.iterdir()):
                    if item.name not in PERSISTENT:
                        shutil.rmtree(item,ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
                copy_tree_contents(rollback,base,PERSISTENT)
                os.startfile(str(base/"run-dashboard.bat"))
        except Exception as rollback_exc:
            with log.open("a",encoding="utf-8") as out: out.write("ROLLBACK FAILED: "+repr(rollback_exc)+"\\n")
        raise

if __name__=="__main__": main()
