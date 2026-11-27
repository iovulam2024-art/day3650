import os, subprocess, sys
os.environ["ONLY"]="s01,s06,s07,s08,s09,s12"
os.environ["SEED"]="7"
subprocess.run('curl -sL "https://drive.usercontent.google.com/download?id=1jqVrJ2KGz71y0gd3uqkgzsU1XEWP7yic&export=download&confirm=t" -o /kaggle/working/i2v.py', shell=True, check=True)
sys.exit(subprocess.run([sys.executable, "/kaggle/working/i2v.py"]).returncode)
