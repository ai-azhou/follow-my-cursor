"""视频档位和补帧共用的素材约定。"""

MIN_VIDEO_FRAMES = 8
SPOKES = ("L", "R", "U", "D", "UL", "UR", "DL", "DR")
SPOKES_BY_TIER = {"2": SPOKES[:2], "4": SPOKES[:4], "8": SPOKES, "16": SPOKES}
RING = (("L", "UL"), ("UL", "U"), ("U", "UR"), ("UR", "R"),
        ("R", "DR"), ("DR", "D"), ("D", "DL"), ("DL", "L"))
