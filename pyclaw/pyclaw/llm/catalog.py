"""对话可选模型和按模型归集的本地用量。"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import time
import urllib.parse
from contextlib import closing
from copy import copy, deepcopy
from pathlib import Path

from ..agent.types import RunResult
from ..config import Config
from . import build_provider
from .base import LLMProvider
from .message_media import message_references_images
from .openai_compat import OpenAICompatProvider
from .model_directory import find_provider, provider_catalog
from .secrets import ModelSecrets


class ModelCatalog:
    # 从网关配置读取默认模型、已接入模型和优先选择。
    def __init__(self, config: Config, secrets: ModelSecrets | None = None):
        self.config = config
        self.secrets = secrets or ModelSecrets(config.home)
        self.items: dict[str, dict] = {}
        self._load()

    # 重新读取配置里的可选模型和已经接入的模型。
    def _load(self) -> None:
        config = self.config
        self.items = {
            "default": {
                "id": "default", "provider": config.provider_name, "model": config.model,
                "name": "当前网关默认", "vision": False, "generative": False, "region": "",
            },
        }
        for item in config.get("models.selectable", []) or []:
            self._add_configured(item, configured=True)
        for item in config.get("models.connections", []) or []:
            self._add_configured(item, configured=False)

    def _add_configured(self, item: dict, *, configured: bool) -> None:
        if not isinstance(item, dict):
            raise ValueError("模型条目必须为对象")
        identifier, provider, model = (item.get(key) for key in ("id", "provider", "model"))
        if not all(isinstance(value, str) and value.strip() for value in (identifier, provider, model)):
            raise ValueError("模型需要配置 id、provider 和 model")
        if identifier in self.items or len(identifier) > 100:
            raise ValueError(f"模型 ID 无效或重复：{identifier}")
        if configured and provider not in self.config.get("providers", {}):
            raise ValueError(f"可选模型服务未配置：{provider}")
        preset = self._preset(provider, model)
        self.items[identifier] = {
            "id": identifier,
            "provider": provider,
            "model": model,
            "name": str(item.get("name") or (preset or {}).get("name") or model),
            "vision": bool(item.get("vision") if "vision" in item else (preset or {}).get("vision")),
            "generative": bool(
                item.get("generative") if "generative" in item else (preset or {}).get("generative")
            ),
            "region": str(item.get("region") or (find_provider(provider) or {}).get("region") or ""),
            "standard_reasoning": item.get("standard_reasoning") is True,
        }

    @staticmethod
    def _preset(provider: str, model: str) -> dict | None:
        spec = find_provider(provider)
        if not spec:
            return None
        return next((item for item in spec["models"] if item["id"] == model), None)

    # 给界面的目录、已接入模型和两项优先选择。不返回密钥。
    def _priority(self) -> dict[str, str]:
        raw = self.config.get("models.priority") or {}
        chat = raw.get("chat") if raw.get("chat") in self.items else "default"
        image_gen = raw.get("image_gen") if raw.get("image_gen") in self.items else ""
        return {"chat": chat, "image_gen": image_gen}

    def snapshot(self) -> dict:
        priority = self._priority()
        chat = priority["chat"]
        connected = {item["provider"] for item in self.items.values() if item["id"] != "default"}
        catalog = []
        for item in provider_catalog():
            catalog.append({
                **item,
                "connected": item["id"] in connected or item["id"] == "custom",
                "key_set": self.secrets.has(item["id"]) or bool(
                    item["id"] != "custom" and self._saved_key(item["id"])
                ),
            })
        managed = {item["id"] for item in self.config.get("models.connections", []) or []}
        models = []
        for item in self.items.values():
            provider = item["provider"]
            spec = self.config.get(f"providers.{provider}") or {}
            models.append({
                **item,
                "reasoning_levels": self.reasoning_levels(item["id"]),
                "managed_connection": item["id"] in managed,
                "key_set": self.secrets.has(provider) or bool(self._saved_key(provider)),
                "base_url": spec.get("base_url", ""),
            })
        return {
            "models": models,
            "catalog": catalog,
            "priority": priority,
        }

    # 只读取该服务明确配置的密钥或环境变量。
    def _saved_key(self, provider: str) -> str:
        spec = (self.config.get("providers") or {}).get(provider) or {}
        return str(spec.get("api_key") or os.environ.get(spec.get("api_key_env") or "", ""))

    # 校验客户端指定的模型，公开信息只包含显示和路由字段。
    def get(self, identifier: str) -> dict[str, str]:
        if identifier == "image_gen":
            image_gen = (self.snapshot()["priority"] or {}).get("image_gen")
            if not image_gen:
                raise ValueError("还没有设置默认生图/视频模型")
            identifier = image_gen
        if identifier not in self.items:
            raise ValueError("该模型不在此网关的可用清单中")
        return self.items[identifier]

    # 根据消息是否含图，自动选用支持看图的已接入模型（兼容旧配置的 vision 备用项）。
    def resolve_for_message(self, model_id: str, message: str) -> str:
        if not message_references_images(message):
            return model_id
        if model_id not in self.items:
            return model_id
        if self.items[model_id].get("vision"):
            return model_id
        raw = self.config.get("models.priority") or {}
        fallback = raw.get("image_input") or raw.get("vision") or ""
        if (
            isinstance(fallback, str)
            and fallback in self.items
            and self.items[fallback].get("vision")
        ):
            return fallback
        raise ValueError(
            "消息里含有图片，但当前对话模型不支持看图。请在设置里换用支持图文的对话模型。"
        )

    # 保存一个用户选择的主流模型，并把密钥留在本机。
    def connect(self, data: dict) -> dict:
        provider_id = str(data.get("provider") or "").strip()
        spec = find_provider(provider_id)
        if spec is None:
            raise ValueError("请从目录中选择模型服务")
        model = str(data.get("model") or "").strip()
        if not model or len(model) > 120 or any(char.isspace() for char in model):
            raise ValueError("请填写模型 ID")
        preset = self._preset(provider_id, model)
        if preset is None and not spec.get("custom_model") and not data.get("custom"):
            known = "、".join(item["id"] for item in spec["models"]) or "接入点 ID"
            raise ValueError(f"这个服务的模型请从清单选择，或勾选自定义。可选：{known}")
        vision = bool(preset["vision"]) if preset else bool(data.get("vision"))
        generative = bool(preset.get("generative")) if preset else bool(data.get("generative"))
        base_url = str(spec["base_url"] or data.get("base_url") or "").strip()
        if provider_id == "custom":
            base_url = str(data.get("base_url") or "").strip()
        self._check_base_url(base_url)
        secret = str(data.get("api_key") or "")
        if len(secret) > 4096 or "\n" in secret or "\r" in secret:
            raise ValueError("密钥格式无效")
        stored_provider = provider_id
        if provider_id == "custom":
            host = urllib.parse.urlparse(base_url).hostname.replace(".", "-").replace(":", "-")
            legacy_provider = "custom-" + host
            clean_url = base_url.rstrip("/")
            previous_url = self.config.get(f"providers.{legacy_provider}.base_url") or ""
            if clean_url == previous_url.rstrip("/"):
                stored_provider = legacy_provider
            else:
                digest = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:12]
                stored_provider = f"custom-{host[:30]}-{digest}"
        identifier = self._connection_id(stored_provider, model)
        if identifier in self.items:
            raise ValueError("这个模型已经接入，可在已接入列表中更换密钥")
        if secret:
            self.secrets.put(stored_provider, secret.strip())
        elif not spec.get("key_optional") and not self.secrets.has(stored_provider) and not self._saved_key(stored_provider):
            env_name = spec.get("api_key_env")
            if not (env_name and os.environ.get(env_name)):
                hint = f"（或先设置环境变量 {env_name}）" if env_name else ""
                raise ValueError("请填写 API Key" + hint)
        name = (preset or {}).get("name") or model
        entry = {
            "id": identifier, "provider": stored_provider, "model": model, "name": name,
            "vision": vision, "generative": generative, "region": spec["region"],
            "standard_reasoning": data.get("standard_reasoning") is True,
        }
        providers = dict(self.config.get("providers") or {})
        current = dict(providers.get(stored_provider) or {})
        current.update({"type": "openai", "base_url": base_url})
        if spec.get("api_key_env"):
            current["api_key_env"] = spec["api_key_env"]
        if spec.get("key_optional") and not current.get("api_key"):
            current["api_key"] = "ollama"
        self.config.set(f"providers.{stored_provider}", current)
        connections = [dict(item) for item in (self.config.get("models.connections") or [])]
        connections.append(entry)
        self.config.set("models.connections", connections)
        self.config.save()
        self.items[identifier] = entry
        return self.snapshot()

    # 查看已接入模型支持的逐轮推理档位。
    def reasoning_levels(self, identifier: str) -> list[str]:
        entry = self.get(identifier)
        provider, model = entry["provider"], entry["model"].lower()
        if entry.get("standard_reasoning"):
            return ["low", "medium", "high"]
        if provider == "openai" and model.startswith(("gpt-5", "gpt-6", "o3", "o4-mini")):
            return ["low", "medium", "high"]
        if provider == "openrouter" and model.startswith((
            "openai/gpt-5", "openai/gpt-6", "openai/o3", "openai/o4-mini",
            "anthropic/claude-sonnet-4.5", "anthropic/claude-opus-4.5",
        )):
            return ["low", "medium", "high"]
        return []

    # 校验所选模型能够使用这次请求的推理档位。
    def validate_reasoning(self, identifier: str, effort: str) -> None:
        if not isinstance(effort, str) or (effort and effort not in self.reasoning_levels(identifier)):
            raise ValueError("该模型不支持所选推理深度")

    # 更换已接入服务的密钥，该服务下的模型共用新密钥。
    def rotate_key(self, identifier: str, key: str) -> dict:
        if not any(row.get("id") == identifier for row in self.config.get("models.connections", []) or []):
            raise ValueError("请选择在工作台接入的模型")
        if not isinstance(key, str) or not key.strip() or len(key) > 4096 or "\r" in key or "\n" in key:
            raise ValueError("请填写有效的 API Key")
        self.secrets.put(self.get(identifier)["provider"], key.strip())
        return self.snapshot()

    # 移除已接入的模型。网关默认模型和配置文件里的可选项保留。
    def disconnect(self, identifier: str) -> dict:
        entry = self.items.get(identifier)
        connections = [dict(item) for item in (self.config.get("models.connections") or [])]
        if entry is None or not any(item.get("id") == identifier for item in connections):
            raise ValueError("只能移除在这里接入的模型")
        connections = [item for item in connections if item.get("id") != identifier]
        self.config.set("models.connections", connections)
        if not any(item.get("provider") == entry["provider"] for item in connections):
            self.secrets.delete(entry["provider"])
        priority = dict(self.config.get("models.priority") or {})
        if priority.get("chat") == identifier:
            priority["chat"] = "default"
        for key in ("image_gen", "image_input", "vision"):
            if priority.get(key) == identifier:
                priority[key] = ""
        self.config.set("models.priority", priority)
        self.config.save()
        self._load()
        return self.snapshot()

    # 记住优先对话模型和默认生图/视频模型。
    def set_priority(self, data: dict) -> dict:
        current = self.snapshot()["priority"]
        chat = data.get("chat", current["chat"])
        image_gen = data.get("image_gen", current.get("image_gen", ""))
        if not isinstance(chat, str) or chat not in self.items:
            raise ValueError("优先对话模型不在已接入清单中")
        if image_gen in (None, ""):
            image_gen = ""
        elif not isinstance(image_gen, str) or image_gen not in self.items:
            raise ValueError("默认生图/视频模型需要是已接入的模型")
        priority = dict(self.config.get("models.priority") or {})
        priority.update(chat=chat, image_gen=image_gen)
        self.config.set("models.priority", priority)
        self.config.save()
        return self.snapshot()

    @staticmethod
    def _connection_id(provider: str, model: str) -> str:
        raw = f"{provider}-{model}"
        safe = "".join(char if char.isalnum() or char in "-._" else "-" for char in raw).strip("-")[:80]
        if not safe:
            raise ValueError("模型 ID 无效")
        return safe

    @staticmethod
    def _check_base_url(url: str) -> None:
        try:
            parsed = urllib.parse.urlsplit(url)
        except ValueError as exc:
            raise ValueError("接口地址无效") from exc
        host = parsed.hostname or ""
        local = host in {"127.0.0.1", "localhost", "::1"}
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not host:
            raise ValueError("接口地址无效")
        if parsed.scheme == "https" or (parsed.scheme == "http" and local):
            return
        raise ValueError("接口地址需要是 HTTPS，本机服务可以使用 http://127.0.0.1")

    # 为单次运行创建指定模型，默认选择继续复用运行时的模型。
    def provider(self, identifier: str, default: LLMProvider, effort: str = "") -> LLMProvider:
        self.validate_reasoning(identifier, effort)
        provider = self._provider(identifier, default)
        official_reasoning = self.get(identifier)["provider"] == "openai" and self.reasoning_levels(identifier)
        if isinstance(provider, OpenAICompatProvider) and (effort or official_reasoning):
            provider = copy(provider)
            if effort:
                provider.extra_body = {**provider.extra_body, "reasoning_effort": effort}
            provider.use_reasoning_limits = bool(official_reasoning)
        return provider

    # 解析模型和该服务当前的密钥，生成请求使用的提供方。
    def _provider(self, identifier: str, default: LLMProvider) -> LLMProvider:
        entry = self.get(identifier)
        if entry["id"] == "default" and not self.secrets.has(entry["provider"]):
            return default
        config = Config(deepcopy(self.config.raw), self.config.home, self.config.paths.config_file)
        config.set("agent.provider", entry["provider"])
        config.set("agent.model", entry["model"])
        secret = self.secrets.get(entry["provider"])
        connected = any(
            row.get("id") == identifier for row in self.config.get("models.connections", []) or []
        )
        if connected:
            return build_provider(config, bound_key=secret or self._saved_key(entry["provider"]))
        return build_provider(config, bound_key=secret or None)


class ModelUsage:
    # 打开持久化用量数据库，按时间和模型建立查询索引。
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS model_usage (
                    ts INTEGER NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
                    calls INTEGER NOT NULL, estimated INTEGER NOT NULL,
                    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                    failed INTEGER NOT NULL
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS model_usage_ts ON model_usage(ts)")

    # 记下实际发起过模型调用的运行，保留估算标志。
    def record(self, model: dict[str, str], result: RunResult) -> None:
        if not result.model_calls:
            return
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("INSERT INTO model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                int(time.time()), model["provider"], model["model"], result.model_calls,
                result.estimated_model_calls, result.input_tokens, result.output_tokens,
                int(bool(result.error or result.aborted)),
            ))

    # 返回当前账户在指定时间范围内按服务和模型汇总的用量。
    def summary(self, days: int) -> list[dict]:
        threshold = int(time.time()) - days * 86400 if days else 0
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT provider, model, COUNT(*) AS requests, SUM(calls) AS calls,
                       SUM(estimated) AS estimated_calls, SUM(input_tokens) AS input_tokens,
                       SUM(output_tokens) AS output_tokens, SUM(failed) AS failed
                FROM model_usage WHERE ts >= ?
                GROUP BY provider, model
                ORDER BY requests DESC, provider, model
            """, (threshold,))
            return [dict(row) for row in rows]
