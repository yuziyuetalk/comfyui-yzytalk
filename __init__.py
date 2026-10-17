"""
ComfyUI 会扫描 custom_nodes/ 目录下每一个子文件夹，并导入其中的 __init__.py。
__init__.py 暴露 NODE_CLASS_MAPPINGS，ComfyUI 根据这个字典把节点注册到界面的右键菜单里。
"""

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]

# "分辨率预览" 节点依赖 web/resolution_preview.js 来实现
# "输入一变化就立刻显示计算结果" 的效果，所以这里需要启用 WEB_DIRECTORY，
# ComfyUI 启动时会自动加载 web/ 目录下的前端脚本。
WEB_DIRECTORY = "./web"
