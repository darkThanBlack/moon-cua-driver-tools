import subprocess


def get_text():
    p = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
    return p.stdout if p.returncode == 0 else ""


def set_text(text):
    subprocess.run(["pbcopy"], input=text, text=True, timeout=5)
