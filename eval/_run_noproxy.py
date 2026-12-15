import os, runpy
for k in [k for k in os.environ if "proxy" in k.lower()]:
    os.environ.pop(k, None)
runpy.run_path(r"D:\项目\api-test-agent\eval\smoke.py", run_name="__main__")
