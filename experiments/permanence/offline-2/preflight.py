"""Engineering preflight on an independent program; no registered cases are read."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).parent))
from windows_job import limit_driver_and_child

def main():
    helper = Path(sys.argv[1]).resolve()
    python = str(Path(sys.executable).resolve())
    ip = socket.getaddrinfo("github.com", 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    for mode, value in [("spawn", python), ("connect", ip+":443")]:
        subprocess.run([helper, mode, value], check=True)
    subprocess.run(["powershell.exe","-NoProfile", "-NonInteractive","-Command",
                    "$ErrorActionPreference='Stop'; Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled True; "
                    "New-NetFirewallRule -DisplayName BPreflight -Program $env:OFFLINE_FIXTURE -Direction Outbound -Action Block -Profile Any | Out-Null"],
                   check=True, env={**os.environ,"OFFLINE_FIXTURE":str(helper)})
    job = limit_driver_and_child()
    for mode, value in [("spawn", python), ("connect", ip+":443")]:
        r = subprocess.run([helper, mode, value], capture_output=True)
        print(mode,r.returncode,r.stderr, flush=True)
        assert r.returncode==41
    assert subprocess.run([python, "-c", "print(2+7)"], capture_output=True).stdout.strip()==b"9"

if __name__=="__main__":
    main()
