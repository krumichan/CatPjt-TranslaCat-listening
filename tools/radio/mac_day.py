"""作業ディレクトリにのみパッケージとモデルを配置する。"""
import os
from pathlib import Path
import subprocess
import sys
import json

root = Path(os.environ["CODEX_MAC_JOB_ROOT"])
src = Path(os.environ["CODEX_MAC_INPUT_DIR"])
out = Path(os.environ["CODEX_MAC_RESULTS_DIR"])
tools = Path(os.environ["CODEX_MAC_TOOLS_DIR"])
uv = next((tools/"uv-0.13.5").rglob("uv"))
env = dict(os.environ, UV_HTTP_RETRIES="9", UV_HTTP_TIMEOUT="60", UV_CONCURRENT_DOWNLOADS="3",
           UV_CACHE_DIR=str(root/"uv-cache"), UV_PYTHON_INSTALL_DIR=str(root/"py"),
           HF_HOME=str(root/"hf"), XDG_CACHE_HOME=str(root/"cache"), HF_HUB_OFFLINE="1",
           TOKENIZERS_PARALLELISM="false", VECLIB_MAXIMUM_THREADS="3", OMP_NUM_THREADS="3",
           TMPDIR=str(root), PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="2")
python = root/"venv/bin/python"
weights = root/"weights"


def run(args, name, timeout):
    """終了コードと簡潔な実行記録を回収する。"""
    print(name,flush=True)
    with (out/(name+".log")).open("w") as log:
        status = subprocess.run(args,cwd=src,env=env,timeout=timeout,stdout=log,stderr=subprocess.STDOUT)
    if status.returncode:
        print(name, status.returncode,flush=True)
        raise SystemExit(10)


version = sys.executable if (3,11)<=sys.version_info[:2]<=(3,13) else "3.12"
run([uv,"venv","--python",version,root/"venv"],"environment",185)
request = json.loads((src/"task.json").read_text())
mode = request["mode"]
if mode not in ("check", "evaluate", "replay"):
    raise ValueError("Unknown stage")
packages = ["numpy==2.3.5", "imageio-ffmpeg==0.6.0"]
if mode == "evaluate":
    packages += ["-r", src/"requirements-editor.txt", "-r", src/"requirements-judge.txt"]
run([uv,"pip","install","--python",python,*packages],"deps",600)
run([python,"-B","-m","unittest","-v","test_radio","test_daily"],"tests",90)

# 原稿の検査後にだけモデルの取得・推論へ進む。公開処理は別の担当で行う。
command = [python, "-B", "process_day.py", src, out, root, request["day"]]
run(command + ["check"], "preflight", 45)
if mode == "evaluate":
    run([python,"-B","models.py",weights,"director","asr","mos"],"models",1800)
if mode != "check":
    run(command + [mode],"produce",1800)
