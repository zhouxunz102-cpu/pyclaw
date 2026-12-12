// 仅在本人勾选持续连接时轮询本地请求。每次发起读取都使用独立后台标签。
let current = null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// 刷新相同的官方列表路径，绝不操作本人正在浏览的页面。
async function collect(path) {
  const origin = "https://creator.xiaohongshu.com";
  if (!/^\/[\w\-/]*$/.test(path)) return { error: true };
  const tab = await chrome.tabs.create({ url: origin + path, active: false });
  try {
    for (let i = 0; i < 12; i++) {
      await sleep(1000);
      const info = await chrome.tabs.get(tab.id);
      if (info.status !== "complete") continue;
      if (!info.url?.startsWith(origin + "/")) return { error: true };
      const target = { tabId: tab.id };
      await chrome.scripting.executeScript({ target, files: ["read.js"] });
      const [{ result }] = await chrome.scripting.executeScript({
        target,
        func: () =>
          location.origin === "https://creator.xiaohongshu.com"
            ? readCreator()
            : null,
      });
      if (result?.error || result?.notes?.length) return result;
    }
    return { error: true };
  } finally {
    const info = await chrome.tabs.get(tab.id).catch(() => null);
    if (info && !info.active && info.url?.startsWith(origin + "/"))
      await chrome.tabs.remove(tab.id);
  }
}
// 会话只保存在扩展内存，工作台退出或解除关联后停止。
async function poll(binding) {
  const post = async (data) => {
    const response = await fetch(
      "http://127.0.0.1:" + binding.port + "/creator-live",
      {
        method: "POST",
        redirect: "error",
        headers: { Authorization: "Bearer " + binding.session },
        body: JSON.stringify(data),
      },
    );
    if (!response.ok) throw Error();
    return response.json();
  };
  while (current === binding) {
    try {
      const { request } = await post({});
      if (request)
        await post({
          request,
          payload: await collect(binding.path).catch(() => ({ error: true })),
        });
    } catch {
      break;
    }
    await sleep(5000);
  }
}
chrome.runtime.onMessage.addListener((binding, sender, respond) => {
  if (sender.id !== chrome.runtime.id || !/^\d{1,5}$/.test(binding.port))
    return;
  current = binding;
  respond({ ok: true });
  poll(binding);
});
