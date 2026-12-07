"""One local launch command, two separate audiences and HTTP applications."""
import os
import argparse
import socket
import subprocess
import sys
import time
from reliable_refunds.business import ROOT
from reliable_refunds.local_config import database_url
from reliable_refunds.settings import get_settings
from reliable_refunds.prompt_registry import registry

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--smoke",action="store_true");options=parser.parse_args()
    settings=get_settings();registry()
    ports=(settings.port,settings.staff_port)
    if ports[0]==ports[1]:raise SystemExit("Customer and staff ports must differ.")
    for port in ports:
        try:
            with socket.socket() as s:s.bind(("127.0.0.1",port))
        except OSError:raise SystemExit(f"Port {port} is in use. Stop the previous local service, then restart.")
    env=dict(os.environ,DBOS_DATABASE_URL=database_url(),PYTHONIOENCODING="utf-8",STAFF_PORT=str(ports[1]))
    processes=[]
    try:
        for module in ("reliable_refunds.main","reliable_refunds.staff_main"):
            processes.append(subprocess.Popen([sys.executable,"-m",module],cwd=ROOT,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)))
        print(f"Customer portal: http://127.0.0.1:{ports[0]}\nStaff console: http://127.0.0.1:{ports[1]}\nCtrl+C stops both local services.",flush=True)
        if options.smoke:
            import httpx
            deadline=time.monotonic()+25
            for port in ports:
                while time.monotonic()<deadline:
                    if any(p.poll() is not None for p in processes):raise RuntimeError("Child service exited")
                    try:
                        if httpx.get(f"http://127.0.0.1:{port}/health",timeout=1,trust_env=False).status_code==200:break
                    except httpx.HTTPError:pass
                    time.sleep(.1)
                else:raise TimeoutError("Local startup timeout")
            print("Both separated HTTP services are healthy; smoke check will stop its children.",flush=True)
            return
        while all(p.poll() is None for p in processes):time.sleep(.5)
        raise SystemExit("A local service stopped. Inspect its error above; the other service will also stop.")
    except KeyboardInterrupt:pass
    finally:
        for p in processes:
            if p.poll() is None:p.terminate()
        for p in processes:
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()

if __name__=="__main__":main()
