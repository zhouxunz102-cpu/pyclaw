const key = location.hash.slice(1) || sessionStorage.getItem("key");
sessionStorage.setItem("key", key || "");
history.replaceState(null, "", "/");
// 仅访问当前启动器创建的本地桥。
export async function request(action: string, data?: any, method?: string) {
  const r = await fetch("/rpc", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ action, data, method }),
  });
  if (!r.ok)
    throw Error(
      (await r.json().catch(() => ({}))).error || "连接失效，请重新打开工作台",
    );
  return r;
}
// 读取普通响应。
export async function api(action: string, data?: any, method?: string) {
  return (await request(action, data, method)).json();
}
// 分段解码对话事件，保留跨网络分片的中文。
export async function stream(data: any, apply: any) {
  const r = await request("chat", data);
  const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "",
    finished = false;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    pending += value;
    const rows = pending.split("\n");
    pending = rows.pop()!;
    for (const row of rows) {
      const [kind, p] = JSON.parse(row);
      if (kind === "error") throw Error(p.error || p.message);
      if (kind === "done") finished = true;
      apply(kind, p);
    }
  }
  if (!finished) throw Error("响应中断，已保留收到的内容");
}
// 读取本地图片并限制体积。
export function image(file: File): Promise<string> {
  return new Promise((ok, fail) => {
    if (file.size > 20000000) return fail(Error("图片超过 20 MB"));
    const r = new FileReader();
    r.onload = () => ok(String(r.result));
    r.onerror = () => fail(Error("图片读取失败"));
    r.readAsDataURL(file);
  });
}
// 统一显示操作反馈。
export function toast(text: string) {
  window.dispatchEvent(new CustomEvent("notice", { detail: text }));
}
// 提取表单值。
export function fields(e: any): any {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget));
}
// 生成便于阅读的本地时间。
export function when(ts: number) {
  return ts
    ? new Date(ts * 1000).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
}
export const creative = "/api/publish/creative",
  works = "/api/publish/works",
  platforms = {
    xiaohongshu: "小红书",
    douyin: "抖音",
    weibo: "微博",
    bilibili: "哔哩哔哩",
  };
