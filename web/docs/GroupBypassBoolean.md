# Group Bypass Enable Control (Boolean)

输出一个布尔值，用来统一驱动多个 **Group Bypass Enable Switch (Lazy)** 节点：
把本节点的输出接到各个开关节点的 `enable_group`（需要先在该输入上右键
"Convert enable_group to input"），这样只需要改这一个节点的 `value` 字段，
就能同时联动所有分支的组启用/旁路状态——在导出的 API JSON 里也只需要改一处。

## 插件信息

本节点来自 **comfyui-yzytalk** 插件仓库：
[https://github.com/yuziyuetalk/comfyui-yzytalk](https://github.com/yuziyuetalk/comfyui-yzytalk)
