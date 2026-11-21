# Group Bypass Enable Switch (Lazy)

一个在后端真正执行、支持 **lazy evaluation** 的二选一开关，用来让某个 Group（分组）
是否生效这件事，在导出的 **API 格式 JSON** 里仍然可以通过修改一个普通字段来控制，
而不需要打开 ComfyUI 前端重新导出。

- `enable_group = True`：输出 `on_true`（组处理后的结果），并执行 `on_true` 一侧上游的节点
- `enable_group = False`：输出 `on_false`（旁路/直通值），`on_true` 一侧上游节点**不会被执行**

## 接线建议

把组的原始输入同时接到「组内第一个节点」和本节点的 `on_false`；
把「组内最后一个节点」的输出接到本节点的 `on_true`；
本节点的 `output` 接回原本消费组输出结果的下游节点。

如果组有多个不同类型的输出（例如同时输出 IMAGE 和 MASK），
每一路各接一个本节点，再用 **Group Bypass Enable Control (Boolean)**
统一驱动所有分支的 `enable_group`。

## 插件信息

本节点来自 **comfyui-yzytalk** 插件仓库：
[https://github.com/yuziyuetalk/comfyui-yzytalk](https://github.com/yuziyuetalk/comfyui-yzytalk)
