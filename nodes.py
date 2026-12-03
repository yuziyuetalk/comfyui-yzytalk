import math

REPO_URL = "https://github.com/yuziyuetalk/comfyui-yzytalk"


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
    DESCRIPTION = (
        "按宽高比 / 百万像素 / 倍数计算对齐后的实际宽高，并实时预览结果。\n"
        f"插件仓库：{REPO_URL}"
    )

    def compute(self, aspect_ratio, megapixels, multiple):
        width, height = calculate_resolution(aspect_ratio, megapixels, int(multiple))
        resolution_string = f"{width}x{height}"
        return width, height, resolution_string


class AnyType(str):
    """
    一个始终"等于"任何类型的字符串子类，用来让节点的输入/输出
    能连接任意数据类型（IMAGE、LATENT、CONDITIONING、MASK……）。
    这是 ComfyUI 自定义节点生态里常见的写法（WAS Node Suite、
    Impact-Pack、rgthree-comfy 等都用类似技巧）。
    """

    def __eq__(self, _):
        return True

    def __ne__(self, _):
        return False


any_type = AnyType("*")


class GroupBypassSwitch:
    """
    Group Bypass Enable Switch (Lazy)

    真正在后端执行、支持 lazy evaluation 的"组旁路开关"。
    enable_group=True  -> 输出 on_true（组处理后的结果），并执行组内节点
    enable_group=False -> 输出 on_false（旁路/直通值），组内节点不会被执行

    用于让某个 Group 是否生效这件事，在导出的 API 格式 JSON 里仍然可以通过
    修改一个普通字段来控制，而不需要打开 ComfyUI 前端重新导出。
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                # 右键可以 "Convert enable_group to input"，
                # 这样就能用一个 GroupBypassBoolean 节点统一控制多个开关。
                "enable_group": ("BOOLEAN", {"default": True}),
            },
            "optional": {
                # on_true: 接组内最后一个节点的输出（启用时的结果）
                "on_true": (any_type, {"lazy": True}),
                # on_false: 接组的原始输入 / 旁路时应该输出的值
                "on_false": (any_type, {"lazy": True}),
            },
        }

    RETURN_TYPES = (any_type,)
    RETURN_NAMES = ("output",)
    FUNCTION = "execute"
    CATEGORY = "yzytalk"
    DESCRIPTION = (
        "按 enable_group 的布尔值在 on_true / on_false 之间二选一输出，"
        "未被选中的一路及其上游节点不会被执行（lazy evaluation），"
        "可用于让某个 Group 的启用/旁路状态在导出的 API JSON 中仍然可控。\n"
        f"插件仓库：{REPO_URL}"
    )

    def check_lazy_status(self, enable_group, on_true=None, on_false=None):
        """
        告诉执行器：当前这一轮，哪些 lazy 输入还需要被求值。
        只有被需要的那一路，其上游节点才会被执行。
        """
        needed = []
        if enable_group:
            if on_true is None:
                needed.append("on_true")
        else:
            if on_false is None:
                needed.append("on_false")
        return needed

    def execute(self, enable_group, on_true=None, on_false=None):
        if enable_group:
            if on_true is None:
                raise ValueError(
                    "GroupBypassSwitch: enable_group=True，但 on_true 没有连接任何输入。"
                    "请把组启用时应输出的结果（通常是组内最后一个节点的输出）接到 on_true。"
                )
            return (on_true,)
        else:
            if on_false is None:
                raise ValueError(
                    "GroupBypassSwitch: enable_group=False，但 on_false 没有连接任何输入。"
                    "请把旁路（bypass）时应输出的值（通常是组的原始输入）接到 on_false。"
                )
            return (on_false,)


class GroupBypassBoolean:
    """
    Group Bypass Enable Control (Boolean)

    一个只输出 BOOLEAN 的简单节点，作为多个 GroupBypassSwitch 的统一总控。
    在导出的 API JSON 里，它只有一个 "value" 字段，改这一个字段
    就能同时联动所有接到它的 GroupBypassSwitch。
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "value": ("BOOLEAN", {"default": True}),
            }
        }

    RETURN_TYPES = ("BOOLEAN",)
    RETURN_NAMES = ("enable_group",)
    FUNCTION = "get_value"
    CATEGORY = "yzytalk"
    DESCRIPTION = (
        "输出一个布尔值，用于统一驱动多个 Group Bypass Enable Switch (Lazy) 节点。\n"
        f"插件仓库：{REPO_URL}"
    )

    def get_value(self, value):
        return (value,)

from .save_any_media import SaveAnyMedia
from .tts_audio_speed import TTSAudioSpeed

NODE_CLASS_MAPPINGS = {
    "ResolutionPreview": ResolutionPreviewNode,
    "GroupBypassSwitch": GroupBypassSwitch,
    "GroupBypassBoolean": GroupBypassBoolean,
    "SaveAnyMedia": SaveAnyMedia,
    "TTSAudioSpeed": TTSAudioSpeed,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ResolutionPreview": "分辨率选择器-分辨率预览",
    "GroupBypassSwitch": "Group Bypass Enable Switch (Lazy)",
    "GroupBypassBoolean": "Group Bypass Enable Control (Boolean)",
    "SaveAnyMedia": "保存文件 (文本/图片/音频/视频)",
    "TTSAudioSpeed": "Audio Speed ⚡",
}

