# -*- coding: utf-8 -*-
"""
save_any_media.py
------------------
一个通用的 ComfyUI 保存节点：支持 文本 / 图片 / 音频 / 视频 四种数据类型。

设计要点
========
1. save_path（保存目录，必须是系统绝对路径）
   filename_prefix（文件名前缀，必填）
   overwrite（是否允许覆盖写入）
   file_format（保存的文件格式，下拉框）
   —— 这四个参数都是"可选连线"：默认是节点上的小部件（widget），
      可以直接在节点上填写 / 勾选 / 选择，不连线也能正常跑；
      如果你想用别的节点动态驱动它们，在节点上这四个输入的名字上
      点右键选"Convert widget to input"（不同版本 ComfyUI 文案可能是
      "转换为输入"），就能把它们变成可连线的插槽，之后再连回成
      widget 也可以用"Convert input to widget"随时切回去。

      file_format 做成了真正的 ComfyUI 下拉框（COMBO），把文本 / 图片 /
      音频 / 视频支持的所有扩展名合并在一个下拉列表里。代码内部会
      根据实际连接的是哪种数据，校验所选格式是否属于该类型；选了
      不匹配的格式（比如连的是图片，却选了 mp3）会自动回退成该类型的
      默认格式，并在控制台打印提示，不会直接报错中断。

2. text / image / audio / video 四个真正的数据输入全部放在 optional 里，
   互不强制，哪个连了就保存哪个（可以同时连多个，一次性全部保存）。

3. save_path 支持三种写法，并兼容 Windows 与 Linux/Mac：
   - 绝对路径（Windows 形如 C:/xxx 或 \\\\server\\share，POSIX 形如
     /home/xxx）：会自动判断当前运行 ComfyUI 的操作系统，如果用户填的
     路径风格与当前系统不匹配（比如在 Linux 上填了 C:/xxx），会直接
     抛出清晰的报错，而不是静默出错。
   - 相对路径（比如 "sub/dir"，或者用 ".." 表示上级目录，像
     "../other_dir"）：以 ComfyUI 默认的 output 目录为基准进行拼接。
   - 留空：直接使用 ComfyUI 默认的 output 目录本身。
   - 不管哪种写法，都会把路径里的分隔符统一规范成当前系统习惯的样子，
     再用 os.path.normpath 做标准化（".." 也是在这一步被正确折叠掉的）。

4. 覆盖写入逻辑：
   - overwrite = True：直接按 "前缀.扩展名" 写入，存在就覆盖。
   - overwrite = False：如果目标文件已存在，自动在文件名后追加
     "_001" "_002" ... 递增后缀，直到找到一个不存在的文件名为止
     （和 ComfyUI 自带 SaveImage 节点的"计数器"逻辑类似）。

依赖说明
========
- 图片保存依赖 Pillow（ComfyUI 本身的核心依赖，一般已安装）。
- 音频保存依赖 torchaudio（ComfyUI 自带的音频节点也依赖它，通常已安装；
  但 mp3 / ogg 这类格式可能还需要系统装有 ffmpeg 或相应编解码后端）。
- 视频保存优先使用 ComfyUI 较新版本自带的原生 VIDEO 类型
  （comfy_api.input_impl 下的 VideoFromFile / VideoFromComponents，
  以及 comfy_api.util 下的 VideoContainer / VideoCodec）。如果你的
  ComfyUI 版本比较旧、没有这套 API，这部分会给出明确的报错提示，
  并建议改用 VideoHelperSuite 之类的专用视频节点配合本节点使用
  （比如先用那边的节点把视频渲染出来，再把文件路径以字符串方式
  传进来，本节点也支持"视频输入其实是一个已存在文件路径字符串"
  这种兜底情况）。
"""

import os
import json
import platform
import re

import numpy as np

try:
    import torch
except ImportError:  # pragma: no cover - ComfyUI 环境下一定有 torch
    torch = None

try:
    from PIL import Image
except ImportError:  # pragma: no cover - ComfyUI 核心依赖 Pillow
    Image = None


# --------------------------------------------------------------------------
# 按数据类型分类的可选文件扩展名
# --------------------------------------------------------------------------
TEXT_EXTS = ["txt", "md", "json", "csv"]
IMAGE_EXTS = ["png", "jpg", "jpeg", "webp", "bmp", "tiff"]
AUDIO_EXTS = ["wav", "mp3", "flac", "ogg"]
VIDEO_EXTS = ["mp4", "webm", "mov", "gif"]
ALL_EXTS = TEXT_EXTS + IMAGE_EXTS + AUDIO_EXTS + VIDEO_EXTS


# --------------------------------------------------------------------------
# 路径处理：兼容 Windows / Linux / Mac
# --------------------------------------------------------------------------
def _is_windows_style_path(path: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", path)) or path.startswith("\\\\")


def _is_posix_style_path(path: str) -> bool:
    return path.startswith("/")


def _get_comfyui_output_dir() -> str:
    """
    获取 ComfyUI 默认的 output 目录。正常在 ComfyUI 里运行时，
    用它自带的 folder_paths 模块就能拿到（和 SaveImage 等官方节点
    用的是同一个目录）。如果脱离 ComfyUI 单独测试这个文件，
    folder_paths import 不到，就退回到"当前工作目录下的 output 文件夹"。
    """
    try:
        import folder_paths  # ComfyUI 运行时自带的模块

        return folder_paths.get_output_directory()
    except ImportError:
        return os.path.join(os.getcwd(), "output")


def resolve_save_path(raw_path: str) -> str:
    """
    解析用户填写的 save_path，支持三种写法：
    1. 绝对路径 —— Windows 风格（C:\\xxx、\\\\server\\share）或者
       Linux/Mac 风格（/home/xxx）。会校验路径风格是否和当前运行
       ComfyUI 的系统匹配，不匹配直接报错提示。
    2. 相对路径 —— 以 ComfyUI 默认的 output 目录为基准进行拼接，
       支持用 ".." 表示上级目录（比如 "../other_dir" 就是 output
       目录的上一级下的 other_dir）。
    3. 留空 —— 直接使用 ComfyUI 默认的 output 目录本身。

    无论哪种写法，都会把路径里的分隔符统一成当前系统习惯的样子
    （Windows 下用 "\\"，Linux/Mac 下用 "/"），这样用户不管习惯用
    "/" 还是 "\\" 写相对路径，在当前系统上都能正确解析。
    """
    path = (raw_path or "").strip().strip('"').strip("'")
    current_is_windows = platform.system().lower() == "windows"

    is_win_abs = _is_windows_style_path(path)
    is_posix_abs = _is_posix_style_path(path)

    if is_win_abs or is_posix_abs:
        # ---------------- 绝对路径分支 ----------------
        if is_win_abs and not current_is_windows:
            raise ValueError(
                "检测到 Windows 风格的绝对路径「{}」，但当前 ComfyUI 运行在 {} 系统上，"
                "无法直接使用该路径。请改填 Linux/Mac 风格的绝对路径，"
                "或者改用相对路径（相对于 ComfyUI 的 output 目录）。".format(
                    path, platform.system()
                )
            )
        if is_posix_abs and current_is_windows:
            raise ValueError(
                "检测到 Linux/Mac 风格的绝对路径「{}」，但当前 ComfyUI 运行在 Windows 系统上，"
                "无法直接使用该路径。请改填形如 C:\\xxx 的绝对路径，"
                "或者改用相对路径（相对于 ComfyUI 的 output 目录）。".format(path)
            )

        if current_is_windows:
            path = path.replace("/", "\\")
        else:
            path = path.replace("\\", "/")

        return os.path.normpath(path)

    # ---------------- 相对路径分支（含留空）----------------
    # 统一分隔符：这样无论用户写 "sub/dir"、"sub\\dir" 还是
    # "../sibling_dir"，在当前系统上都能被正确当成路径分段来解析。
    if current_is_windows:
        rel = path.replace("/", "\\")
    else:
        rel = path.replace("\\", "/")

    base_dir = _get_comfyui_output_dir()
    target = os.path.join(base_dir, rel) if rel != "" else base_dir

    # normpath 会自动把 ".." 这种上级目录标记折叠掉，
    # 比如 base_dir/sub/../other -> base_dir/other
    return os.path.normpath(target)


# --------------------------------------------------------------------------
# 文件命名：必填前缀 + 覆盖 / 不覆盖时的自动编号
# --------------------------------------------------------------------------
def build_target_path(save_dir, prefix, ext, overwrite, index=None):
    if prefix is None or prefix.strip() == "":
        raise ValueError("filename_prefix（文件名前缀）为必填项，不能为空。")

    prefix = prefix.strip()
    suffix = "_{:05d}".format(index) if index is not None else ""
    target = os.path.join(save_dir, "{}{}.{}".format(prefix, suffix, ext))

    if overwrite:
        return target

    if not os.path.exists(target):
        return target

    counter = 1
    while True:
        candidate = os.path.join(
            save_dir, "{}{}_{:03d}.{}".format(prefix, suffix, counter, ext)
        )
        if not os.path.exists(candidate):
            return candidate
        counter += 1


def normalize_format(file_format, candidates, default_ext):
    """
    把用户传入的字符串格式（可能带点、可能大小写不一致）规范化，
    如果不在该数据类型支持的列表里，就回退到 default_ext 并打印提示。
    """
    if not file_format:
        return default_ext
    ext = file_format.strip().lower().lstrip(".")
    if ext in candidates:
        return ext
    print(
        "[SaveAnyMedia] file_format「{}」不适用于当前数据类型，"
        "已自动回退为「{}」。支持的格式: {}".format(
            file_format, default_ext, candidates
        )
    )
    return default_ext


class SaveAnyMedia:
    """
    通用保存节点：根据实际连接的输入（text / image / audio / video），
    把数据保存到用户指定的绝对路径下。可以同时连接多种类型，
    节点会按类型分别保存。
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                # 下面四个参数都是普通 widget：可以直接在节点上填写 /
                # 勾选 / 选择，不连线也能跑；想连线的话，在节点上对应
                # 输入名字右键 ->"Convert widget to input"即可转成插槽，
                # 之后也能再右键转回 widget。
                "save_path": (
                    "STRING",
                    {"default": "", "multiline": False},
                ),
                "filename_prefix": (
                    "STRING",
                    {"default": "ComfyUI_output", "multiline": False},
                ),
                "overwrite": (
                    "BOOLEAN",
                    {"default": False},
                ),
                "file_format": (
                    ALL_EXTS,
                    {"default": "png"},
                ),
            },
            "optional": {
                "text": ("STRING", {"multiline": True, "default": ""}),
                "image": ("IMAGE",),
                "audio": ("AUDIO",),
                "video": ("VIDEO",),
            },
        }

    RETURN_TYPES = ()
    FUNCTION = "save"
    OUTPUT_NODE = True
    CATEGORY = "yzytalk"

    # ----------------------------------------------------------------
    def save(
        self,
        save_path,
        filename_prefix,
        overwrite,
        file_format,
        text=None,
        image=None,
        audio=None,
        video=None,
    ):
        if text is None and image is None and audio is None and video is None:
            raise ValueError(
                "请至少给 text / image / audio / video 中的一个输入连上数据。"
            )

        save_dir = resolve_save_path(save_path)
        os.makedirs(save_dir, exist_ok=True)

        saved_files = []

        if text is not None:
            ext = normalize_format(file_format, TEXT_EXTS, "txt")
            saved_files += self._save_text(save_dir, filename_prefix, ext, overwrite, text)

        if image is not None:
            ext = normalize_format(file_format, IMAGE_EXTS, "png")
            saved_files += self._save_image(save_dir, filename_prefix, ext, overwrite, image)

        if audio is not None:
            ext = normalize_format(file_format, AUDIO_EXTS, "wav")
            saved_files += self._save_audio(save_dir, filename_prefix, ext, overwrite, audio)

        if video is not None:
            ext = normalize_format(file_format, VIDEO_EXTS, "mp4")
            saved_files += self._save_video(save_dir, filename_prefix, ext, overwrite, video)

        print("[SaveAnyMedia] 已保存 {} 个文件:\n  ".format(len(saved_files)) + "\n  ".join(saved_files))
        return {"ui": {"text": ["\n".join(saved_files)]}}

    # ----------------------------------------------------------------
    def _save_text(self, save_dir, prefix, ext, overwrite, text):
        target = build_target_path(save_dir, prefix, ext, overwrite)

        if ext == "json":
            try:
                data = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                data = {"text": text}
            with open(target, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        else:
            with open(target, "w", encoding="utf-8") as f:
                f.write(text)

        return [target]

    # ----------------------------------------------------------------
    def _save_image(self, save_dir, prefix, ext, overwrite, image):
        if Image is None:
            raise RuntimeError("未安装 Pillow，无法保存图片，请先 pip install pillow")

        arr = image
        if torch is not None and isinstance(arr, torch.Tensor):
            arr = arr.detach().cpu().numpy()
        arr = np.clip(arr, 0.0, 1.0)

        if arr.ndim == 3:
            arr = arr[None, ...]
        batch = arr.shape[0]

        save_ext = "jpeg" if ext == "jpg" else ext
        results = []
        for i in range(batch):
            frame = (arr[i] * 255.0).round().astype(np.uint8)
            pil_img = Image.fromarray(frame)
            if save_ext in ("jpeg",) and pil_img.mode == "RGBA":
                pil_img = pil_img.convert("RGB")

            idx = i if batch > 1 else None
            target = build_target_path(save_dir, prefix, ext, overwrite, index=idx)

            save_kwargs = {}
            if save_ext == "png":
                save_kwargs["compress_level"] = 4
            elif save_ext == "jpeg":
                save_kwargs["quality"] = 95

            pil_img.save(target, format=save_ext.upper(), **save_kwargs)
            results.append(target)

        return results

    # ----------------------------------------------------------------
    def _save_audio(self, save_dir, prefix, ext, overwrite, audio):
        try:
            import torchaudio
        except ImportError:
            raise RuntimeError(
                "未安装 torchaudio，无法保存音频，请先 pip install torchaudio"
            )

        waveform = audio["waveform"]
        sample_rate = audio["sample_rate"]

        wf = waveform
        if torch is not None and not isinstance(wf, torch.Tensor):
            wf = torch.tensor(wf)

        if wf.ndim == 3:
            batch = wf.shape[0]
        else:
            wf = wf.unsqueeze(0)
            batch = 1

        results = []
        for i in range(batch):
            single = wf[i].detach().cpu()
            idx = i if batch > 1 else None
            target = build_target_path(save_dir, prefix, ext, overwrite, index=idx)

            try:
                if ext == "wav":
                    torchaudio.save(target, single, sample_rate)
                else:
                    torchaudio.save(target, single, sample_rate, format=ext)
            except Exception as e:
                raise RuntimeError(
                    "保存音频格式「{}」失败: {}\n"
                    "提示: mp3 / ogg 这类格式可能需要系统装有 ffmpeg 或相应解码后端。".format(
                        ext, e
                    )
                )
            results.append(target)

        return results

    # ----------------------------------------------------------------
    def _save_video(self, save_dir, prefix, ext, overwrite, video):
        target = build_target_path(save_dir, prefix, ext, overwrite)

        # 方案一：ComfyUI 较新版本自带的原生 VIDEO 类型
        try:
            from comfy_api.util import VideoContainer, VideoCodec

            if hasattr(video, "save_to"):
                container_map = {
                    "mp4": VideoContainer.MP4,
                    "webm": VideoContainer.AUTO,  # 部分版本 webm 仍需用 AUTO
                }
                container = container_map.get(ext, VideoContainer.AUTO)
                video.save_to(target, format=container, codec=VideoCodec.AUTO)
                return [target]
        except ImportError:
            pass

        # 方案二：兜底——如果拿到的其实是别的节点给的"视频文件路径"字符串
        # （比如一些第三方视频节点，或老版本 ComfyUI 没有原生 VIDEO 类型时，
        # 你可以在它们和本节点之间接一个字符串转换，把路径当字符串传进来）
        if isinstance(video, str) and os.path.isfile(video):
            import shutil

            shutil.copyfile(video, target)
            return [target]

        raise RuntimeError(
            "无法保存视频：当前 ComfyUI 版本没有提供 comfy_api.util / "
            "comfy_api.input_impl 这套原生 VIDEO 接口，且传入的 video 也不是"
            "一个可识别的已存在文件路径。\n"
            "建议: 升级 ComfyUI 到支持原生 VIDEO 类型的版本，或改用 "
            "ComfyUI-VideoHelperSuite 等专用视频保存节点。"
        )


# --------------------------------------------------------------------------
# 仅用于单独测试本文件时使用。
# 实际集成到别的插件仓库时，不要直接复制这两个字典去覆盖对方的
# __init__.py，而是把 "SaveAnyMedia": SaveAnyMedia 这一条目合并进去，
# 详见聊天里的集成步骤说明。
# --------------------------------------------------------------------------
NODE_CLASS_MAPPINGS = {
    "SaveAnyMedia": SaveAnyMedia,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SaveAnyMedia": "保存文件 (文本/图片/音频/视频)",
}
