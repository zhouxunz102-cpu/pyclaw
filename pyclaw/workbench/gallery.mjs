import { chromium } from "playwright";
import fs from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";
const dir = path.resolve("../screenshots");
const names = [
  "新对话",
  "对话与表格",
  "图文素材",
  "作品库",
  "发布确认",
  "笔记趋势",
  "个人知识库",
  "模型服务",
  "API 配置",
  "平台账号",
  "Gmail 授权",
  "自动化",
  "工作台设置",
  "窄窗口编辑",
  "团队登录",
  "团队知识库",
  "小红书历史关联",
  "模型读取作品",
  "小红书浏览器连接",
];
const files = fs
  .readdirSync(dir)
  .filter((n) => /^\d\d-.*png$/.test(n))
  .sort();
const html =
  '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>PyClaw · 工作台界面</title><style>body{font:15px "Segoe UI","Microsoft YaHei UI",sans-serif;background:#f3f5f6;color:#1b2826;margin:3%}h1{font-size:26px}p{color:#55655f}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(40vw,460px),1fr));gap:22px}a{text-decoration:none;font-weight:600;color:inherit}img{display:block;width:100%;border-radius:12px;border:1px solid #dce2e0;margin:8px 0}img:hover{outline:2px solid #5f9b86}span{color:#65877b;margin-right:10px}</style><h1>PyClaw　工作台界面</h1><p>Windows · Tauri + React　｜　隔离测试数据　｜　点击图片查看原图</p><main>' +
  files
    .map(
      (file, i) =>
        '<a href="' +
        file +
        '"><span>' +
        file.slice(0, 2) +
        "</span>" +
        names[i] +
        '<img src="' +
        file +
        '"></a>',
    )
    .join("") +
  "</main></html>";
fs.writeFileSync(dir + "/index.html", html);
const browser = await chromium.launch({ channel: "msedge" });
const page = await browser.newPage({
  viewport: { width: 1600, height: 1000 },
  deviceScaleFactor: 0.7,
});
await page.goto(pathToFileURL(dir + "/index.html").href);
await page.screenshot({ path: dir + "/overview.png", fullPage: true });
await browser.close();
