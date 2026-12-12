"""桌面听写，Windows 使用系统语音引擎。"""

from __future__ import annotations

import os
import subprocess


# 用 Windows 已安装的听写引擎识别一段麦克风输入。
def _transcribe_windows(language: str) -> str:
    script = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$recognizers = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
$match = $recognizers | Where-Object { $_.Culture.Name -eq $env:PYCLAW_DICTATION_LANGUAGE } | Select-Object -First 1
if (-not $match) { exit 3 }
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($match)
try {
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.SetInputToDefaultAudioDevice()
    $result = $engine.Recognize([TimeSpan]::FromSeconds(12))
    if ($result) { [Console]::Write($result.Text) }
} finally {
    $engine.Dispose()
}
"""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "PYCLAW_DICTATION_LANGUAGE": language},
            capture_output=True, encoding="utf-8", errors="replace", timeout=35,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return ""
    except OSError as exc:
        raise RuntimeError("无法启动系统听写，可聚焦输入框后按 Win+H。") from exc
    if result.returncode == 3:
        raise RuntimeError(f"系统缺少 {language} 语音识别引擎，可聚焦输入框后按 Win+H。")
    if result.returncode:
        raise RuntimeError("系统听写无法使用，请检查默认麦克风和麦克风访问权限。")
    return result.stdout.strip()


# 识别一段语音并将文本交回输入栏。
def transcribe_microphone(*, language: str = "zh-CN") -> str:
    if os.name == "nt":
        return _transcribe_windows(language)
    try:
        import speech_recognition as sr
    except ImportError as exc:
        raise RuntimeError(
            "语音输入需要安装：uv sync --extra desktop-voice\n"
            "（或 pip install SpeechRecognition PyAudio）\n"
            "也可在输入框聚焦后按 Win+H 使用系统听写。"
        ) from exc
    recognizer = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.25)
            audio = recognizer.listen(source, timeout=12, phrase_time_limit=90)
    except OSError as exc:
        raise RuntimeError(f"无法使用麦克风：{exc}") from exc
    try:
        return recognizer.recognize_google(audio, language=language).strip()
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as exc:
        raise RuntimeError(f"在线识别暂不可用：{exc}") from exc