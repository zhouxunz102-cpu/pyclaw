// 只提取创作平台可见的笔记、账号标识和带字段名的精确计数。
function readCreator() {
  const visible = (e) => !!e?.getClientRects().length;
  const text = (e) => (visible(e) ? e.innerText.trim() : "");
  const body = document.body.innerText;
  if (/安全验证|验证码登录|扫码登录|请先登录|拖动滑块/.test(body))
    return { error: "请在创作平台完成登录或验证" };
  const profile = [
    ...document.querySelectorAll('a[href*="/user/profile/"]'),
  ].find((e) => visible(e) && !e.closest("table,article"));
  const account =
    body.match(/小红书号\s*[：:]\s*([\w.-]+)/)?.[1] ||
    profile?.href.match(/\/user\/profile\/([a-f0-9]{24})/)?.[1] ||
    text(
      document.querySelector(
        '.user-name,.user-info .name,.user-info .name-box,.account-name,[class*="userName"],[class*="nickname"]',
      ),
    );
  const notes = [];
  const labels = {
    views: /^(阅读量?|观看量?|播放量?|浏览量?|观看数|阅读数)$/,
    likes: /^(点赞|赞|点赞量|点赞数)$/,
    comments: /^评论(量|数)?$/,
    shares: /^(分享|转发)(量|数)?$/,
    collects: /^收藏(量|数)?$/,
  };
  // 缺失值和平台缩写不转换成零。
  const number = (v) =>
    /^(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(v)
      ? Number(v.replaceAll(",", ""))
      : null;
  const rows = [
    ...document.querySelectorAll(
      'tbody tr,[role="row"],.note-item,.note-card,.note-list-item,[class*="noteItem"],[class*="note-item"]',
    ),
  ];
  for (const row of rows) {
    if (!visible(row)) continue;
    const content = text(row);
    if (/草稿|审核中|未发布/.test(content)) continue;
    const id =
      row.getAttribute("data-note-id") ||
      row.getAttribute("data-impression")?.match(/"noteId"\s*:\s*"([a-f0-9]{24})"/i)?.[1] ||
      [...row.querySelectorAll("a[href]")]
        .map(
          (a) =>
            a.href.match(
              /(?:\/explore\/|\/discovery\/item\/|[?&](?:note_id|noteId|id)=)([a-f0-9]{24})(?:[/?&#]|$)/i,
            )?.[1],
        )
        .find(Boolean);
    const title =
      text(
        row.querySelector(
          '.note-card__title,.title,.note-title,[class*="noteTitle"],a[href*="/explore/"],a[href*="/discovery/item/"]',
        ),
      ) || content.split(/\n|\t/)[0];
    const date = content.match(
      /20\d\d[-/.年]\d{1,2}[-/.月]\d{1,2}日?(?:\s+\d{1,2}:\d\d(?::\d\d)?)?/,
    )?.[0];
    if (!title || (!id && !date)) continue;
    const metrics = {};
    // 按创作中心实际图标识别指标。图标变更或顺序变化时不按位置猜测。
    const icons = { "M7.99902 3.83398": "views", "M3.18233 10.985": "comments",
      "M3.25611 3.91336": "likes", "M10.8848 14.2322": "collects", "M8.28672 5.15797": "shares" };
    for (const stat of row.querySelectorAll(".note-card__stat")) {
      const path = stat.querySelector("svg path")?.getAttribute("d") || "";
      const key = Object.keys(icons).find((prefix) => path.startsWith(prefix));
      const count = number(text(stat));
      if (key && count !== null) metrics[icons[key]] = count;
    }
    const table = row.closest("table,[role=table]") || row.parentElement;
    const heads = [
      ...table.querySelectorAll("thead th,[role=columnheader]"),
    ].map((h) => text(h).split(/\s/)[0]);
    const cells = [...row.querySelectorAll("td,[role=cell]")];
    const lines = content.split(/\s+/);
    for (const [key, pattern] of Object.entries(labels)) {
      const col = heads.findIndex((h) => pattern.test(h));
      let n = col >= 0 ? number(text(cells[col])) : null;
      for (const e of row.querySelectorAll(
        '[title],[aria-label],.metric,.stat-item,.data-item,[class*="count"]',
      )) {
        if (n !== null || !visible(e)) continue;
        const parts = text(e).split(/\s+/);
        if (
          [e.title, e.getAttribute("aria-label"), ...parts].some((t) =>
            pattern.test(t),
          )
        )
          n = number(parts.find((v) => number(v) !== null) || "");
      }
      if (n === null && col < 0) {
        const index = lines.findIndex((v) =>
          pattern.test(v.replace(/[：:]$/, "")),
        );
        if (
          index >= 0 &&
          index < lines.length - 1 &&
          Object.values(labels).some((re) => re.test(lines[0]))
        )
          n = number(lines[index + 1]);
        const pair = content
          .split("\n")
          .map((s) => s.trim().match(/^([^\d\s]+)[：:\s]+([\d,]+)$/))
          .find((m) => m && pattern.test(m[1]));
        if (pair) n = number(pair[2]);
      }
      if (n !== null) metrics[key] = n;
    }
    notes.push({ id, title: title.slice(0, 200), date, metrics });
  }
  return { account, notes: notes.slice(0, 200) };
}
