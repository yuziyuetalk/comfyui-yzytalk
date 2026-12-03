## 功能

- 输入/输出：ComfyUI `AUDIO`
- `FFmpeg (atempo) - Best for Speech`：推荐用于人声，改变时长并尽量保持音高
- `Time Stretch (Librosa)`：保音高时间拉伸，需要额外安装 `librosa`
- `Resampling (Pitch Shift)`：普通重采样，会同时改变音调
- 声道模式：保持原声道、强制单声道、单声道转立体声
- 支持批量音频；批次中长度不同的结果会在末尾补零，以符合 ComfyUI AUDIO 张量格式

- 默认推荐的 FFmpeg 模式需要系统安装 FFmpeg，并确保 `ffmpeg` 命令在 PATH 中可用。
- Librosa 模式是可选的；需要时，在 ComfyUI 使用的 Python 环境中安装：

```bash
pip install librosa
```


## 插件信息

本节点来自 **comfyui-yzytalk** 插件仓库：
[https://github.com/yuziyuetalk/comfyui-yzytalk](https://github.com/yuziyuetalk/comfyui-yzytalk)
