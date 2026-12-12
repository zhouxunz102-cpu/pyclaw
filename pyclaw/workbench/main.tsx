import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  PanelLeft,
  SquarePen,
  Images,
  Layers3,
  ChartNoAxesCombined,
  Blocks,
  Settings2,
  Search,
  ArrowUp,
  Plus,
  Mic,
  Globe,
  FileText,
  ArrowUpRight,
  Box,
  SlidersHorizontal,
  X,
  Trash2,
  Copy,
  BookOpen,
  Feather,
  AudioLines,
  Clock3,
  GalleryVerticalEnd,
} from "lucide-react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { api, fields, toast, stream, image, creative } from "./api";
import { Materials, Works, Trends } from "./library";
import { Models, Channels, Settings, Tasks, Knowledge } from "./manage";
import "./style.css";
const pages = {
  chat: ["新对话", SquarePen],
  materials: ["素材与灵感", Images],
  works: ["作品库", Layers3],
  trends: ["数据分析", ChartNoAxesCombined],
  knowledge: ["知识库", BookOpen],
  models: ["模型服务", Box],
  channels: ["平台账号", Blocks],
  tasks: ["自动化", Clock3],
  settings: ["设置", Settings2],
};
window.addEventListener("unhandledrejection", (e) =>
  toast(e.reason.message || String(e.reason)),
);
// 绘制品牌图形。
function Logo() {
  return (
    <span className="logo">
      <GalleryVerticalEnd size={20} />
    </span>
  );
}
// 管理工作区导航、会话和网关初始化。
function App() {
  const [info, setInfo] = useState<any>({}),
    [page, setPage] = useState("chat"),
    [sessions, setSessions] = useState<any[]>([]),
    [query, setQuery] = useState(""),
    [collapsed, setCollapsed] = useState(false),
    [notice, setNotice] = useState(""),
    [models, setModels] = useState<any>({}),
    [channels, setChannels] = useState<any>({}),
    [thread, setThread] = useState(""),
    [messages, setMessages] = useState<any[]>([]),
    [draft, setDraft] = useState(""),
    [busy, setBusy] = useState(false),
    [pics, setPics] = useState<string[]>([]),
    [work, setWork] = useState(""),
    [zoom, setZoom] = useState(""),
    [rev, setRev] = useState(0);
  // 刷新本页所需的网关数据。
  const load = () =>
    Promise.all([
      api("/api/sessions?limit=100").then((d) => setSessions(d.sessions)),
      api("/api/models").then(setModels),
      api("/api/integrations").then(setChannels),
    ]);
  // 读取启动模式并初始化工作台。
  const init = async () => {
    const info = await api("info");
    setInfo(info);
    if (!info.login) await load();
  };
  useEffect(() => {
    let timer;
    // 显示限时通知并覆盖旧提示。
    const show = (e: any) => {
      setNotice(e.detail);
      clearTimeout(timer);
      timer = setTimeout(() => setNotice(""), 4500);
    };
    window.addEventListener("notice", show);
    init();
    return () => window.removeEventListener("notice", show);
  }, []);
  // 检查未保存的修改后切换页面。
  const go = (p: string) => {
    if (
      page !== p &&
      document.querySelector('[data-dirty="true"]') &&
      !confirm("离开将丢失未保存的修改，仍然离开？")
    )
      return false;
    setPage(p);
    setRev((n) => n + 1);
    return true;
  };
  // 加载指定历史消息或新建会话。
  const select = async (s?: any) => {
    if (busy) return toast("请等待本轮输出结束");
    const rows = s ? await api("history", s.key) : [];
    if (!go("chat")) return;
    setThread(s?.key || "");
    setMessages(rows.filter((x) => ["user", "assistant"].includes(x.role)));
    setDraft("");
    setPics([]);
  };
  const props = {
    info,
    go,
    models,
    channels,
    load,
    thread,
    setThread,
    messages,
    setMessages,
    draft,
    setDraft,
    busy,
    setBusy,
    pics,
    setPics,
    work,
    setWork,
    setZoom,
    rev,
  };
  // 按当前模式生成侧栏入口。
  const nav = (id: string) => {
    if (info.team && ["materials", "works", "trends", "tasks"].includes(id))
      return null;
    const [name, Icon] = pages[id];
    return (
      <button
        key={id}
        title={name}
        className={page === id && (id !== "chat" || !thread) ? "active" : ""}
        onClick={() => {
          if (id === "chat") return select();
          if (go(id) && id === "trends" && page !== id) setWork("");
        }}
      >
        <Icon />
        <span>{name}</span>
      </button>
    );
  };
  const title =
    sessions.find((s) => s.key === thread)?.title ||
    messages[0]?.content ||
    "新对话";
  return (
    <>
      {notice && <div className="toast">{notice}</div>}
      {zoom && (
        <div className="shade" onClick={() => setZoom("")}>
          <img src={zoom} />
        </div>
      )}
      {info.login ? (
        <form
          className="login card stack"
          onSubmit={async (e) => {
            const data = fields(e);
            await api("login", { ...data, register: data.register === "on" });
            init();
          }}
        >
          <Logo />
          <h2>登录团队工作台</h2>
          <input name="name" required placeholder="账号" />
          <input name="password" type="password" required placeholder="密码" />
          <label>
            <input name="register" type="checkbox" /> 注册新账号
          </label>
          <button className="primary">继续</button>
        </form>
      ) : (
        <div className={"shell " + (collapsed ? "mini" : "")}>
          <aside>
            <div className="brand">
              <Logo />
              <b>PyClaw</b>
              <button title="折叠侧栏" onClick={() => setCollapsed(!collapsed)}>
                <PanelLeft />
              </button>
            </div>
            {nav("chat")}
            <h6>工作空间</h6>
            {["materials", "works", "trends", "knowledge"].map(nav)}
            <h6>连接与管理</h6>
            {["models", "channels", "tasks"].map(nav)}
            <div className="recent">
              <h6>
                最近对话 <Search size={14} />
              </h6>
              <input
                placeholder="搜索对话"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <div className="scroll">
                {sessions
                  .filter((s) => (s.title || s.key).includes(query))
                  .map((s) => (
                    <button
                      key={s.key}
                      className={
                        thread === s.key && page === "chat" ? "active" : ""
                      }
                      onClick={() => select(s)}
                    >
                      <span>{s.title || "未命名对话"}</span>
                    </button>
                  ))}
              </div>
            </div>
            <footer>
              <button onClick={() => go("settings")} title="设置">
                <span className="avatar">{info.team ? "团" : "个"}</span>
                <span>{info.team ? "团队" : "个人"}工作空间</span>
                <Settings2 />
              </button>
            </footer>
          </aside>
          <main>
            <header>
              <b>
                {page === "chat" ? String(title).slice(0, 45) : pages[page][0]}
              </b>
              <div className="spacer" />
              {page === "chat" && thread && (
                <button
                  title="删除对话"
                  disabled={busy}
                  onClick={async () => {
                    if (confirm("删除当前对话？")) {
                      await api("delete", thread);
                      select();
                      load();
                    }
                  }}
                >
                  <Trash2 />
                </button>
              )}
              <button title="设置" onClick={() => go("settings")}>
                <SlidersHorizontal />
              </button>
            </header>
            <div hidden={page !== "chat"} className="full">
              <Chat {...props} />
            </div>
            {page !== "chat" && (
              <section key={page}>
                {React.createElement(
                  (
                    {
                      materials: Materials,
                      works: Works,
                      trends: Trends,
                      models: Models,
                      channels: Channels,
                      settings: Settings,
                      tasks: Tasks,
                      knowledge: Knowledge,
                    } as any
                  )[page],
                  props,
                )}
              </section>
            )}
          </main>
        </div>
      )}
    </>
  );
}
// 将正文索引映射到本轮来源，保留已有 Markdown 链接和代码。
function citations(text: string, links: string[] = []) {
  return String(text || "")
    .split(/(```[\s\S]*?```|`[^`]*`)/g)
    .map((part, i) =>
      i % 2
        ? part
        : part.replace(/[【\[](\d+)[】\]](?!\()/g, (token, index) => {
            const url = links[Number(index) - 1];
            if (!url || !/^https?:\/\//i.test(url)) return token;
            return (
              "[【" +
              index +
              "】](<" +
              url.replace(/[<>\s]/g, encodeURIComponent) +
              ">)"
            );
          }),
    )
    .join("");
}
// 渲染流式正文、可点击引用与每轮独立的附件和模型选项。
function Chat({
  info,
  draft,
  setDraft,
  messages,
  setMessages,
  thread,
  setThread,
  busy,
  setBusy,
  models,
  channels,
  pics,
  setPics,
  load,
  go,
  setZoom,
}) {
  const [model, setModel] = useState(""),
    [depth, setDepth] = useState(""),
    [account, setAccount] = useState(""),
    [search, setSearch] = useState(false),
    [query, setQuery] = useState(""),
    [voice, setVoice] = useState(false),
    [menu, setMenu] = useState(false),
    [status, setStatus] = useState("");
  const file = useRef<HTMLInputElement>(null),
    end = useRef<HTMLDivElement>(null);
  const options = (models.models || []).filter((m) => !m.generative);
  const chosen =
    options.find((m) => m.id === (model || models.priority?.chat)) ||
    options[0];
  useEffect(() => {
    end.current?.scrollIntoView();
  }, [messages]);
  // 处理本次对话附加的图片和文本。
  const attach = async (files) => {
    for (const f of Array.from(files) as File[]) {
      if (f.type.startsWith("image/")) {
        const data = await image(f);
        setPics((old) => [...old, data].slice(0, 4));
      } else if (
        f.size <= 150000 &&
        /\.(txt|md|csv|json|py|js)$/i.test(f.name)
      ) {
        const text = await f.text();
        setDraft((d) => d + "\n" + f.name + "\n" + text);
      } else toast("支持图片及 150 KB 内的文本文件");
    }
  };
  // 发送本轮消息并合并流式输出。
  const send = async () => {
    if (busy || (!draft.trim() && !pics.length)) return;
    if ([...draft].length > 20000) return toast("消息和附件合计最多 20,000 字");
    if (search && !query.trim()) return toast("请填写公开搜索关键词");
    const key =
      thread || "agent:main:desktop-" + crypto.randomUUID().replaceAll("-", "");
    setThread(key);
    setBusy(true);
    setStatus("正在思考…");
    const rows = [...messages, { role: "user", content: draft, pics }];
    setMessages(rows);
    setDraft("");
    setPics([]);
    setQuery("");
    setAccount("");
    setSearch(false);
    let body = "",
      cards = false;
    const sources: string[] = [];
    try {
      await stream(
        {
          key,
          message: draft || "请分析图片",
          images: pics,
          model_id: chosen?.id || "default",
          reasoning_effort: depth,
          public_query: search ? query : "",
          channel_account_id: account,
        },
        (kind, p) => {
          if (kind === "done" && p.error) throw Error(p.error);
          if (kind === "public.search" && p.error) toast(p.error);
          for (const source of p.sources || []) {
            if (/^https?:/.test(source.url) && !sources.includes(source.url))
              sources.push(source.url);
          }
          if (kind === "tool.before")
            setStatus("正在调用 " + (p.name || p.tool || "工具"));
          if (
            kind === "tool.result" &&
            JSON.stringify(p.display || {}).includes("publish")
          )
            cards = true;
          if (kind === "message.delta" || kind === "done") {
            body = kind === "done" ? p.reply || body : body + p.text;
            setStatus("");
            setMessages([
              ...rows,
              {
                role: "assistant",
                content: body,
                cards,
                meta: { source_urls: sources },
              },
            ]);
          }
        },
      );
    } catch (e) {
      setDraft((d) => d || draft);
      setPics((old) => (old.length ? old : pics));
      throw e;
    } finally {
      setBusy(false);
      setStatus("");
      load();
    }
  };
  return (
    <div
      className="chat"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        attach(e.dataTransfer.files);
      }}
    >
      {messages.length ? (
        <div className="scroll">
          <article>
            {messages.map((m, i) => (
              <div key={i} className={m.role === "user" ? "question" : "reply"}>
                {m.pics?.map((p, j) => (
                  <img key={j} onClick={() => setZoom(p)} src={p} />
                ))}
                {m.role === "user" ? (
                  <>
                    {m.content}
                    {m.meta?.image_count > 0 && (
                      <small>（附带 {m.meta.image_count} 张图片）</small>
                    )}
                  </>
                ) : (
                  <>
                    <Markdown
                      remarkPlugins={[gfm]}
                      components={{
                        a: ({ href, children }) => (
                          <a
                            href={href}
                            onClick={(e) => {
                              e.preventDefault();
                              api("open", href);
                            }}
                          >
                            {children}
                          </a>
                        ),
                        img: ({ alt }) => <span>{alt}</span>,
                      }}
                    >
                      {citations(m.content, m.meta?.source_urls)}
                    </Markdown>
                    {m.cards && (
                      <button className="card" onClick={() => go("works")}>
                        查看发布确认 <ArrowUpRight />
                      </button>
                    )}
                    <button
                      title="复制"
                      onClick={() => navigator.clipboard.writeText(m.content)}
                    >
                      <Copy />
                    </button>
                    {!info.team && !busy && m.content && (
                      <button
                        title="保存到素材库"
                        onClick={async () => {
                          await api(creative, {
                            kind: "material",
                            title:
                              m.content
                                .replace(/^[#*\s]+/, "")
                                .split("\n")[0]
                                .slice(0, 60) || "对话摘录",
                            body: m.content,
                            tags: ["AI 对话"],
                          });
                          toast("已保存到素材库");
                        }}
                      >
                        <Layers3 />
                      </button>
                    )}
                  </>
                )}
              </div>
            ))}
            <small>{status}</small>
            <div ref={end} />
          </article>
        </div>
      ) : (
        <div className="welcome">
          <Logo />
          <h1>今天想创作些什么？</h1>
          <div className="row">
            {[
              [Feather, "构思选题", "请帮我构思一组内容选题"],
              [Images, "整理素材", ""],
              [ChartNoAxesCombined, "分析作品", ""],
            ].map(([Icon, n, d]: any, i) => (
              <button
                key={n}
                hidden={info.team && i > 0}
                onClick={() =>
                  i ? go(i === 1 ? "materials" : "trends") : setDraft(d)
                }
              >
                <Icon />
                {n}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="compose">
        <div className="composer">
          {pics.length > 0 && (
            <div className="row">
              {pics.map((p, i) => (
                <div key={i}>
                  <img src={p} onClick={() => setZoom(p)} />
                  <button
                    onClick={() => setPics(pics.filter((_, j) => j !== i))}
                  >
                    <X />
                  </button>
                </div>
              ))}
            </div>
          )}
          {search && (
            <input
              placeholder="仅此栏关键词将发往公网搜索"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          )}
          <textarea
            placeholder="发送消息，或将图片和文件拖到这里"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onPaste={(e) => {
              if (e.clipboardData.files.length) {
                e.preventDefault();
                attach(e.clipboardData.files);
              }
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                send();
              }
            }}
          />
          <div className="row">
            {menu && (
              <div className="popup stack">
                <button
                  onClick={() => {
                    file.current?.click();
                    setMenu(false);
                  }}
                >
                  <FileText />
                  上传文件
                </button>
                <button
                  hidden={info.team}
                  onClick={() => {
                    go("materials");
                    setMenu(false);
                  }}
                >
                  <Images />
                  我的素材
                </button>
              </div>
            )}
            <input
              hidden
              type="file"
              multiple
              ref={file}
              onChange={(e) => {
                attach(e.target.files);
                e.target.value = "";
              }}
            />
            <button title="添加附件" onClick={() => setMenu(!menu)}>
              <Plus />
            </button>
            <button
              title="公开搜索"
              className={search ? "active" : ""}
              onClick={() => setSearch(!search)}
            >
              <Globe />
            </button>
            {!!channels.readable_accounts?.length && (
              <select
                title="读取账号"
                value={account}
                onChange={(e) => setAccount(e.target.value)}
              >
                <option value="">选择账号</option>
                {channels.readable_accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}
            <div className="spacer" />
            <select
              title="模型"
              value={chosen?.id || ""}
              onChange={(e) => {
                setModel(e.target.value);
                setDepth("");
              }}
            >
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.model}
                </option>
              ))}
            </select>
            <select
              title="推理深度"
              value={depth}
              disabled={!chosen?.reasoning_levels.length}
              onChange={(e) => setDepth(e.target.value)}
            >
              <option value="">默认推理</option>
              {chosen?.reasoning_levels.map((v) => (
                <option key={v} value={v}>
                  {{ low: "低", medium: "中", high: "高" }[v] || v}
                </option>
              ))}
            </select>
            <button
              title="语音输入"
              disabled={voice}
              onClick={async () => {
                setVoice(true);
                try {
                  const t = await api("voice");
                  setDraft((d) => d + t);
                } finally {
                  setVoice(false);
                }
              }}
            >
              {voice ? <AudioLines /> : <Mic />}
            </button>
            <button
              className="primary send"
              title="发送"
              disabled={busy}
              onClick={send}
            >
              <ArrowUp />
            </button>
          </div>
        </div>
        <small>
          {voice ? "正在听写…" : "Enter 发送　·　Shift + Enter 换行"}
        </small>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
