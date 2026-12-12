"""国内外主流模型目录（OpenAI 兼容 Chat Completions）。

对照各厂商公开 API 型号整理（约 2026-12）。厂商会退役/更名：
- 未列出的 ID 用「其他模型 ID」或「自定义接口」
- 百炼/方舟等工作区专属 base_url 请在接入时修改「接口地址」
- config.json 的 models.selectable 可追加自定义条目
"""

from __future__ import annotations


def _model(model_id: str, name: str, *, vision: bool = False, generative: bool = False) -> dict:
    row: dict = {"id": model_id, "name": name, "vision": vision}
    if generative:
        row["generative"] = True
    return row


DIRECTORY: tuple[dict, ...] = (
    # ── 国内直连 ──
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "region": "domestic",
        "base_url": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "models": (
            _model("deepseek-flash", "DeepSeek V4.1 Flash", vision=True),
            _model("deepseek-v4-pro", "DeepSeek V4 Pro"),
            _model("deepseek-v4-flash", "DeepSeek V4 Flash（兼容名→V4.1 Flash）", vision=True),
        ),
    },
    {
        "id": "qwen",
        "name": "通义千问 · 百炼",
        "region": "domestic",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_env": "DASHSCOPE_API_KEY",
        "models": (
            _model("qwen3.8-max", "Qwen3.8 Max"),
            _model("qwen3.8-flash", "Qwen3.8 Flash"),
            _model("qwen3.7-max", "Qwen3.7 Max"),
            _model("qwen3.7-plus", "Qwen3.7 Plus"),
            _model("qwen3.7-flash", "Qwen3.7 Flash"),
            _model("qwen3.6-plus", "Qwen3.6 Plus"),
            _model("qwen3.6-flash", "Qwen3.6 Flash"),
            _model("qwen3-coder-plus", "Qwen3 Coder Plus"),
            _model("qwen-max", "Qwen Max"),
            _model("qwen-plus", "Qwen Plus"),
            _model("qwen-turbo", "Qwen Turbo"),
            _model("qwen-long", "Qwen Long"),
            _model("qwen-vl-max", "Qwen VL Max", vision=True),
            _model("qwen-vl-plus", "Qwen VL Plus", vision=True),
            _model("wan2.5-t2i-preview", "万相 · 文生图", generative=True),
            _model("wan2.5-i2v-preview", "万相 · 图生视频", generative=True),
            _model("kimi-k3.1-pro", "Kimi K3.1 Pro（百炼托管）", vision=True),
            _model("kimi-k3", "Kimi K3（百炼托管）", vision=True),
        ),
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM",
        "region": "domestic",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "api_key_env": "ZHIPU_API_KEY",
        "models": (
            _model("glm-5.4", "GLM-5.4", vision=True),
            _model("glm-5.3-flash", "GLM-5.3 Flash", vision=True),
            _model("glm-5.3-flashx", "GLM-5.3 FlashX", vision=True),
            _model("glm-5.2", "GLM-5.2"),
            _model("glm-5-turbo", "GLM-5 Turbo"),
            _model("glm-4.7", "GLM-4.7"),
            _model("glm-4.7-flash", "GLM-4.7 Flash"),
            _model("glm-4.7-flashx", "GLM-4.7 FlashX"),
            _model("glm-4.6v", "GLM-4.6V", vision=True),
            _model("glm-4.6v-flash", "GLM-4.6V Flash", vision=True),
            _model("glm-4.5-air", "GLM-4.5 Air"),
            _model("glm-4.5-flash", "GLM-4.5 Flash"),
            _model("glm-4.5v", "GLM-4.5V", vision=True),
        ),
    },
    {
        "id": "moonshot",
        "name": "Kimi · 月之暗面",
        "region": "domestic",
        "base_url": "https://api.moonshot.cn/v1",
        "api_key_env": "MOONSHOT_API_KEY",
        "models": (
            _model("kimi-k3.1-pro", "Kimi K3.1 Pro", vision=True),
            _model("kimi-k3.1-pro-highspeed", "Kimi K3.1 Pro 高速", vision=True),
            _model("kimi-k3", "Kimi K3", vision=True),
            _model("kimi-k2.7-code", "Kimi K2.7 Code"),
            _model("kimi-k2.7-code-highspeed", "Kimi K2.7 Code 高速"),
            _model("kimi-k2.6", "Kimi K2.6", vision=True),
        ),
    },
    {
        "id": "doubao",
        "name": "豆包 · 火山方舟",
        "region": "domestic",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "api_key_env": "ARK_API_KEY",
        "custom_model": True,
        "models": (
            _model("ep-xxxxxxxx", "推理接入点 ID（在方舟控制台复制）"),
        ),
    },
    {
        "id": "siliconflow",
        "name": "硅基流动",
        "region": "domestic",
        "base_url": "https://api.siliconflow.cn/v1",
        "api_key_env": "SILICONFLOW_API_KEY",
        "models": (
            _model("deepseek-ai/DeepSeek-V4.1-Flash", "DeepSeek V4.1 Flash"),
            _model("deepseek-ai/DeepSeek-V4-Flash", "DeepSeek V4 Flash"),
            _model("deepseek-ai/DeepSeek-V4-Pro", "DeepSeek V4 Pro"),
            _model("deepseek-ai/DeepSeek-V3.2", "DeepSeek V3.2"),
            _model("Qwen/Qwen3.8-27B", "Qwen3.8 27B"),
            _model("Qwen/Qwen3.6-35B-A3B", "Qwen3.6 35B MoE"),
            _model("zai-org/GLM-5.2", "GLM-5.2"),
            _model("zai-org/GLM-4.7", "GLM-4.7"),
            _model("moonshotai/Kimi-K2.7-Code", "Kimi K2.7 Code"),
            _model("moonshotai/Kimi-K2.5", "Kimi K2.5"),
            _model("MiniMaxAI/MiniMax-M2.5", "MiniMax M2.5"),
            _model("Qwen/Qwen2.5-72B-Instruct", "Qwen2.5 72B"),
        ),
    },
    {
        "id": "minimax",
        "name": "MiniMax",
        "region": "domestic",
        "base_url": "https://api.minimax.chat/v1",
        "api_key_env": "MINIMAX_API_KEY",
        "models": (
            _model("MiniMax-M2.5", "MiniMax M2.5"),
            _model("MiniMax-M2", "MiniMax M2"),
            _model("MiniMax-Text-01", "MiniMax Text 01"),
            _model("abab6.5s-chat", "ABAB 6.5s Chat"),
        ),
    },
    {
        "id": "yi",
        "name": "零一万物",
        "region": "domestic",
        "base_url": "https://api.lingyiwanwu.com/v1",
        "api_key_env": "YI_API_KEY",
        "models": (
            _model("yi-large", "Yi Large"),
            _model("yi-lightning", "Yi Lightning"),
            _model("yi-vision-v2", "Yi Vision v2", vision=True),
        ),
    },
    {
        "id": "stepfun",
        "name": "阶跃星辰",
        "region": "domestic",
        "base_url": "https://api.stepfun.com/v1",
        "api_key_env": "STEP_API_KEY",
        "models": (
            _model("step-3", "Step 3"),
            _model("step-2-16k", "Step 2 16K"),
            _model("step-1v-8k", "Step 1V", vision=True),
        ),
    },
    {
        "id": "hunyuan",
        "name": "腾讯混元",
        "region": "domestic",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "api_key_env": "HUNYUAN_API_KEY",
        "models": (
            _model("hunyuan-turbos-latest", "混元 TurboS"),
            _model("hunyuan-t1-latest", "混元 T1"),
            _model("hunyuan-large", "混元 Large"),
            _model("hunyuan-vision", "混元 Vision", vision=True),
        ),
    },
    {
        "id": "baichuan",
        "name": "百川",
        "region": "domestic",
        "base_url": "https://api.baichuan-ai.com/v1",
        "api_key_env": "BAICHUAN_API_KEY",
        "models": (
            _model("Baichuan4-Turbo", "Baichuan 4 Turbo"),
            _model("Baichuan-M2", "Baichuan M2"),
        ),
    },
    {
        "id": "spark",
        "name": "讯飞星火",
        "region": "domestic",
        "base_url": "https://spark-api-open.xf-yun.com/v1",
        "api_key_env": "SPARK_API_KEY",
        "custom_model": True,
        "models": (
            _model("generalv4", "星火 4.0（以控制台 domain 为准）"),
            _model("generalv3.5", "星火 3.5"),
        ),
    },
    # ── 海外 / 国际 ──
    {
        "id": "openai",
        "name": "OpenAI",
        "region": "overseas",
        "base_url": "https://api.openai.com/v1",
        "api_key_env": "OPENAI_API_KEY",
        "models": (
            _model("gpt-6.2-sol", "GPT-6.2 Sol"),
            _model("gpt-6.2-astra", "GPT-6.2 Astra", vision=True),
            _model("gpt-6.1-terra", "GPT-6.1 Terra", vision=True),
            _model("gpt-6-luna", "GPT-6 Luna"),
            _model("gpt-5.6-sol", "GPT-5.6 Sol"),
            _model("gpt-5.6-terra", "GPT-5.6 Terra", vision=True),
            _model("gpt-5.6-luna", "GPT-5.6 Luna"),
            _model("gpt-5.2", "GPT-5.2"),
            _model("gpt-5.1", "GPT-5.1"),
            _model("gpt-5", "GPT-5"),
            _model("gpt-5-mini", "GPT-5 mini"),
            _model("gpt-4.1", "GPT-4.1（将逐步退役）", vision=True),
            _model("gpt-4.1-mini", "GPT-4.1 mini（将逐步退役）", vision=True),
            _model("gpt-4o", "GPT-4o（将逐步退役）", vision=True),
            _model("gpt-4o-mini", "GPT-4o mini（将逐步退役）", vision=True),
            _model("gpt-image-1", "GPT Image 1 · 生图", generative=True),
            _model("dall-e-3", "DALL·E 3 · 生图", generative=True),
        ),
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "region": "overseas",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key_env": "GEMINI_API_KEY",
        "models": (
            _model("gemini-3.8-flash", "Gemini 3.8 Flash", vision=True),
            _model("gemini-3.6-flash", "Gemini 3.6 Flash", vision=True),
            _model("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite", vision=True),
            _model("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview", vision=True),
            _model("gemini-2.5-flash-lite", "Gemini 2.5 Flash Lite", vision=True),
            _model("imagen-3.0-generate-002", "Imagen 3 · 生图", generative=True),
        ),
    },
    {
        "id": "xai",
        "name": "xAI Grok",
        "region": "overseas",
        "base_url": "https://api.x.ai/v1",
        "api_key_env": "XAI_API_KEY",
        "models": (
            _model("grok-4", "Grok 4"),
            _model("grok-4-fast-reasoning", "Grok 4 Fast Reasoning"),
            _model("grok-4-fast-non-reasoning", "Grok 4 Fast"),
            _model("grok-4.1-fast-reasoning", "Grok 4.1 Fast Reasoning"),
            _model("grok-3", "Grok 3"),
            _model("grok-3-mini", "Grok 3 Mini"),
            _model("grok-code-fast-1", "Grok Code Fast"),
        ),
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "region": "overseas",
        "base_url": "https://api.mistral.ai/v1",
        "api_key_env": "MISTRAL_API_KEY",
        "models": (
            _model("mistral-large-latest", "Mistral Large"),
            _model("mistral-medium-latest", "Mistral Medium"),
            _model("mistral-small-latest", "Mistral Small"),
            _model("codestral-latest", "Codestral"),
            _model("pixtral-large-latest", "Pixtral Large", vision=True),
        ),
    },
    {
        "id": "groq",
        "name": "Groq",
        "region": "overseas",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "models": (
            _model("llama-3.3-70b-versatile", "Llama 3.3 70B"),
            _model("llama-3.1-8b-instant", "Llama 3.1 8B Instant"),
            _model("openai/gpt-oss-120b", "GPT-OSS 120B"),
            _model("openai/gpt-oss-20b", "GPT-OSS 20B"),
        ),
    },
    {
        "id": "openrouter",
        "name": "OpenRouter（聚合）",
        "region": "overseas",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "models": (
            _model("openai/gpt-6.2-sol", "OpenAI GPT-6.2 Sol"),
            _model("anthropic/claude-sonnet-4.5", "Claude Sonnet 4.5"),
            _model("google/gemini-3.8-flash", "Gemini 3.8 Flash"),
            _model("deepseek/deepseek-flash", "DeepSeek Flash"),
            _model("x-ai/grok-4", "Grok 4"),
            _model("meta-llama/llama-3.3-70b-instruct", "Llama 3.3 70B"),
        ),
    },
    {
        "id": "together",
        "name": "Together AI",
        "region": "overseas",
        "base_url": "https://api.together.xyz/v1",
        "api_key_env": "TOGETHER_API_KEY",
        "models": (
            _model("meta-llama/Meta-Llama-3.3-70B-Instruct-Turbo", "Llama 3.3 70B Turbo"),
            _model("Qwen/Qwen2.5-72B-Instruct-Turbo", "Qwen 2.5 72B Turbo"),
            _model("deepseek-ai/DeepSeek-R1", "DeepSeek R1"),
        ),
    },
    # ── 本机 ──
    {
        "id": "ollama",
        "name": "Ollama 本机",
        "region": "local",
        "base_url": "http://127.0.0.1:11434/v1",
        "key_optional": True,
        "models": (
            _model("qwen3:8b", "Qwen3 8B"),
            _model("qwen2.5:14b", "Qwen 2.5 14B"),
            _model("llama3.3", "Llama 3.3"),
            _model("deepseek-r1:7b", "DeepSeek R1 7B"),
            _model("llava", "LLaVA", vision=True),
        ),
    },
    {
        "id": "lmstudio",
        "name": "LM Studio 本机",
        "region": "local",
        "base_url": "http://127.0.0.1:1234/v1",
        "key_optional": True,
        "custom_model": True,
        "models": (),
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容接口",
        "region": "custom",
        "base_url": "",
        "custom_model": True,
        "models": (),
    },
)


def provider_catalog() -> list[dict]:
    """返回不含密钥的服务目录。"""
    rows = []
    for item in DIRECTORY:
        rows.append({
            "id": item["id"],
            "name": item["name"],
            "region": item["region"],
            "base_url": item["base_url"],
            "custom_model": bool(item.get("custom_model")),
            "key_optional": bool(item.get("key_optional")),
            "models": [dict(model) for model in item["models"]],
        })
    return rows


def find_provider(provider_id: str) -> dict | None:
    for item in DIRECTORY:
        if item["id"] == provider_id:
            return item
    return None