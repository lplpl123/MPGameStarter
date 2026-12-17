# -*- coding: utf-8 -*-
"""dxcam 截图 worker（独立子进程运行）。

由 ScreenshotService 通过 subprocess 启动：
    python dxcam_snap_worker.py <output_ppm_path>

输出 PPM (P6) 格式文件：头部 "P6\\nW H\\n255\\n" + RGB 像素字节。
子进程结束后 dxcam 的 COM 对象随进程死亡被 OS 回收，主进程零残留。
"""

import os
import sys


def main():
    if len(sys.argv) < 2:
        sys.exit(2)
    out_path = sys.argv[1]

    try:
        import dxcam
        import numpy as np
    except ImportError:
        sys.exit(3)

    cam = None
    try:
        cam = dxcam.create(output_color="RGB")
        if cam is None:
            sys.exit(4)
        frame = cam.grab()
        if frame is None:
            frame = cam.get_latest_frame()
        if frame is None:
            sys.exit(5)

        h, w = frame.shape[:2]
        with open(out_path, "wb") as f:
            f.write("P6\n{} {}\n255\n".format(w, h).encode("ascii"))
            f.write(np.ascontiguousarray(frame).tobytes())
        sys.exit(0)
    except Exception:
        sys.exit(6)
    finally:
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass


if __name__ == "__main__":
    main()
