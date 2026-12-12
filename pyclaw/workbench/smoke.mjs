import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs";
const endpoint = "http://127.0.0.1:" + process.argv[2];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let browser, page;
for (let i = 0; i < 6 && !page; i++) {
  await wait(250);
  try {
    browser ??= await chromium.connectOverCDP(endpoint, { timeout: 2000 });
    page = browser
      .contexts()[0]
      ?.pages()
      .find((p) => p.url().startsWith("http://127.0.0.1:"));
  } catch (e) {
    console.log(e.message.slice(0, 240));
  }
}
assert(page, "Tauri WebView2 未连接");
page.setDefaultTimeout(6000);
const errors = [];
page.on("pageerror", (e) => {
  errors.push(e.message);
  console.error(e);
});
page.on("console", (m) => {
  if (m.type() === "error") console.error(m.text().slice(0, 220));
});
page.on("dialog", (d) => d.accept());
const dir = "../screenshots";
fs.mkdirSync(dir, { recursive: true });
const cdp = await page.context().newCDPSession(page);
const resize = async (width, height) =>
  cdp.send("Emulation.setDeviceMetricsOverride", {
    width,
    height,
    mobile: false,
    deviceScaleFactor: 1,
  });
await resize(1360, 900);
// 按照真实侧栏入口切换，记录窗口内容。
async function shot(name, nav) {
  if (nav) await page.locator('aside [title="' + nav + '"]').click();
  await page.mouse.move(2, 2);
  await wait(450);
  const text = await page.locator("body").innerText();
  assert(text.includes("PyClaw") && !text.includes("HTTP 4"), text.slice(-240));
  await page.screenshot({ path: dir + "/" + name + ".png" });
  console.log(name, text.slice(-80).replaceAll("\n", " "));
}
try {
  if (process.argv[3] === "live") {
    await page.locator('aside [title="作品库"]').click();
    await page.locator(".work").first().waitFor();
    await shot("live-gallery");
    await page.getByTitle("列表", { exact: true }).click();
    await shot("live-list");
    await page.getByTitle("日历", { exact: true }).click();
    await shot("live-calendar");
    await page.getByTitle("网格", { exact: true }).click();
    await page.locator(".work").first().click();
    await page.locator(".detailPane").waitFor();
    await shot("live-work-detail");
    await page.getByText("返回作品").click();
    await page.locator('aside [title="数据分析"]').click();
    await page.locator(".rankList").waitFor();
    await page
      .locator(".recharts-line-curve")
      .first()
      .waitFor({ state: "attached" });
    assert.equal(await page.locator(".recharts-line-curve").count(), 3);
    await shot("live-overview");
    await page.getByText("相邻增量", { exact: true }).click();
    await page.locator(".rankList").scrollIntoViewIfNeeded();
    await shot("live-rank");
    await page.locator(".heat").scrollIntoViewIfNeeded();
    await shot("live-heat");
    await page.getByText("单篇分析", { exact: true }).click();
    await page.locator(".heading select").selectOption(process.argv[4]);
    await page.locator(".recharts-area").first().waitFor();
    await shot("live-xhs-trend");
    await page.getByText(/历史笔记 ·/).click();
    await shot("live-xhs-notes");
    await page.locator('aside [title="新对话"]').click();
    await page
      .locator(".composer textarea")
      .fill("读取小红书作品数据，用表格列出表现");
    await page.locator('[title="发送"]').click();
    await page.locator(".reply table").waitFor();
    await shot("live-xhs-chat");
    await page.getByTitle("保存到素材库", { exact: true }).last().click();
    await page.getByText("已保存到素材库", { exact: true }).waitFor();
    await page.locator('aside [title="平台账号"]').click();
    await page
      .locator(".channel")
      .filter({ hasText: "小红书" })
      .first()
      .click();
    await shot("live-xhs-account");
    console.log("LIVE OK");
  } else if (process.argv[3] === "team") {
    await page.getByText("登录团队工作台").waitFor();
    await page.screenshot({ path: dir + "/15-team.png" });
    await page.locator("[name=name]").fill("工作台测试");
    await page.locator("[name=password]").fill("Transient-Demo-User-12345");
    await page.locator("[name=register]").check();
    await page.getByText("继续", { exact: true }).click();
    await page.getByText("团队工作空间").waitFor();
    assert.equal(await page.locator('aside [title="素材与灵感"]').count(), 0);
    await shot("16-team-knowledge", "知识库");
    console.log("TEAM OK");
  } else {
    console.log(
      await page.title(),
      (await page.locator("body").innerText()).slice(0, 120),
    );
    await page.getByText("本周内容发布安排", { exact: true }).waitFor();
    await shot("01-home");
    console.log(
      await page.title(),
      (await page.locator("body").innerText()).slice(0, 120),
    );
    await page.getByText("本周内容发布安排", { exact: true }).click();
    await page.locator("article table").waitFor();
    await shot("02-chat");
    await page.locator('aside [title="素材与灵感"]').click();
    await page.locator(".pick").first().click();
    await page.getByText("新建素材", { exact: true }).click();
    await page.locator(".title").fill("海岸线的颜色");
    await page.getByPlaceholder("分类", { exact: true }).fill("视觉笔记");
    await page.getByPlaceholder("标签，用逗号分隔").fill("海岸, 色彩, 漫游");
    const ed = page.locator(".tiptap");
    await ed.click();
    await page.keyboard.insertText("蓝与绿🌊");
    const pic = await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 1080;
      canvas.height = 420;
      const g = canvas.getContext("2d");
      ["#1b454d", "#387878", "#87b3a9", "#c9dbce", "#e9debc"].forEach(
        (color, i) => {
          g.fillStyle = color;
          g.fillRect(i * 216, 0, 216, 420);
          g.fillStyle = i < 2 ? "white" : "#16363a";
          g.font = "23px monospace";
          g.fillText(color.toUpperCase(), i * 216 + 36, 365);
        },
      );
      return canvas.toDataURL();
    });
    await page.locator(".editor input[type=file]").setInputFiles({
      name: "palette.png",
      mimeType: "image/png",
      buffer: Buffer.from(pic.split(",")[1], "base64"),
    });
    await ed.locator("img[src]").waitFor();
    await ed.focus();
    await page.keyboard.press("Control+End");
    await page.keyboard.insertText(
      "从深海的蓝绿到浅滩的砂色，按这个顺序整理下一组旅行照片。",
    );
    await page.getByText("保存", { exact: true }).click();
    await page.getByText("素材已保存").waitFor();
    await page.locator(".pick").last().click();
    await page.locator(".pick").filter({ hasText: "海岸线的颜色" }).click();
    await ed.locator("img[src]").waitFor();
    await page.locator(".toast").waitFor({ state: "hidden" });
    await shot("03-materials");
    await shot("04-works", "作品库");
    await page.locator(".work").first().click();
    await shot("05-detail");
    await page.getByText("返回作品").click();
    await page.locator('aside [title="数据分析"]').click();
    await page.getByText("单篇分析", { exact: true }).click();
    await page.locator(".heading select").selectOption("sample-0");
    await page.getByText("9,296", { exact: true }).waitFor();
    await page.locator(".recharts-area").waitFor();
    await shot("06-analysis");
    await page.getByText(/历史笔记 ·/).click();
    await shot("17-xhs-notes");
    await page.locator('aside [title="新对话"]').click();
    await page
      .locator(".composer textarea")
      .fill("读取小红书作品数据，用表格列出表现");
    await page.locator('[title="发送"]').click();
    await page.locator(".reply table").waitFor();
    await shot("18-xhs-chat");
    await page.locator('aside [title="知识库"]').click();
    await page.getByText("添加记录").click();
    await page
      .locator("section textarea")
      .fill(
        "创作偏好 · 城市漫游系列使用第一人称，每篇记录一个具体地点，文末附交通建议。",
      );
    await page.getByText("保存记录").click();
    await shot("07-knowledge");
    await shot("08-models", "模型服务");
    await page.getByText("接入模型", { exact: true }).click();
    await shot("09-api");
    await page.locator(".drawer button").first().click();
    await shot("10-channels", "平台账号");
    await page
      .locator(".channel")
      .filter({ hasText: "小红书" })
      .first()
      .click();
    await shot("19-xhs-account");
    await page.locator(".drawer button").first().click();
    await page.getByText(/海外 \d+/).click();
    await page.getByPlaceholder("搜索平台").fill("gmail");
    await page.locator(".channel").first().click();
    await shot("11-account");
    await page.locator(".drawer button").first().click();
    await shot("12-tasks", "自动化");
    await shot("13-settings", "设置");
    await resize(900, 640);
    await shot("14-compact", "素材与灵感");
    await page.locator('aside [title="新对话"]').click();
    await page.locator(".composer textarea").fill("你好");
    await page.locator('[title="发送"]').click();
    await page.locator(".reply").first().waitFor();
    await page.locator('aside [title="素材与灵感"]').click();
    await page.locator(".pick").filter({ hasText: "海岸线的颜色" }).click();
    await ed.locator("img[src]").waitFor();
    await page.getByText("生成备稿", { exact: true }).click();
    await page.getByText("确认生成", { exact: true }).click();
    await page.locator(".work").filter({ hasText: "海岸线的颜色" }).waitFor();
    await page.locator('aside [title="素材与灵感"]').click();
    await page.getByText("新建素材", { exact: true }).click();
    await ed.click();
    // 在原生窗口中分别触发带文件的拖放和剪贴板事件。
    for (const [index, kind] of ["drop", "paste"].entries()) {
      await ed.evaluate(
        async (target, { pic, kind }) => {
          const raw = Uint8Array.from(atob(pic.split(",")[1]), (c) =>
            c.charCodeAt(0),
          );
          const transfer = new DataTransfer();
          transfer.items.add(
            new File([raw], "test.png", { type: "image/png" }),
          );
          const box = target.getBoundingClientRect();
          const event =
            kind === "drop"
              ? new DragEvent("drop", {
                  bubbles: true,
                  cancelable: true,
                  dataTransfer: transfer,
                  clientX: box.x + 5,
                  clientY: box.y + 8,
                })
              : new ClipboardEvent("paste", {
                  bubbles: true,
                  cancelable: true,
                  clipboardData: transfer,
                });
          target.dispatchEvent(event);
        },
        { pic, kind },
      );
      await ed.locator("img[src]").nth(index).waitFor();
    }
    await ed.locator("img[src]").first().dblclick();
    await page.locator(".shade img").waitFor();
    assert.equal(errors.length, 0);
    console.log("OK");
  }
} finally {
  await browser.close();
}
