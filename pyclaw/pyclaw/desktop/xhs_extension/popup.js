// 只允许用户主动发送当前创作平台页的结构化数据至已配对的本机工作台。
document.querySelector("button").onclick = async () => {
  const status = document.querySelector("div");
  try {
    const match = document
      .querySelector("input")
      .value.trim()
      .match(/^(\d{1,5}):([\w-]{32,})$/);
    if (!match) throw Error("配对码格式不正确");
    const [tab] = await chrome.tabs.query({
      active: true,
      currentWindow: true,
    });
    if (new URL(tab.url).origin !== "https://creator.xiaohongshu.com")
      throw Error("请切换到小红书创作平台");
    const target = { tabId: tab.id };
    await chrome.scripting.executeScript({ target, files: ["read.js"] });
    const [{ result }] = await chrome.scripting.executeScript({
      target,
      func: () => readCreator(),
    });
    if (result.error) throw Error(result.error);
    const response = await fetch(
      "http://127.0.0.1:" + match[1] + "/creator-import",
      {
        method: "POST",
        redirect: "error",
        headers: { Authorization: "Bearer " + match[2] },
        body: JSON.stringify({
          ...result,
          live: document.querySelector("#live").checked,
        }),
      },
    );
    if (response.status === 403) throw Error("配对过期，请重新获取");
    const data = await response.json();
    if (data.session)
      await chrome.runtime.sendMessage({
        session: data.session,
        port: match[1],
        path: new URL(tab.url).pathname,
      });
    status.textContent =
      data.error || "已读取 " + data.count + " 篇，请回工作台查看。";
  } catch (e) {
    status.textContent = e.message;
  }
};
