// "分辨率预览" 节点的前端扩展脚本。
// 作用：在节点上加一个只读文本 widget，实时显示根据
// aspect_ratio / megapixels / multiple 计算出的 width x height，
// 不需要运行队列（即不需要后端执行）就能立刻看到结果。
//
// 要让 ComfyUI 加载这个文件，需要在 __init__.py 中设置：
// WEB_DIRECTORY = "./web"
import { app } from "../../scripts/app.js";

// 与 nodes.py 中 calculate_resolution() 完全对应的 JS 版本，
// 用于前端实时计算（不经过后端）。
function calcResolution(aspectRatio, megapixels, multiple) {
    try {
        const parts = String(aspectRatio).split(":").map(Number);
        if (parts.length !== 2) return null;
        const [wRatio, hRatio] = parts;
        if (!(wRatio > 0) || !(hRatio > 0)) return null;
        if (!(megapixels > 0) || !(multiple > 0)) return null;

        const totalPixels = megapixels * 1024 * 1024;
        const scale = Math.sqrt(totalPixels / (wRatio * hRatio));
        const width = Math.round((wRatio * scale) / multiple) * multiple;
        const height = Math.round((hRatio * scale) / multiple) * multiple;
        return { width, height };
    } catch (e) {
        return null;
    }
}

app.registerExtension({
    name: "MyComfyUIPlugin.ResolutionPreview",
    async beforeRegisterNodeDef(nodeType, nodeData) {
        // 只对 nodes.py 中 NODE_CLASS_MAPPINGS 里 key 为 "ResolutionPreview" 的节点生效
        if (nodeData.name !== "ResolutionPreview") return;

        // nodeData.input.required 就是 Python INPUT_TYPES 原样传过来的数据，
        // 形如 { aspect_ratio: [ [...选项...], { default, label, tooltip } ], ... }
        // ComfyUI 核心 widgets.js 不认识其中的 "label" 字段，这里自己读出来手动应用。
        const inputDefs = nodeData.input?.required || {};

        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const ret = onNodeCreated ? onNodeCreated.apply(this, arguments) : undefined;

            // 把 Python 里写的 label 应用到对应 widget 上（核心前端默认不会处理这个字段）
            ["aspect_ratio", "megapixels", "multiple"].forEach((name) => {
                const w = this.widgets?.find((item) => item.name === name);
                const label = inputDefs[name]?.[1]?.label;
                if (w && label) {
                    w.label = label;
                }
            });

            // 添加一个用于展示结果的只读 widget。
            // 旧实现只是一个普通的 "text" 输入框，配合"编辑完成后用真实值覆盖回去"的
            // callback 来假装只读——但这只在失焦/回车触发 callback 之后才纠正，
            // 编辑过程中这个框本身仍然可以点击、可以打字，所以用户看到的是"标着只读但能编辑"。
            // 真正的修复：把 widget 标记为 disabled。ComfyUI/litegraph 在派发 widget 的
            // 鼠标点击事件前会先检查 widget.disabled，为 true 时直接跳过点击进入编辑态的逻辑，
            // 这样它就只是一个纯展示用的只读框。
            this.previewWidget = this.addWidget(
                "text",
                "预览尺寸",
                "计算中...",
                null,
                { multiline: false }
            );
            this.previewWidget.disabled = true;
            // 双保险：即使某些版本/皮肤下 disabled 没有完全拦住鼠标事件，
            // 这里把 mouse 处理函数整体吞掉，彻底禁止进入编辑态。
            this.previewWidget.mouse = () => true;
            // 不希望这个 widget 的值被写进保存的工作流 json 里
            this.previewWidget.serialize = false;

            // 根据当前三个输入 widget 的值重新计算并刷新显示
            this.updateResolutionPreview = () => {
                const getVal = (name) => {
                    const w = this.widgets?.find((item) => item.name === name);
                    return w ? w.value : undefined;
                };

                const aspect = getVal("aspect_ratio");
                const megapixels = parseFloat(getVal("megapixels"));
                const multiple = parseInt(getVal("multiple"), 10);

                const res = calcResolution(aspect, megapixels, multiple);
                this.previewWidget.value = res
                    ? `${res.width} x ${res.height}`
                    : "参数无效";

                this.setDirtyCanvas(true, true);
            };

            // 给三个相关输入 widget 包一层回调：输入一变化，立刻重新计算并显示
            ["aspect_ratio", "megapixels", "multiple"].forEach((name) => {
                const w = this.widgets?.find((item) => item.name === name);
                if (!w) return;
                const originalCallback = w.callback;
                w.callback = (...args) => {
                    const r = originalCallback ? originalCallback.apply(w, args) : undefined;
                    this.updateResolutionPreview();
                    return r;
                };
            });

            // 节点刚创建（新拖到画布上）时，用默认值先计算一次
            this.updateResolutionPreview();

            return ret;
        };

        // 从已保存的工作流加载节点时，widget 的值是在 onConfigure 里恢复的，
        // 发生在 onNodeCreated 之后，所以这里要再算一次，
        // 保证"首次进入工作流"看到的是正确的值，而不是默认值。
        const onConfigure = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function (info) {
            const ret = onConfigure ? onConfigure.apply(this, arguments) : undefined;
            // 用 setTimeout 延后到下一个事件循环，确保 widgets_values 已经写入完毕
            setTimeout(() => {
                this.updateResolutionPreview?.();
            }, 0);
            return ret;
        };
    },
});