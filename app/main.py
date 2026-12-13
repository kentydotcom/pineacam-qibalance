# Launcher entry: runs the Qi Balance app from /root/qibalance
import runpy, sys
sys.argv = ["/root/qibalance/main.py"]
sys.path.insert(0, "/root/qibalance")
runpy.run_path("/root/qibalance/main.py", run_name="__main__")
