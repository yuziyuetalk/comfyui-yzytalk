import math


def calculate_resolution(
    aspect_ratio: str,
    megapixels: float,
    multiple: int = 8,
) -> tuple[int, int]:
    """
    复刻 ComfyUI ResolutionSelector 源码。
    aspect_ratio: 宽高比，例如 "1:1"、"16:9"、"21:9"
    megapixels: 目标百万像素，例如 1.0、2.0
    multiple: 对齐倍数，例如 8、16、32、64
    返回: (width, height)
    """
    if megapixels <= 0:
        raise ValueError("megapixels 必须大于 0")
    if multiple <= 0:
        raise ValueError("multiple 必须大于 0")
    try:
        w_ratio, h_ratio = map(int, aspect_ratio.split(":"))
    except (ValueError, AttributeError):
        raise ValueError('宽高比格式应为 "16:9" 或 "1:1"')
    if w_ratio <= 0 or h_ratio <= 0:
        raise ValueError("宽高比的数值必须大于 0")
    total_pixels = megapixels * 1024 * 1024
    scale = math.sqrt(total_pixels / (w_ratio * h_ratio))
    width = round(w_ratio * scale / multiple) * multiple
    height = round(h_ratio * scale / multiple) * multiple
    return width, height


class ResolutionPreviewNode:
    """
    分辨率预览

    根据宽高比 + 目标百万像素 + 对齐倍数，计算出实际应使用的 width / height，
    并在节点上实时显示计算结果（配合 web/resolution_preview.js 中的前端脚本，
    输入一变化就立即刷新显示，不需要运行队列）。
    后端这里负责的是：当工作流真正执行时，把准确的 INT / STRING 值传给下游节点。
    """

    ASPECT_RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"]
    MULTIPLES = [8, 16, 32, 64]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "aspect_ratio": (cls.ASPECT_RATIOS, {"default": "1:1", "label": "宽高比"}),
                "megapixels": ("FLOAT", {
                    "default": 1.0,
                    "min": 0.01,
                    "max": 16.0,
                    "step": 0.01,
                    "display": "number",
                    "label": "百万像素"
                }),
                "multiple": (cls.MULTIPLES, {"default": 8, "label": "倍数"}),
            }
        }

    RETURN_TYPES = ("INT", "INT", "STRING")
    RETURN_NAMES = ("宽", "高", "宽x高")
    FUNCTION = "compute"
    CATEGORY = "yzytalk"

    def compute(self, aspect_ratio, megapixels, multiple):
        width, height = calculate_resolution(aspect_ratio, megapixels, int(multiple))
        resolution_string = f"{width}x{height}"
        return width, height, resolution_string


NODE_CLASS_MAPPINGS = {
    "ResolutionPreview": ResolutionPreviewNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ResolutionPreview": "分辨率选择器-分辨率预览",
}
