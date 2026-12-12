import { useState, useEffect } from "react";
import { api, fields, toast } from "./api";
import {
  Box,
  Plus,
  X,
  ArrowUpRight,
  ChevronRight,
  BookOpen,
  Clock3,
  KeyRound,
  ShieldCheck,
  HardDrive,
  Monitor,
  Search,
  Plug,
} from "lucide-react";
// 统一右侧抽屉，关闭后卸载凭据表单。
function Drawer({ title, close, children }) {
  return (
    <div
      className="shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="drawer stack">
        <div className="heading">
          <h2>{title}</h2>
          <button onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
// 管理网关模型、密钥更新、默认选项与用量。
export function Models({ models, load }) {
  const [provider, setProvider] = useState<any>(),
    [days, setDays] = useState("30"),
    [usage, setUsage] = useState([]),
    [rotate, setRotate] = useState<any>();
  useEffect(() => {
    api("/api/model-usage?days=" + days).then((r) => setUsage(r.items));
  }, [days]);
  // 校验当前表单并保存到对应的网关接口。
  const save = async (action, data) => {
    await api("/api/models/" + action, data);
    setProvider(null);
    setRotate(null);
    await load();
    toast("模型配置已更新");
  };
  const catalog = models.catalog || [];
  return (
    <div className="page stack">
      <div className="heading">
        <div>
          <h2>模型与用量</h2>
          <small>管理模型厂商、聚合平台和 API 密钥</small>
        </div>
        {models.can_manage && (
          <button className="primary" onClick={() => setProvider(catalog[0])}>
            <Plus />
            接入模型
          </button>
        )}
      </div>
      <div className="grid">
        {models.models?.map((m, i) => (
          <div className="card stack" key={m.id}>
            <div className="row">
              <span className={"tile c" + (i % 4)}>
                <Box />
              </span>
              <b>{m.provider}</b>
              <div className="spacer" />
              {Object.values(models.priority).includes(m.id) && (
                <span className="tag green">默认</span>
              )}
            </div>
            <h3>{m.model}</h3>
            <small>
              {m.key_set
                ? "已配置密钥"
                : m.provider === "mock"
                  ? "本地模拟模型"
                  : "未提供密钥"}{" "}
              {m.vision ? " · 支持视觉" : ""}
            </small>
            {models.can_manage && (
              <div className="row wrap">
                {!Object.values(models.priority).includes(m.id) && (
                  <button
                    onClick={() =>
                      save("priority", {
                        ...models.priority,
                        [m.generative ? "image_gen" : "chat"]: m.id,
                      })
                    }
                  >
                    设为默认
                  </button>
                )}
                {m.managed_connection && (
                  <>
                    <button onClick={() => setRotate(m)}>更新密钥</button>
                    <button
                      onClick={() =>
                        confirm("解除此模型连接？") &&
                        save("disconnect", { id: m.id })
                      }
                    >
                      移除
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="card stack">
        <div className="heading">
          <h3>调用统计</h3>
          <select value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="7">近 7 天</option>
            <option value="30">近 30 天</option>
            <option value="0">全部时间</option>
          </select>
        </div>
        <table>
          <thead>
            <tr>
              {["模型", "调用次数", "输入 Token", "输出 Token"].map((n) => (
                <th key={n}>{n}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {usage.map((v, i) => (
              <tr key={i}>
                <td>{v.model || v.model_id}</td>
                <td>{v.calls}</td>
                <td>{v.input_tokens}</td>
                <td>{v.output_tokens}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!usage.length && <small>所选时段内暂无调用记录</small>}
      </div>
      <h3>可接入服务</h3>
      <div className="grid">
        {catalog.map((p, i) => (
          <button
            className="card"
            disabled={!models.can_manage}
            key={p.id}
            onClick={() => setProvider(p)}
          >
            <span className={"tile c" + (i % 4)}>{p.name.slice(0, 1)}</span>
            {p.name}
            <div className="spacer" />
            <ChevronRight />
          </button>
        ))}
      </div>
      {provider && (
        <Drawer title="接入模型" close={() => setProvider(null)}>
          <form
            className="stack"
            key={provider.id}
            onSubmit={(e) => {
              const v = fields(e);
              save("connect", {
                ...v,
                provider: provider.id,
                custom: !provider.models.some((m) => m.id === v.model),
                vision: !!v.vision,
                standard_reasoning: !!v.standard_reasoning,
              });
            }}
          >
            <label>模型服务商</label>
            <select
              value={provider.id}
              onChange={(e) =>
                setProvider(catalog.find((c) => c.id === e.target.value))
              }
            >
              {catalog.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <label>模型名称</label>
            <input
              required
              name="model"
              list="names"
              defaultValue={provider.models[0]?.id}
            />
            <datalist id="names">
              {provider.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </datalist>
            <label>API 地址</label>
            <input name="base_url" defaultValue={provider.base_url} />
            <label>API Key</label>
            <input
              type="password"
              required={!provider.key_optional}
              name="api_key"
              autoComplete="off"
            />
            {provider.custom_model && (
              <>
                <label>
                  <input type="checkbox" name="vision" /> 支持视觉
                </label>
                <label>
                  <input type="checkbox" name="standard_reasoning" />{" "}
                  支持推理深度
                </label>
              </>
            )}
            <button className="primary">保存连接</button>
          </form>
        </Drawer>
      )}
      {rotate && (
        <Drawer title="更新密钥" close={() => setRotate(null)}>
          <form
            className="stack"
            onSubmit={(e) => save("key", { id: rotate.id, ...fields(e) })}
          >
            <input
              required
              type="password"
              name="api_key"
              placeholder="新 API Key"
            />
            <button className="primary">确认更新</button>
          </form>
        </Drawer>
      )}
    </div>
  );
}
// 按区域和类别展示平台，只为后端声明可绑定的渠道提供绑定表单。
export function Channels({ channels: c, load, info, go, setWork }) {
  const [region, setRegion] = useState(""),
    [cat, setCat] = useState(""),
    [selected, setSelected] = useState<any>(),
    [q, setQ] = useState("");
  const list = c.channels || [],
    native = c.native_platforms?.[selected?.id];
  // 向选中平台提交账号操作并刷新连接信息。
  const run = async (suffix, data) => {
    await api("/api/integrations/accounts" + suffix, data);
    await load();
    setSelected(null);
    toast("账号操作已完成");
  };
  return (
    <div className="page stack">
      <div className="heading">
        <div>
          <h2>平台连接</h2>
          <small>
            {list.length} 个平台 · 已绑定 {c.accounts?.length || 0} 个账号
          </small>
        </div>
        <input placeholder="搜索平台" onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="row wrap">
        <div className="tabs">
          {[
            ["", "全部"],
            ["domestic", "国内"],
            ["overseas", "海外"],
          ].map(([r, n]) => (
            <button
              key={n}
              onClick={() => setRegion(r)}
              className={region === r ? "active" : ""}
            >
              {n} {list.filter((p) => !r || p.region === r).length}
            </button>
          ))}
        </div>
        <div className="spacer" />
        <select onChange={(e) => setCat(e.target.value)}>
          <option value="">全部分类</option>
          {[...new Set<string>(list.map((p) => p.category))].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </div>
      <div className="grid">
        {list
          .filter(
            (p) =>
              (!region || region === p.region) &&
              (!cat || cat === p.category) &&
              p.name.toLowerCase().includes(q.toLowerCase()),
          )
          .map((p, i) => {
            const count = c.accounts.filter((a) => a.channel === p.id).length;
            return (
              <button
                className="card channel stack"
                key={p.id}
                onClick={() => setSelected(p)}
              >
                <div className="row">
                  <span className={"tile c" + (i % 4)}>{p.mark}</span>
                  <b>{p.name}</b>
                  <div className="spacer" />
                  <ChevronRight />
                </div>
                <div className="row">
                  <small>{p.category}</small>
                  <div className="spacer" />
                  <span className={"tag " + (count ? "green" : "")}>
                    {count
                      ? "已关联 " + count
                      : p.id === "xiaohongshu" && !info.team
                        ? "浏览器接入"
                        : c.native_platforms[p.id]?.can_bind
                          ? "可绑定"
                          : "仅目录"}
                  </span>
                </div>
              </button>
            );
          })}
      </div>
      {selected && (
        <Drawer title={selected.name} close={() => setSelected(null)}>
          {selected.id === "xiaohongshu" && !info.team && (
            <CreatorPanel
              compact
              onView={(id) => {
                setWork(id);
                go("trends");
              }}
            />
          )}
          <small>
            {selected.category} ·{" "}
            {selected.region === "domestic" ? "国内" : "海外"}
          </small>
          {selected.guide && (
            <button onClick={() => api("open", selected.guide)}>
              打开平台页面 <ArrowUpRight />
            </button>
          )}
          {c.accounts
            .filter((a) => a.channel === selected.id)
            .map((a) => (
              <div key={a.id} className="card stack">
                <b>{a.name}</b>
                <div className="row">
                  <button onClick={() => run("/" + a.id + "/verify", {})}>
                    验证
                  </button>
                  <button
                    onClick={() =>
                      confirm("解除绑定并删除凭据？") &&
                      run("/" + a.id + "/disconnect", {})
                    }
                  >
                    解除绑定
                  </button>
                </div>
                {native?.can_send && (
                  <form
                    className="stack"
                    onSubmit={(e) => {
                      const data = fields(e);
                      if (confirm("确认发送至 " + data.target + "？"))
                        run("/" + a.id + "/send", data);
                    }}
                  >
                    <input
                      required
                      name="target"
                      placeholder="目标频道或账号"
                    />
                    <textarea required name="message" placeholder="消息正文" />
                    <button>发送</button>
                  </form>
                )}
              </div>
            ))}
          {native?.can_bind ? (
            <form
              className="stack"
              onSubmit={(e) =>
                run("", { channel: selected.id, credentials: fields(e) })
              }
            >
              <h3>绑定新账号</h3>
              {native.fields.map((f) => (
                <input
                  key={f.id}
                  name={f.id}
                  type={f.secret ? "password" : "text"}
                  required
                  placeholder={f.label}
                />
              ))}
              <button className="primary">验证并绑定</button>
            </form>
          ) : selected.id === "xiaohongshu" && !info.team ? null : (
            <p>当前网关未提供此平台的账号绑定接口。</p>
          )}
          {selected.id === "gmail" && native?.can_bind && (
            <form
              className="stack"
              onSubmit={async (e) => {
                await api("gmail", fields(e));
                await load();
                setSelected(null);
              }}
            >
              <h3>Google 只读授权</h3>
              <input name="id" required placeholder="Client ID" />
              <input
                name="secret"
                type="password"
                required
                placeholder="Client Secret"
              />
              <button>在浏览器授权</button>
            </form>
          )}
        </Drawer>
      )}
    </div>
  );
}
// 查看当前运行环境，设置本机采集器。
export function Settings({ info, go }) {
  const [s, setS] = useState<any>({});
  useEffect(() => {
    api("/api/status").then(setS);
  }, []);
  return (
    <div className="page stack">
      <h2>工作台设置</h2>
      <div className="card stack">
        <h3>当前工作空间</h3>
        {[
          [ShieldCheck, "使用模式", info.team ? "团队" : "个人"],
          [Box, "网关模型", s.provider?.model],
          [HardDrive, "数据目录", info.home || "由团队网关管理"],
          [Monitor, "桌面界面", "Tauri + React"],
        ].map(([Icon, k, v]: any) => (
          <div className="line" key={k}>
            <Icon />
            {k}
            <div className="spacer" />
            <small>{v}</small>
          </div>
        ))}
      </div>
      {!info.team && (
        <form
          className="card stack"
          onSubmit={async (e) => {
            await api("port", fields(e).port);
            toast("已保存，重启工作台后生效");
          }}
        >
          <h3>小红书数据采集</h3>
          <small>
            连接本机已有的指标适配器，使用 127.0.0.1 的 /metrics
            接口。留空关闭自动采集。工作台退出时采集暂停。
          </small>
          <div className="row">
            <input
              type="number"
              name="port"
              min="1"
              max="65535"
              defaultValue={info.port}
              placeholder="本地服务端口"
            />
            <button className="primary">保存端口</button>
          </div>
        </form>
      )}
      <div className="card stack">
        <h3>连接管理</h3>
        <button onClick={() => go("models")}>
          <KeyRound />
          模型与 API 密钥
          <ChevronRight />
        </button>
        <button onClick={() => go("channels")}>
          <Plug />
          平台账号
          <ChevronRight />
        </button>
      </div>
    </div>
  );
}
// 查看调度器、工具和任务，转入对话创建计划。
export function Tasks({ setDraft, go }) {
  const [jobs, setJobs] = useState<any>({}),
    [tools, setTools] = useState([]),
    [q, setQ] = useState("");
  useEffect(() => {
    api("/api/cron").then(setJobs);
    api("/api/tools").then((d) => setTools(d.tools));
  }, []);
  return (
    <div className="page stack">
      <div className="heading">
        <h2>定时任务</h2>
        <button
          className="primary"
          onClick={() => {
            setDraft("请创建一个定时任务，执行时间为");
            go("chat");
          }}
        >
          <Plus />
          通过对话创建
        </button>
      </div>
      <div className="card stack">
        <div className="row">
          <Clock3 />
          调度器{" "}
          <span className="tag green">
            {jobs.running ? "运行中" : "未运行"}
          </span>
        </div>
        {jobs.jobs?.map((j) => (
          <div className="line" key={j.id}>
            {j.name || j.id} <small>{j.prompt || j.message}</small>
          </div>
        ))}
        {!jobs.jobs?.length && (
          <small>尚未创建任务。笔记采集计划请在数据分析中查看。</small>
        )}
      </div>
      <div className="heading">
        <h3>可用工具 · {tools.length}</h3>
        <input placeholder="查找工具" onChange={(e) => setQ(e.target.value)} />
      </div>
      {tools
        .filter((t) => (t.name + t.description).includes(q))
        .map((t) => (
          <div className="card stack" key={t.name}>
            <div className="row">
              <b>{t.name}</b>
              <span className="tag">{t.category}</span>
            </div>
            <small>{t.description}</small>
          </div>
        ))}
    </div>
  );
}
// 按个人或团队身份检索记忆与授权资料。
export function Knowledge({ info, go, setDraft }) {
  const [rows, setRows] = useState([]),
    [q, setQ] = useState(""),
    [add, setAdd] = useState(false);
  // 查询当前身份有权读取的资料。
  const search = (text = "") => api("knowledge", { q, text }).then(setRows);
  useEffect(() => {
    search();
  }, []);
  return (
    <div className="page stack">
      <div className="heading">
        <h2>{info.team ? "授权文档" : "个人记忆"}</h2>
        {!info.team && (
          <button className="primary" onClick={() => setAdd(!add)}>
            <Plus />
            添加记录
          </button>
        )}
      </div>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          search();
        }}
      >
        <input
          className="grow"
          placeholder="搜索知识库"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button>
          <Search />
          搜索
        </button>
      </form>
      {add && (
        <form
          className="card stack"
          onSubmit={async (e) => {
            await search(fields(e).text);
            setAdd(false);
          }}
        >
          <textarea
            rows={6}
            required
            name="text"
            placeholder="输入需要长期保留的信息"
          />
          <button className="primary">保存记录</button>
        </form>
      )}
      {rows.map((r, i) => (
        <div key={i} className="card stack">
          <div className="row">
            <BookOpen />
            <b>
              {r.name ||
                r.title ||
                (r.kind === "note" ? "笔记" : r.kind) ||
                "记忆"}
            </b>
            <div className="spacer" />
            <button
              onClick={async () => {
                const entry = info.team ? await api("resource", r.id) : r;
                setDraft(
                  (d) =>
                    d +
                    "\n" +
                    (entry.content ||
                      entry.text ||
                      entry.name ||
                      entry.title ||
                      ""),
                );
                go("chat");
              }}
            >
              添加到对话 <ArrowUpRight />
            </button>
          </div>
          <p>{r.content || r.text || r.excerpt || r.snippet}</p>
        </div>
      ))}
      {!rows.length && <small>当前没有匹配的记录</small>}
    </div>
  );
}
import { CreatorPanel } from "./creator";
