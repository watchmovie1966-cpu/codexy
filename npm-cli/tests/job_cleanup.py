"""Check that killing the npm bootstrap parent releases its entire private job."""
from pathlib import Path
import argparse
import ctypes
from ctypes import wintypes
import json
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    work = root / '.validation' / ('npm-job-' + str(time.time_ns()))
    work.mkdir(parents=True)
    receipt = work / 'processes.json'
    worker = work / 'worker.cjs'
    controller = work / 'controller.cjs'
    helper = args.prefix / 'node_modules/@agentself/codexy/vendor/job-runner.exe'
    worker.write_text("const fs=require('node:fs');const{spawn}=require('node:child_process');"
        "const child=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{stdio:'ignore',windowsHide:true});"
        "fs.writeFileSync(process.argv[2],JSON.stringify({worker:process.pid,descendant:child.pid}));"
        "setInterval(()=>{},1000);", encoding='utf-8')
    controller.write_text("const{spawn}=require('node:child_process');"
        "spawn(process.argv[2],[process.execPath,process.argv[3],process.argv[4]],{stdio:'ignore',windowsHide:true});"
        "setInterval(()=>{},1000);", encoding='utf-8')
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]

    def alive(pid):
        handle = api.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return api.WaitForSingleObject(handle, 0) == 258
        finally:
            api.CloseHandle(handle)

    child = subprocess.Popen(['node', str(controller), str(helper), str(worker), str(receipt)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    processes = {}
    try:
        deadline = time.monotonic() + 10
        while not receipt.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        processes = json.loads(receipt.read_text(encoding='utf-8'))
        assert all(alive(pid) for pid in processes.values())
        child.kill()
        child.wait(timeout=5)
        deadline = time.monotonic() + 5
        while any(alive(pid) for pid in processes.values()) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not any(alive(pid) for pid in processes.values()), 'The native wrapper left private child processes running'
        print(json.dumps({'parentTerminationCleanup': True, 'workerAndDescendantExited': True}))
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        for pid in processes.values():
            if alive(pid):
                handle = api.OpenProcess(1, False, pid)
                if handle:
                    api.TerminateProcess(handle, 1)
                    api.CloseHandle(handle)


if __name__ == '__main__':
    main()
