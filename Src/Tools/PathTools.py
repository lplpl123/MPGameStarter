
from Src.Config import *


def looks_like_program(path):
    if not path:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in PROGRAM_EXTS_LOWER:
        return True
    return is_program_file(path)

def is_program_file(path):
    """判断路径是否为可执行程序（而非普通文件 / 文件夹）"""
    if not path or not os.path.isfile(path):
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in PROGRAM_EXTS_LOWER:
        return True
    if sys.platform != "win32":
        try:
            return bool(os.stat(path).st_mode & 0o111)
        except OSError:
            return False
    return False