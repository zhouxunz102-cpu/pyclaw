import { useEffect, useState } from "react";
import {
  RefreshCw,
  Link2,
  ChevronRight,
  Clock3,
  Monitor,
  ChartSpline,
  ArrowUpRight,
} from "lucide-react";
import { api, toast, when } from "./api";

// 工作台内的账号授权、同步策略与关联确认入口。
export function CreatorPanel({ onChange, onView, compact = false }: any) {
  const [state, setState] = useState<any>({ notes: [] }),
    [expanded, setExpanded] = useState(false),
    [pair, setPair] = useState<any>(),
    [loading, setLoading] = useState(false);
  useEffect(() => {
    let alive = true,
      previous = "";
    // 定期读取本机状态，不触发平台请求。
    async function refresh() {
      const s = await api("xhs.status");
      if (!alive) return;
      setState(s);
      const signature = JSON.stringify([
        s.account,
        s.interval_min,
        s.last_sync,
        s.notes.map((n) => n.work_id),
      ]);
      if (previous !== signature) {
        previous = signature;
        onChange?.(s);
      }
    }
    refresh();
    const timer = setInterval(refresh, 3000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  // 提交本人发起的登录、刷新与绑定操作。
  async function act(action: string, data?: any) {
    setLoading(true);
    try {
      const result = await api("xhs." + action, data);
      if (action === "pair") {
        setPair(result);
        return;
      }
      if (result.started) {
        setState((old) => ({ ...old, busy: true, error: "" }));
        return;
      }
      setState(result);
      onChange?.(result);
    } finally {
      setLoading(false);
    }
  }
  const linked = state.notes.filter((n) => n.work_id).length;
  const busy = loading || state.busy;
  return (
    <div className="card stack creator">
      <div className="row wrap">
        <span className="redbook">小红书</span>
        <div>
          <b>{state.account || "创作服务平台"}</b>
          <br />
          <small>
            {state.fixture ? "演示数据 · " : ""}
            {state.account
              ? (state.mode === "browser" ? "独立浏览器" : "Chrome 扩展") +
                " · " +
                linked +
                " 篇已关联"
              : "只读取本人已发布的作品和可见指标"}
          </small>
        </div>
        <div className="spacer" />
        {state.connected && (
          <button disabled={busy} onClick={() => act("sync")}>
            <RefreshCw />
            立即同步
          </button>
        )}
        <button
          disabled={busy}
          className={state.account ? "" : "primary"}
          onClick={() => act("login")}
        >
          <Monitor />
          {state.account ? "重新登录" : "连接浏览器"}
        </button>
      </div>
      {busy && (
        <small>
          正在读取创作平台。如出现登录或验证，请在独立窗口中完成，并进入笔记管理。
        </small>
      )}
      {state.error && <div className="warning">{state.error}</div>}
      {state.account && (
        <div className="row wrap">
          <small>
            <Clock3 /> 最近同步 {when(state.last_sync)}
          </small>
          {state.connected && (
            <>
              <div className="spacer" />
              <select
                aria-label="采集间隔"
                disabled={busy}
                value={state.interval_min}
                onChange={(e) => act("interval", Number(e.target.value))}
              >
                {[0, 15, 30, 60, 180, 360, 720, 1440].map((v) => (
                  <option key={v} value={v}>
                    {v
                      ? v >= 60
                        ? "每 " + v / 60 + " 小时"
                        : "每 " + v + " 分钟"
                      : "暂停自动同步"}
                  </option>
                ))}
              </select>
            </>
          )}
          <button onClick={() => setExpanded(!expanded)}>
            {expanded ? "收起作品" : "历史笔记"} · {state.notes.length}
            <ChevronRight />
          </button>
        </div>
      )}
      {state.next_sync > 0 && (
        <small>
          下次周期同步 {when(state.next_sync)} ·
          工作台运行时生效，已登记的统计时点另行检查
        </small>
      )}
      {expanded &&
        state.notes.map((n, i) => (
          <div key={i} className="line wrap">
            <div className="grow">
              <b>{n.title}</b>
              <br />
              <small>
                {n.date}　阅读 {n.metrics.views ?? "—"}　点赞{" "}
                {n.metrics.likes ?? "—"}　收藏 {n.metrics.collects ?? "—"}
              </small>
            </div>
            {n.work_id ? (
              <button onClick={() => {
                setExpanded(false);
                onView(n.work_id);
              }}>
                <ChartSpline />
                查看趋势
              </button>
            ) : n.choices ? (
              <select
                value=""
                onChange={(e) =>
                  act("associate", {
                    id: n.id,
                    work_id: e.target.value === "new" ? "" : e.target.value,
                  })
                }
              >
                <option value="" disabled>
                  确认同名作品
                </option>
                {n.choices.map((c) => (
                  <option key={c.id} value={c.id}>
                    {when(c.created)} · {c.id}
                  </option>
                ))}
                <option value="new">作为新作品导入</option>
              </select>
            ) : (
              <details>
                <summary>{n.reason} · 补全</summary>
                <form
                  className="stack"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const v = Object.fromEntries(new FormData(e.currentTarget));
                    act("complete", { ...v, title: n.title, date: n.date });
                  }}
                >
                  <input
                    type="url"
                    name="url"
                    required
                    readOnly={!!n.id}
                    defaultValue={
                      n.id ? "https://www.xiaohongshu.com/explore/" + n.id : ""
                    }
                    placeholder="小红书笔记长链接"
                  />
                  <label>
                    发布时间（北京时间）
                    <input
                      name="published"
                      type="datetime-local"
                      required
                      defaultValue={
                        n.published
                          ? new Date((n.published + 28800) * 1000)
                              .toISOString()
                              .slice(0, 16)
                          : ""
                      }
                    />
                  </label>
                  <button className="primary">确认关联</button>
                </form>
              </details>
            )}
          </div>
        ))}
      {(!state.account || expanded || compact) && (
        <div className="row wrap">
          <button disabled={busy} onClick={() => act("pair")}>
            <Link2 />
            使用已登录的 Chrome
          </button>
          {state.account && (
            <button
              disabled={busy}
              onClick={() =>
                confirm(
                  "停止同步并解除工作台关联？历史快照与浏览器登录状态会保留。",
                ) && act("disconnect")
              }
            >
              解除关联
            </button>
          )}
        </div>
      )}
      {pair && (
        <div className="stack">
          <small>
            在 Chrome
            扩展管理页加载下面的已解压目录。打开创作平台笔记列表，在扩展中粘贴配对码并读取。配对码五分钟内单次有效。勾选持续连接可定时读取，重启工作台后需重新配对。
          </small>
          <small>{pair.folder}</small>
          <div className="row">
            <button
              onClick={async () => {
                await navigator.clipboard.writeText(pair.code);
                toast("已复制一次性配对码");
              }}
            >
              复制配对码
            </button>
            <button
              onClick={() => api("open", "https://creator.xiaohongshu.com/")}
            >
              创作平台
              <ArrowUpRight />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
