"""Standalone ComfyUI audio speed node.

This plugin intentionally has no dependency on Qwen3-TTS or any TTS model.
"""

from __future__ import annotations

import math
import shutil
import subprocess
from typing import List

import numpy as np
import torch
import torch.nn.functional as F


class TTSAudioSpeed:
    """Adjust audio duration while optionally preserving pitch."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "audio": ("AUDIO",),
                "speed": (
                    "FLOAT",
                    {
                        "default": 1.0,
                        "min": 0.1,
                        "max": 10.0,
                        "step": 0.1,
                        "display": "slider",
                    },
                ),
                "method": (
                    [
                        "FFmpeg (atempo) - Best for Speech",
                        "Time Stretch (Librosa)",
                        "Resampling (Pitch Shift)",
                    ],
                    {"default": "FFmpeg (atempo) - Best for Speech"},
                ),
                "channel_mode": (
                    ["Keep Original", "Force Mono", "Force Stereo"],
                    {"default": "Keep Original"},
                ),
                "n_fft": (
                    [2048, 4096, 8192],
                    {"default": 4096, "label": "Quality (Librosa only)"},
                ),
            }
        }

    RETURN_TYPES = ("AUDIO",)
    RETURN_NAMES = ("audio",)
    FUNCTION = "adjust_speed"
    CATEGORY = "yzytalk"

    @staticmethod
    def _normalise_waveform(waveform: torch.Tensor) -> torch.Tensor:
        """Convert ComfyUI audio to [batch, channels, samples]."""
        if not isinstance(waveform, torch.Tensor):
            raise TypeError("AUDIO['waveform'] must be a torch.Tensor.")

        if waveform.ndim == 1:
            waveform = waveform.unsqueeze(0).unsqueeze(0)
        elif waveform.ndim == 2:
            # A 2-D input is interpreted as [channels, samples].
            waveform = waveform.unsqueeze(0)
        elif waveform.ndim == 3:
            # Accommodate [batch, samples, channels] inputs from some nodes.
            if waveform.shape[-1] <= 8 and waveform.shape[-2] > 8:
                waveform = waveform.permute(0, 2, 1)
        else:
            raise ValueError(
                f"Unsupported waveform shape {tuple(waveform.shape)}; "
                "expected 1-D, 2-D or 3-D audio."
            )

        if waveform.shape[-1] < 1:
            raise ValueError("Input audio is empty.")
        return waveform.contiguous()

    @staticmethod
    def _apply_channel_mode(
        waveform: torch.Tensor, channel_mode: str
    ) -> torch.Tensor:
        if channel_mode == "Force Mono" and waveform.shape[1] > 1:
            waveform = waveform.mean(dim=1, keepdim=True)
        elif channel_mode == "Force Stereo" and waveform.shape[1] == 1:
            waveform = waveform.repeat(1, 2, 1)
        return waveform.contiguous()

    @staticmethod
    def _pad_and_stack(items: List[np.ndarray], channels: int) -> torch.Tensor:
        if not items:
            raise RuntimeError("Audio processing returned no samples.")

        max_samples = max(item.shape[-1] for item in items)
        output = np.zeros((len(items), channels, max_samples), dtype=np.float32)
        for index, item in enumerate(items):
            item = np.asarray(item, dtype=np.float32)
            if item.ndim == 1:
                item = item[np.newaxis, :]
            if item.shape[0] != channels:
                raise RuntimeError(
                    f"Channel count changed during processing: expected {channels}, "
                    f"got {item.shape[0]}."
                )
            output[index, :, : item.shape[-1]] = item
        return torch.from_numpy(output)

    @staticmethod
    def _atempo_chain(speed: float) -> str:
        """Build an atempo chain whose individual factors stay in [0.5, 2]."""
        remaining = float(speed)
        filters = []

        while remaining > 2.0:
            filters.append("atempo=2.0")
            remaining /= 2.0
        while remaining < 0.5:
            filters.append("atempo=0.5")
            remaining /= 0.5

        if not math.isclose(remaining, 1.0, rel_tol=1e-7, abs_tol=1e-7):
            filters.append(f"atempo={remaining:.10g}")

        return ",".join(filters) if filters else "anull"

    @classmethod
    def _ffmpeg_stretch(
        cls, waveform: torch.Tensor, sample_rate: int, speed: float
    ) -> torch.Tensor:
        ffmpeg_path = shutil.which("ffmpeg")
        if not ffmpeg_path:
            raise RuntimeError(
                "找不到 FFmpeg 可执行文件。请先安装 FFmpeg，并确保 ffmpeg 已加入系统 PATH。"
            )

        audio_np = waveform.detach().to(device="cpu", dtype=torch.float32).numpy()
        batch_results = []
        channels = audio_np.shape[1]
        filter_chain = cls._atempo_chain(speed)

        for batch_index in range(audio_np.shape[0]):
            # FFmpeg raw f32le expects interleaved samples: [samples, channels].
            interleaved = np.ascontiguousarray(audio_np[batch_index].T)
            command = [
                ffmpeg_path,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "f32le",
                "-ar",
                str(sample_rate),
                "-ac",
                str(channels),
                "-i",
                "pipe:0",
                "-af",
                filter_chain,
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ar",
                str(sample_rate),
                "-ac",
                str(channels),
                "pipe:1",
            ]

            try:
                result = subprocess.run(
                    command,
                    input=interleaved.tobytes(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )
            except subprocess.CalledProcessError as exc:
                details = exc.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"FFmpeg 变速失败：{details or exc}") from exc

            samples = np.frombuffer(result.stdout, dtype=np.float32)
            if samples.size == 0 or samples.size % channels != 0:
                raise RuntimeError("FFmpeg 输出了无效或空的音频数据。")
            batch_results.append(samples.reshape(-1, channels).T.copy())

        return cls._pad_and_stack(batch_results, channels)

    @classmethod
    def _librosa_stretch(
        cls, waveform: torch.Tensor, speed: float, n_fft: int
    ) -> torch.Tensor:
        try:
            import librosa
        except ImportError as exc:
            raise RuntimeError(
                "Librosa 模式需要额外安装 librosa：请在 ComfyUI 使用的 Python 环境中执行 pip install librosa。"
            ) from exc

        audio_np = waveform.detach().to(device="cpu", dtype=torch.float32).numpy()
        batch_results = []
        for batch_index in range(audio_np.shape[0]):
            try:
                stretched = librosa.effects.time_stretch(
                    audio_np[batch_index], rate=float(speed), n_fft=int(n_fft)
                )
            except Exception as exc:
                raise RuntimeError(f"Librosa Time Stretch 处理失败：{exc}") from exc
            batch_results.append(np.asarray(stretched, dtype=np.float32))

        return cls._pad_and_stack(batch_results, audio_np.shape[1])

    @staticmethod
    def _resample(waveform: torch.Tensor, speed: float) -> torch.Tensor:
        new_samples = max(1, int(round(waveform.shape[-1] / float(speed))))
        return F.interpolate(
            waveform.to(dtype=torch.float32),
            size=new_samples,
            mode="linear",
            align_corners=False,
        )

    def adjust_speed(self, audio, speed, method, n_fft, channel_mode):
        if not isinstance(audio, dict) or "waveform" not in audio or "sample_rate" not in audio:
            raise TypeError("输入必须是 ComfyUI AUDIO 格式，包含 waveform 和 sample_rate。")

        speed = float(speed)
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError("speed 必须是大于 0 的有限数字。")

        sample_rate = int(audio["sample_rate"])
        if sample_rate <= 0:
            raise ValueError(f"无效的采样率：{sample_rate}")

        waveform = self._normalise_waveform(audio["waveform"].clone())
        waveform = self._apply_channel_mode(waveform, channel_mode)

        if math.isclose(speed, 1.0, rel_tol=0.0, abs_tol=1e-8):
            return ({"waveform": waveform, "sample_rate": sample_rate},)

        if method.startswith("FFmpeg"):
            output = self._ffmpeg_stretch(waveform, sample_rate, speed)
        elif method.startswith("Time Stretch"):
            output = self._librosa_stretch(waveform, speed, int(n_fft))
        elif method.startswith("Resampling"):
            # This method intentionally changes pitch, matching the original option.
            output = self._resample(waveform, speed)
        else:
            raise ValueError(f"未知的变速模式：{method}")

        return ({"waveform": output.contiguous(), "sample_rate": sample_rate},)
